from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools.base import ToolResult
from mcp.types import CallToolRequestParams

from srs.infrastructure.observability import film, inputs, outputs, run_reference, span


class TraceTools(Middleware):
    async def on_call_tool(
        self,
        context: MiddlewareContext[CallToolRequestParams],
        call_next: CallNext[CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        name = context.message.name
        args = context.message.arguments or {}
        with span("mcp." + name, "tool", root=True) as current:
            run = args.get("run_id") or args.get("previous_run_id")
            counts = {
                key: len(args[key])
                for key in (
                    "prefer",
                    "avoid",
                    "assessments",
                    "provider_ids",
                    "genre_ids",
                    "exclude_ids",
                    "tmdb_ids",
                )
                if isinstance(args.get(key), list)
            }
            inputs(
                current,
                tool=name,
                counts=counts,
                run=run_reference(run) if isinstance(run, str) else None,
            )
            result = await call_next(context)
            data = result.structured_content or {}
            outcome = data.get(
                "code", data.get("status", "failed" if result.is_error else "ok")
            )
            current.set_attribute("outcome", outcome)
            summary: dict[str, object] = {
                k: len(data[k])
                for k in ("candidates", "searches", "providers", "taste_profile")
                if k in data
            }
            if "taste_profile" in data:
                summary["judgments_with_aspects"] = sum(
                    bool(m.get("appreciated") or m.get("disliked"))
                    for m in data["taste_profile"]
                )
            if name == "widget_action" and data.get("status") == "received":
                summary["action"] = data["action"]
            if "settings" in data:
                summary["configured"] = bool(data["settings"])
            if "run_id" in data:
                summary["run"] = run_reference(data["run_id"])
            if "movies" in data:
                summary["movies"] = [film(m) for m in data["movies"]]
            for key in (
                "remaining",
                "deck_size",
                "below_target",
                "can_expand",
                "next_tool",
                "issues",
                "reaction",
                "version",
                "added",
                "preserved",
            ):
                if key in data:
                    summary[key] = data[key]
            if data.get("status") == "error":
                current.set_attribute("langfuse.observation.level", "WARNING")
            outputs(current, outcome=outcome, **summary)
            return result
