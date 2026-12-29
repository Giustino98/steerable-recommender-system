const { JSDOM } = require("jsdom");
const assert = require("node:assert/strict");
const { test } = require("node:test");
const html = require("node:fs").readFileSync("src/srs/presentation/selection.html", "utf8");
const selection = (id) => ({
  status: "complete",
  run_id: "opaque" + id,
  directions: ["Ridiamo", "Suspense", "Scoperta"],
  attribution: "Test",
  movies: [1, 2, 3].map((n) => ({
    tmdb_id: id + n,
    title: "Film " + (id + n),
    assessment: { evidence: "<b>Test</b>" },
    included_on: [{ name: "TV" }],
  })),
});
function fixture(data, handler) {
  const calls = [],
    messages = [];
  const { window } = new JSDOM(html, {
    runScripts: "dangerously",
    beforeParse(w) {
      w.openai = {
        toolOutput: data,
        sendFollowUpMessage: async (m) => messages.push(m.prompt),
        callTool: async (name, args) => {
          if (name === "widget_action") return { status: "received" };
          calls.push({ name, args });
          return { structuredContent: await handler(name, args) };
        },
      };
    },
  });
  const doc = window.document;
  const button = (label) => [...doc.querySelectorAll("button")].find((el) => el.textContent === label);
  return { doc, calls, messages, button };
}
test("seen is staged, retried and saved in batches against each originating run", async () => {
  let fail = true;
  const { doc, button, messages, calls } = fixture(selection(0), (name, args) => {
    if (name === "next_cards") return { ...selection(3), reserve_count: 0 };
    if (fail && args.run_id === "opaque3") throw Error();
    return { status: "saved", added: args.tmdb_ids.length, preserved: 0 };
  });
  assert.equal(doc.querySelectorAll("b").length, 0);
  await button("＋ Altri film").onclick();
  button("Già visto").click();
  doc.querySelector(".tile").click();
  button("Già visto").click();
  button("→").click();
  button("Già visto").click();
  assert.equal(messages.length, 0);
  assert.equal(calls.length, 1);
  assert.ok(button("Cambia direzione").disabled);
  await button("Salva visti (3)").onclick();
  assert.deepEqual([...calls[1].args.tmdb_ids], [1, 2]);
  assert.equal(calls[1].args.run_id, "opaque0");
  assert.deepEqual([...calls[2].args.tmdb_ids], [4]);
  assert.equal(calls[2].args.run_id, "opaque3");
  fail = false;
  await button("Salva visti (1)").onclick();
  assert.equal(calls.length, 4);
  assert.equal(calls[3].args.run_id, "opaque3");
  assert.equal(doc.querySelectorAll(".badge:not(:empty)").length, 3);
});
test("browse verified pages, backtrack and ask for details of an extra without a new search", async () => {
  const { calls, doc, messages, button } = fixture(selection(0), (_, args) =>
    args.run_id === "opaque0" ? selection(3) : { code: "unknown_run" },
  );
  button("→").click();
  button("→").click();
  const first = button("→").onclick();
  button("→").click();
  await first;
  assert.equal(calls.length, 1);
  assert.equal(messages.length, 0);
  assert.equal(doc.querySelectorAll(".tile").length, 6);
  assert.equal(doc.querySelector("h2").textContent, "Film 4");
  button("←").click();
  assert.equal(doc.querySelector("h2").textContent, "Film 3");
  doc.querySelectorAll(".tile")[4].click();
  await button("Approfondisci ↗").onclick();
  assert.match(messages[0], /Film 5.*senza spoiler/);
  assert.equal(calls.length, 1);
  await button("＋ Altri film").onclick();
  assert.equal(messages.length, 1);
  await button("Chiedi altri film in chat").onclick();
  assert.match(messages[1], /Film 4/);
  assert.doesNotMatch(messages.join(""), /opaque/);
});
test("temporary skip is reversible and similar search requires just one explicit chat action", async () => {
  const { button, messages, calls, doc } = fixture(selection(0));
  button("Non stasera").click();
  assert.equal(doc.querySelector("h2").textContent, "Film 2");
  button("←").click();
  button("Annulla salto").click();
  assert.equal(calls.length + messages.length, 0);
  await button("Cerca simili ↗").onclick();
  assert.equal(messages.length, 1);
  assert.match(messages[0], /simili a «Film 1»/);
  assert.doesNotMatch(messages[0], /salta/);
  button("Cambia direzione").click();
  button("Ridiamo").click();
  button("Suspense").click();
  assert.equal(messages.length, 1);
  await button("Mostrami i film").onclick();
  assert.match(messages[1], /Ridiamo, Suspense/);
});
test("choosing an extra preserves its run and one positive judgment includes both types of aspects", async () => {
  const { calls, messages, button, doc } = fixture(selection(0), (name) =>
    name === "next_cards" ? selection(3) : { status: name === "choose_movie" ? "chosen" : "saved" },
  );
  await button("＋ Altri film").onclick();
  await button("Scelgo questo").onclick();
  assert.equal(calls[1].args.run_id, "opaque3");
  button("Lascia un giudizio").click();
  button("Mi è piaciuto").click();
  button("Regia").click();
  const groups = doc.querySelectorAll(".panel .actions");
  groups[1].lastElementChild.click();
  await button("Salva giudizio").onclick();
  assert.equal(calls[2].name, "record_movie_feedback");
  assert.equal(calls[2].args.run_id, "opaque3");
  assert.equal(calls[2].args.reaction, "liked");
  assert.deepEqual([...calls[2].args.aspects.appreciated], ["Regia"]);
  assert.deepEqual([...calls[2].args.aspects.disliked], ["Finale"]);
  assert.equal(messages.length, 0);
});
test("temporary subscriptions do not write settings", async () => {
  const data = { status: "platforms", country: "IT", providers: [{ name: "Test TV", id: 8 }], selected: [8] };
  for (const save of [false, true]) {
    const { calls, messages, button } = fixture(data, () => ({ status: "saved" }));
    await button(save ? "Salva e continua" : "Solo stasera").onclick();
    assert.equal(calls.length, Number(save));
    assert.match(messages[0], /Test TV/);
  }
});
test("MCP Apps bridge retains the first three cards when host also broadcasts the next result", async () => {
  const { window: host } = new JSDOM("<iframe></iframe>", { runScripts: "dangerously" });
  try {
    const w = host.document.querySelector("iframe").contentWindow;
    const doc = w.document;
    const requests = [];
    const reply = (payload) =>
      w.dispatchEvent(new w.MessageEvent("message", { source: host, data: { jsonrpc: "2.0", ...payload } }));
    const deliver = (structuredContent) =>
      reply({ method: "ui/notifications/tool-result", params: { structuredContent } });
    host.postMessage = ({ method, id, params }) => {
      if (method === "ui/initialize") reply({ id, result: {} });
      if (method === "ui/notifications/initialized") deliver(selection(0));
      if (method === "tools/call") {
        requests.push(params.name);
        deliver(selection(3));
        reply({ id, result: { structuredContent: selection(3) } });
      }
    };
    doc.open();
    doc.write(html);
    doc.close();
    await new Promise((resolve) => setImmediate(resolve));
    await doc.querySelector(".more").onclick();
    assert.deepEqual(requests, ["next_cards"]);
    assert.equal(doc.querySelectorAll(".tile").length, 6);
    assert.equal(doc.querySelector("h2").textContent, "Film 4");
  } finally {
    host.close();
  }
});
