import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastmcp import Client, FastMCP
from fastmcp.client.elicitation import ElicitResult
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from srs.application.recommend import Recommendations
from srs.domain.errors import Problem
from srs.domain.ranking import combine, prioritize
from srs.infrastructure import observability
from srs.presentation.tools import WIDGET, register_tools


class Store:
    def pending_choice(self):
        return None

    preferences = None
    active = None

    def settings(self):
        return self.preferences

    def configure(self, settings):
        self.preferences = settings

    def profile(self):
        return [dict(title="Past", appreciated=["dreamlike"])], {99: 1}

    def excluded(self):
        return {5}

    def recent(self):
        return []

    def save(self, session, previous, results=None):
        assert previous == self.active
        self.active = session

    def load(self, run_id):
        if not self.active or self.active.run_id != run_id:
            raise Problem("unknown_run", "Check history")
        return self.active


class Catalog:
    ATTRIBUTION = "test"
    barrier = None

    def __init__(self):
        self.calls = []

    def providers(self, country):
        return dict(
            country=country, providers=[dict(id=8, name="A"), dict(id=9, name="B")]
        )

    def sample(self, country, providers, genres, runtime, filters, excluded):
        self.calls.append(filters)
        if self.barrier:
            self.barrier.wait(timeout=5)
        if filters.keyword == "missing":
            raise Problem("keyword_not_found", "Not found")
        if filters.keyword == "broken":
            raise ConnectionError("private message")
        base = int(filters.keyword or 0) * 50
        return [
            dict(id=base + i, genre_ids=[i % 4], vote_average=8, vote_count=500)
            for i in range(1, 51)
        ]

    def verify(self, item, *args):
        if item["id"] % 50 == 1:
            return None
        return dict(
            tmdb_id=item["id"],
            title="Film",
            genre_ids=item["genre_ids"],
            overview="x" * 500,
            included_on=[{"name": "A"}],
        )

    def details(self, movie, *args):
        return dict(movie, runtime=100)


@pytest.fixture
def workers():
    with ThreadPoolExecutor(max_workers=6) as executor:
        yield executor


def server(workers, store, catalog):
    mcp = FastMCP("test")
    service = Recommendations(store, catalog, workers)
    register_tools(mcp, lambda: service)
    return mcp


