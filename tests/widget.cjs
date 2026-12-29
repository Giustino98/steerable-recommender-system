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
test("batch preserves selections after failure and requires explicit save", async () => {
  let fail = true;
  const { doc, button, messages, calls } = fixture(selection(0), () => {
    if (fail) throw Error();
    return { status: "saved", added: 2, preserved: 0 };
  });
  assert.equal(doc.querySelectorAll("b").length, 0);
  const seen = doc.querySelectorAll('button[aria-label^="Già visto"]');
  seen[0].click();
  seen[1].click();
  assert.equal(messages.length + calls.length, 0);
  assert.ok(button("Altre proposte").disabled);
  await button("Salva visti (2)").onclick();
  fail = false;
  await button("Salva visti (2)").onclick();
  assert.deepEqual([...calls[1].args.tmdb_ids], [1, 2]);
  assert.equal(messages.length, 0);
  assert.equal(doc.querySelectorAll("button.saved:not([hidden])").length, 2);
});
test("reserve double click, stale handoff and local multiselect", async () => {
  const { calls, messages, button } = fixture(selection(0), (_, args) =>
    args.run_id === "opaque0" ? selection(3) : { code: "unknown_run" },
  );
  const more = button("Altre proposte");
  const first = more.onclick();
  more.click();
  await first;
  assert.equal(calls.length, 1);
  assert.equal(messages.length, 0);
  await button("Altre proposte").onclick();
  assert.match(messages[0], /Film 4/);
  button("Cambia direzione").click();
  button("Ridiamo").click();
  button("Suspense").click();
  assert.equal(messages.length, 1);
  await button("Mostrami i film").onclick();
  assert.match(messages[1], /Ridiamo, Suspense/);
  assert.doesNotMatch(messages.join(""), /opaque/);
});
test("choosing does not imply viewing and explicit aspects are submitted once", async () => {
  const { calls, messages, button } = fixture(selection(0), (name) => ({
    status: name === "choose_movie" ? "chosen" : "saved",
  }));
  await button("Scelgo questo").onclick();
  button("Lascia un giudizio").click();
  button("Mi è piaciuto").click();
  button("Regia").click();
  assert.equal(calls.length, 1);
  await button("Salva giudizio").onclick();
  assert.equal(calls[1].name, "record_movie_feedback");
  assert.deepEqual([...calls[1].args.aspects.appreciated], ["Regia"]);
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