def test_pool_flow_and_private_traces(workers, monkeypatch):
    monkeypatch.delenv("SRS_TRACE_CATALOG_TITLES", raising=False)
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(observability, "_tracer", provider.get_tracer("test"))
    store = Store()
    catalog = Catalog()
    catalog.barrier = Barrier(4)
    mcp = server(workers, store, catalog)

    async def exercise():
        async with Client(mcp) as client:

            async def tool(name, **args):
                return (await client.call_tool(name, args)).structured_content

            tools = {t.name: t for t in await client.list_tools()}
            assert tools["finish_recommendation"].meta["ui"]["resourceUri"] == WIDGET
            widget = (await client.read_resource(WIDGET))[0]
            assert "ui/initialize" in widget.text and "ui/message" in widget.text
            assert widget.mimeType == "text/html;profile=mcp-app"
            previous = (await client.read_resource("ui://cinema/selection-v070.html"))[
                0
            ]
            assert previous.text == widget.text
            query = dict(prefer=[], avoid=[])
            assert (await tool("start_recommendation", **query))[
                "code"
            ] == "needs_clarification"
            assert (await tool("configure_streaming", country="it"))[
                "status"
            ] == "needs_confirmation"
            assert (await tool("configure_streaming", country="IT", provider_ids=[8]))[
                "status"
            ] == "needs_confirmation"
            assert store.settings() is None
            assert (
                await tool(
                    "configure_streaming",
                    country="IT",
                    provider_ids=[8],
                    confirmed=True,
                )
            )["status"] == "saved"
            plan = {"strategies": [{"keyword": str(i)} for i in range(4)]}
            run = await tool(
                "start_recommendation",
                **query,
                plan=plan,
                remembered=["private"],
                filters={"director": "PTA"},
            )
            assert len(run["candidates"]) == 48
            assert all(q.director == "PTA" for q in catalog.calls)
            assert "private" not in store.active.model_dump_json()
            assert 5 not in [m["tmdb_id"] for m in run["candidates"]]
            assert (await tool("more_recommendations", run_id=run["run_id"]))[
                "code"
            ] == "unknown_run"
            scores = [
                dict(
                    tmdb_id=m["tmdb_id"],
                    fit=95,
                    novelty=45,
                    violates_avoid=False,
                    evidence="private",
                )
                for m in run["candidates"][:12]
            ]
            scores[0]["fit"] = 45
            scores[1]["violates_avoid"] = True
            bad = await tool(
                "finish_recommendation",
                run_id=run["run_id"],
                assessments=scores + [scores[0]],
            )
            assert bad["code"] == "invalid_candidates"
            result = await tool(
                "finish_recommendation", run_id=run["run_id"], assessments=scores
            )
            assert len(result["movies"]) == 3
            assert len(result["additional_movies"]) == 7
            assert result["deck_size"] == 10
            assert len(store.active.shown) == 10
            assert result["remaining"] == 36
            more = await tool("more_recommendations", run_id=run["run_id"])
            assert more["session_id"] == run["session_id"]
            assert len(catalog.calls) == 4
            assert not {
                m["tmdb_id"] for m in result["movies"] + result["additional_movies"]
            }.intersection(m["tmdb_id"] for m in more["candidates"])
            catalog.barrier = None
            retry = await tool(
                "start_recommendation",
                **query,
                previous_run_id=more["run_id"],
                plan={"strategies": [{"keyword": "missing"}, {"keyword": "0"}]},
                personalize=False,
            )
            assert retry["issues"] == [dict(index=0, code="keyword_not_found")]
            assert not retry["taste_profile"]
            assert retry["session_id"] == run["session_id"]
            assert not {
                m["tmdb_id"] for m in result["movies"] + result["additional_movies"]
            }.intersection(m["tmdb_id"] for m in retry["candidates"])
            assert (
                await tool(
                    "start_recommendation",
                    **query,
                    plan={"strategies": [{"keyword": "missing"}]},
                )
            )["code"] == "unresolved_plan"
            return run["session_id"], run["run_id"], scores

    key, run_id, scores = asyncio.run(exercise())
    spans = exporter.get_finished_spans()
    assert (
        len([s for s in spans if s.attributes.get("langfuse.session.id") == key]) >= 4
    )
    assert len([s for s in spans if s.name == "tmdb.strategy" and s.parent]) == 7
    encoded = json.dumps([s.to_json() for s in spans])
    for secret in ("private", "Film", "dreamlike", "PTA", run_id):
        assert secret not in encoded
    by_id = {s.context.span_id: s for s in spans}
    for s in spans:
        if s.name == "tmdb.strategy":
            parent = by_id[s.parent.span_id]
            assert parent.name == "retrieval.plan"
            root = by_id[parent.parent.span_id]
            assert root.name == "mcp.start_recommendation"
            assert root.context.trace_id == s.context.trace_id
            assert root.attributes["langfuse.observation.type"] == "tool"
            assert parent.attributes["langfuse.observation.type"] == "chain"
            assert s.attributes["langfuse.observation.type"] == "retriever"
    invalid, valid = [s for s in spans if s.name == "ranking.validate"]
    assert valid.attributes["langfuse.observation.type"] == "evaluator"
    assert (
        json.loads(invalid.attributes["langfuse.observation.output"])["code"]
        == "invalid_candidates"
    )
    assert (
        json.loads(valid.attributes["langfuse.observation.input"])["submitted"][0][
            "tmdb_id"
        ]
        == scores[0]["tmdb_id"]
    )
    ranked = json.loads(valid.attributes["langfuse.observation.output"])
    assert [r["reason"] for r in ranked["rejected"]] == ["low_fit", "violates_avoid"]
    assert ranked["ranked"][0]["score"] == 82.5
    assert len(ranked["ranked"]) == 10
    finished = by_id[valid.parent.span_id]
    assert json.loads(finished.attributes["langfuse.observation.input"])[
        "run"
    ] == observability.run_reference(run_id)
    assert [
        r["tmdb_id"]
        for r in json.loads(finished.attributes["langfuse.observation.output"])[
            "movies"
        ]
    ] == [r["tmdb_id"] for r in ranked["ranked"][:3]]


@pytest.mark.parametrize("action", ["accept", "decline", "cancel"])
def test_form_elicitation(workers, action):
    store = Store()

    async def handle(message, response_type, params, context):
        assert (
            params.requestedSchema["properties"]["platforms"]["items"]["anyOf"][1][
                "const"
            ]
            == "9"
        )
        return ElicitResult(
            action=action,
            content={"platforms": ["8", "9"]} if action == "accept" else None,
        )

    async def exercise():
        async with Client(
            server(workers, store, Catalog()), elicitation_handler=handle
        ) as client:
            result = await client.call_tool("configure_streaming", dict(country="IT"))
            if action == "accept":
                assert result.structured_content["status"] == "saved"
                assert store.settings()["provider_ids"] == [8, 9]
            else:
                assert result.structured_content["status"] == action
                assert not store.settings()

    asyncio.run(exercise())


def test_duplicate_provenance_and_refill():
    pool = combine(
        [[{"tmdb_id": i} for i in range(20)], [{"tmdb_id": i} for i in range(6, 26)]]
    )
    assert len(pool) == 24
    assert next(m for m in pool if m["tmdb_id"] == 6)["strategies"] == [0, 1]


def test_prior_and_affinity():
    items = [
        dict(id=1, vote_average=10, vote_count=1),
        dict(id=2, vote_average=8, vote_count=500, genre_ids=[2]),
        dict(id=3, vote_average=8, vote_count=500, genre_ids=[3]),
    ]
    assert prioritize(items, {})[0]["id"] == 2
    assert prioritize(items, {3: 1})[0]["id"] == 3


def test_failed_plan_keeps_previous_session_and_hard_filters(workers):
    from srs.domain.value_objects import Intent, MovieFilters, Plan, Strategy

    store = Store()
    catalog = Catalog()
    service = Recommendations(store, catalog, workers)
    intent = Intent(prefer=(), avoid=("gore",), remembered=(), discovery=20)
    first = service.start("IT", [8], intent, [3], 100, [], MovieFilters(director="PTA"))
    previous = dict(previous_run_id=first["run_id"])
    with pytest.raises(ConnectionError):
        service.start(
            None,
            None,
            intent,
            [],
            None,
            [],
            plan=Plan(strategies=[Strategy(keyword="broken")]),
            **previous,
        )
    with pytest.raises(Problem, match="Confirm changed"):
        service.start(None, None, intent, [], 120, [], **previous)
    second = service.start(None, None, intent, [], None, [], **previous)
    assert second["request"]["filters"] == {"director": "PTA"}
    assert second["request"]["max_runtime"] == 100
    assert second["request"]["genre_ids"] == [3]


def test_catalog_titles_are_explicit_opt_in(monkeypatch):
    movie = {
        "tmdb_id": 13,
        "title": "Fixture",
        "overview": "secret",
        "assessment": {"evidence": "secret"},
    }
    monkeypatch.setenv("SRS_TRACE_CATALOG_TITLES", "true")
    assert observability.film(movie) == dict(tmdb_id=13, title="Fixture", strategies=[])


def test_outbound_span_has_route_without_params_or_exception_message(monkeypatch):
    from srs.adapters.tmdb import TmdbCatalog

    tmdb = TmdbCatalog(None, "fixture")

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(observability, "_tracer", provider.get_tracer("test"))

    def fail(path, params):
        raise ConnectionError("secret message")

    monkeypatch.setattr(tmdb, "fetch", fail)
    with observability.span("test", root=True) as parent:
        with pytest.raises(ConnectionError):
            tmdb.request("/movie/123456/similar", {"query": "secret query"})
    child, root = exporter.get_finished_spans()
    assert child.parent.span_id == parent.get_span_context().span_id
    assert child.name == "tmdb.get /movie/{id}/similar"
    assert child.attributes["langfuse.observation.type"] == "tool"
    assert "secret" not in child.to_json()
    assert (
        json.loads(child.attributes["langfuse.observation.output"])["exception"]
        == "ConnectionError"
    )


def test_seen_tool_uses_direct_widget_access(workers):
    class SeenStore(Store):
        def mark_seen(self, run_id, ids):
            assert run_id == "run" and ids == [1, 2]
            return "session", 1, [1]

    async def exercise():
        async with Client(server(workers, SeenStore(), Catalog())) as client:
            tools = {t.name: t for t in await client.list_tools()}
            tool = tools["mark_movies_seen"]
            assert "app" in tool.meta["ui"]["visibility"]
            assert tool.meta["openai/widgetAccessible"]
            assert not tool.annotations.readOnlyHint and tool.annotations.idempotentHint
            reply = await client.call_tool(
                "mark_movies_seen", dict(run_id="run", tmdb_ids=[1, 2])
            )
            assert reply.structured_content == dict(
                status="saved", added=1, preserved=1
            )

    asyncio.run(exercise())


def test_preloaded_deck_checks_history_offers_and_state(workers):
    async def exercise():
        store = Store()
        catalog = Catalog()
        async with Client(server(workers, store, catalog)) as client:

            async def tool(name, **args):
                return (await client.call_tool(name, args)).structured_content

            picker = await tool("streaming_picker", country="IT", provider_ids=[8, 9])
            assert picker["selected"] == [8, 9] and not store.preferences
            run = await tool(
                "start_recommendation",
                country="IT",
                provider_ids=[8],
                prefer=["transient"],
                avoid=[],
            )
            assert "transient" not in store.active.model_dump_json()
            assert run["current_preferences"] == ["transient"]
            scores = [
                dict(
                    tmdb_id=m["tmdb_id"],
                    fit=95 - i,
                    novelty=60,
                    violates_avoid=False,
                    evidence="private",
                )
                for i, m in enumerate(run["candidates"][:12])
            ]
            assert (
                await tool(
                    "finish_recommendation",
                    run_id=run["run_id"],
                    assessments=scores[:7],
                )
            )["code"] == "invalid_candidates"
            store.excluded = lambda: {scores[3]["tmdb_id"]}
            details = catalog.details
            catalog.details = lambda movie, *args: (
                None
                if movie["tmdb_id"] == scores[4]["tmdb_id"]
                else details(movie, *args)
            )
            first = await tool(
                "finish_recommendation",
                run_id=run["run_id"],
                assessments=scores,
                directions=["A", "B", "C"],
            )
            assert first["directions"] == ["A", "B", "C"]
            assert "private" not in store.active.model_dump_json()
            assert first["run_id"] == run["run_id"]
            assert first["deck_size"] == 10
            assert [
                m["tmdb_id"] for m in first["movies"] + first["additional_movies"]
            ] == [score["tmdb_id"] for score in scores[:3] + scores[5:]]
            assert (await tool("more_recommendations", run_id=first["run_id"]))[
                "code"
            ] == "pool_exhausted"
            assert (
                await tool(
                    "finish_recommendation", run_id=first["run_id"], assessments=scores
                )
            )["code"] == "unknown_run"
            assert len(catalog.calls) == 1

    asyncio.run(exercise())


def test_mixed_feedback_is_soft_context_only_when_personalization_is_enabled(workers):
    class Mixed(Store):
        def profile(self):
            return [
                dict(
                    title="Example",
                    reaction="liked",
                    appreciated=["atmosphere"],
                    disliked=["comic ending"],
                )
            ], {99: 1}

    async def exercise():
        store = Mixed()
        async with Client(server(workers, store, Catalog())) as client:
            result = await client.call_tool(
                "start_recommendation",
                dict(
                    country="IT",
                    provider_ids=[8],
                    prefer=[],
                    avoid=[],
                    plan={"strategies": [{"keyword": "1"}, {"keyword": "2"}]},
                ),
            )
            first = result.structured_content
            assert first["taste_profile"][0]["reaction"] == "liked"
            assert first["taste_profile"][0]["disliked"] == ["comic ending"]
            assert "fit_guidance" in first
            assert not first["request"]["avoid"]
            assert "comic ending" not in store.active.model_dump_json()
            assert first["assessment_count"] == {"min": 12, "max": 16}
            scores = [
                dict(
                    tmdb_id=m["tmdb_id"],
                    fit=90,
                    novelty=50,
                    violates_avoid=False,
                    evidence="test",
                )
                for m in first["candidates"][:12]
            ]
            done = (
                await client.call_tool(
                    "finish_recommendation",
                    dict(run_id=first["run_id"], assessments=scores),
                )
            ).structured_content
            assert done["deck_size"] == 12
            more = (
                await client.call_tool(
                    "more_recommendations", dict(run_id=done["run_id"])
                )
            ).structured_content
            assert more["fit_guidance"] == first["fit_guidance"]
            private = (
                await client.call_tool(
                    "start_recommendation",
                    dict(
                        previous_run_id=more["run_id"],
                        prefer=[],
                        avoid=[],
                        personalize=False,
                    ),
                )
            ).structured_content
            assert "fit_guidance" not in private and not private["taste_profile"]

    asyncio.run(exercise())


def test_expansion_keeps_originals_constraints_and_runs_only_once(workers):
    async def exercise():
        store = Store()
        catalog = Catalog()
        async with Client(server(workers, store, catalog)) as client:

            async def tool(name, **args):
                return (await client.call_tool(name, args)).structured_content

            initial = await tool(
                "start_recommendation",
                country="IT",
                provider_ids=[8],
                prefer=[],
                avoid=["gore"],
                filters={"year_from": 2020},
                plan={"strategies": [{"keyword": "1"}]},
            )
            original = {m["tmdb_id"] for m in initial["candidates"]}
            args = dict(plan={"strategies": [{"keyword": "2"}]})
            expanded = await tool(
                "expand_recommendation", run_id=initial["run_id"], **args
            )
            assert expanded["can_expand"] is False
            assert expanded["run_id"] != initial["run_id"]
            assert expanded["request"] == initial["request"]
            assert expanded["session_id"] == initial["session_id"]
            assert catalog.calls[-1].year_from == 2020
            combined = {m["tmdb_id"] for m in expanded["candidates"]}
            assert original < combined and len(combined) == len(expanded["candidates"])
            assert (
                await tool("expand_recommendation", run_id=expanded["run_id"], **args)
            )["code"] == "already_expanded"
            assert (
                await tool("expand_recommendation", run_id=initial["run_id"], **args)
            )["code"] == "unknown_run"

    asyncio.run(exercise())


def test_sparse_pool_preserved_when_extra_seed_is_unresolved(workers):
    async def exercise():
        catalog = Catalog()
        sample = catalog.sample
        catalog.sample = lambda *args: sample(*args)[:2]
        async with Client(server(workers, Store(), catalog)) as client:
            first = (
                await client.call_tool(
                    "start_recommendation",
                    dict(country="IT", provider_ids=[8], prefer=[], avoid=[]),
                )
            ).structured_content
            assert first["next_tool"] == "expand_recommendation"
            expanded = (
                await client.call_tool(
                    "expand_recommendation",
                    dict(
                        run_id=first["run_id"],
                        plan={"strategies": [{"keyword": "missing"}]},
                    ),
                )
            ).structured_content
            assert expanded["candidates"] == first["candidates"]
            assert expanded["next_tool"] == "finish_recommendation"

    asyncio.run(exercise())


def test_catalog_tools_use_the_same_injected_catalog(workers):
    class LocalCatalog(Catalog):
        def discover(self, country, provider_ids, genres, runtime, limit, *, filters):
            assert (country, provider_ids, genres, runtime, limit) == (
                "IT",
                [8],
                None,
                100,
                2,
            )
            assert filters.director == "Fixture"
            return {"movies": []}

    async def exercise():
        store = Store()
        store.configure({"country": "IT", "provider_ids": [8]})
        async with Client(server(workers, store, LocalCatalog())) as client:
            providers = await client.call_tool(
                "list_streaming_providers", {"country": "IT"}
            )
            assert providers.structured_content["providers"][0]["name"] == "A"
            for country, expected in (("IT", [8]), ("FR", [])):
                options = await client.call_tool(
                    "streaming_picker", {"country": country}
                )
                assert options.structured_content["selected"] == expected
            result = await client.call_tool(
                "discover_available_movies",
                {
                    "country": "IT",
                    "provider_ids": [8],
                    "max_runtime": 100,
                    "limit": 2,
                    "filters": {"director": "Fixture"},
                },
            )
            assert result.structured_content["movies"] == []

    asyncio.run(exercise())
