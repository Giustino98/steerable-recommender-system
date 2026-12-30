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
function fixture(data, handler, state = {}) {
  const calls = [],
    messages = [];
  const { window } = new JSDOM(html, {
    runScripts: "dangerously",
    beforeParse(w) {
      w.openai = {
        toolOutput: data,
        sendFollowUpMessage: async (m) => messages.push(m.prompt),
        callTool: async (name, args) => {
          if (name === "selection_state") return { status: "selection_state", excluded: [], ...state };
          if (name === "widget_action") return { status: "received" };
          calls.push({ name, args });
          return { structuredContent: await handler(name, args) };
        },
      };
    },
  });
  const doc = window.document;
  const button = (label) => [...doc.querySelectorAll("button")].find((el) => el.textContent === label);
  function step(key) {
    doc.querySelector(".deck").dispatchEvent(new window.KeyboardEvent("keydown", { key }));
  }
  return { doc, calls, messages, button, step };
}
function deckData() {
  return { ...selection(0), additional_movies: [3, 6, 9].flatMap((id) => selection(id).movies) };
}

test("all twelve films are local, from native scroll and keyboard without navigation arrows", async () => {
  const { calls, doc, messages, button, step } = fixture(deckData());
  const position = () => doc.querySelector(".counter").textContent;
  assert.equal(doc.querySelectorAll(".slide").length, 12);
  assert.equal(doc.querySelectorAll("b").length, 0);
  assert.equal(button("↑"), undefined);
  assert.ok(button("Chiedi altri film in chat").hidden);
  for (let i = 2; i <= 12; i++) {
    step("ArrowRight");
    assert.equal(position(), i + " / 12");
  }
  assert.equal(button("↓"), undefined);
  assert.ok(!button("Chiedi altri film in chat").hidden);
  step("ArrowLeft");
  assert.equal(position(), "11 / 12");
  const deck = doc.querySelector(".deck");
  Object.defineProperty(deck, "clientWidth", { value: 320 });
  deck.scrollLeft = 5 * 320;
  deck.dispatchEvent(new doc.defaultView.Event("scroll"));
  assert.equal(position(), "6 / 12");
  deck.dispatchEvent(new doc.defaultView.KeyboardEvent("keydown", { key: "ArrowLeft" }));
  assert.equal(position(), "5 / 12");
  assert.equal(calls.length + messages.length, 0);
  await button("Dettagli").onclick();
  assert.match(messages[0], /Film 5.*senza spoiler/);
  assert.doesNotMatch(messages[0], /opaque/);
  assert.equal(calls.length, 0);
});

test("seen saves a snapshot and lets users browse and select more during a slow write", async () => {
  let resolve;
  const pending = new Promise((done) => {
    resolve = done;
  });
  const { calls, doc, messages, button, step } = fixture(deckData(), () => pending);
  button("Già visto").click();
  button("Annulla").click();
  button("Già visto").click();
  step("ArrowRight");
  button("Già visto").click();
  assert.equal(calls.length + messages.length, 0);
  const save = button("Riprova salvataggio").onclick();
  assert.ok(button("Salvo…").disabled);
  assert.ok(!doc.querySelector("main").inert);
  assert.equal(calls[0].name, "mark_movies_seen");
  assert.deepEqual([...calls[0].args.tmdb_ids], [1, 2]);
  assert.equal(calls[0].args.run_id, "opaque0");
  step("ArrowRight");
  button("Già visto").click();
  resolve({ status: "saved", added: 1, preserved: 1 });
  await save;
  assert.ok(button("Annulla"));
  button("Annulla").click();
  assert.deepEqual(
    [...doc.querySelectorAll(".badge:not(:empty)")].map((el) => el.textContent),
    ["Visto", "Visto"],
  );
  assert.equal(calls.length, 1);
});

test("an unconfirmed save can be retried with new selections", async () => {
  let fail = true;
  const { button, calls, doc, step } = fixture(deckData(), () => {
    if (fail) throw Error();
    return { status: "saved", added: 2, preserved: 0 };
  });
  button("Già visto").click();
  const save = button("Riprova salvataggio").onclick();
  step("ArrowRight");
  button("Già visto").click();
  await save;
  assert.match(doc.querySelector("#status").textContent, /riprova/);
  fail = false;
  await button("Riprova salvataggio").onclick();
  assert.deepEqual([...calls[1].args.tmdb_ids].sort(), [1, 2]);
  assert.equal(doc.querySelectorAll(".badge:not(:empty)").length, 2);
});
test("temporary skip is reversible and similar search requires just one explicit chat action", async () => {
  const { button, messages, calls, doc, step } = fixture(selection(0));
  button("Passa").click();
  assert.equal(doc.querySelector(".counter").textContent, "2 / 3");
  step("ArrowLeft");
  button("Ripristina").click();
  assert.equal(calls.length + messages.length, 0);
  await button("Simili").onclick();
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
  const { calls, messages, button, doc, step } = fixture(deckData(), (name) => ({
    status: name === "choose_movie" ? "chosen" : "saved",
  }));
  for (let i = 0; i < 5; i++) step("ArrowRight");
  const chosen = button("Scelgo").onclick();
  step("ArrowRight");
  await chosen;
  assert.equal(calls[0].args.run_id, "opaque0");
  assert.equal(calls[0].args.tmdb_id, 6);
  assert.ok(button("Lascia un giudizio").hidden);
  step("ArrowLeft");
  assert.ok(!button("Lascia un giudizio").hidden);
  button("Lascia un giudizio").click();
  button("Mi è piaciuto").click();
  button("Regia").click();
  const groups = doc.querySelectorAll(".panel .actions");
  groups[1].lastElementChild.click();
  await button("Salva giudizio").onclick();
  assert.equal(calls[1].name, "record_movie_feedback");
  assert.equal(calls[1].args.run_id, "opaque0");
  assert.equal(calls[1].args.tmdb_id, 6);
  assert.equal(calls[1].args.reaction, "liked");
  assert.deepEqual([...calls[1].args.aspects.appreciated], ["Regia"]);
  assert.deepEqual([...calls[1].args.aspects.disliked], ["Finale"]);
  assert.equal(messages.length, 0);
});
test("a single available film supports requesting more and dismissing its reminder", async () => {
  const data = selection(0);
  data.movies = data.movies.slice(0, 1);
  const { button, messages } = fixture(data, (_, args) => ({
    status: args.dismiss ? "dismissed" : "chosen",
  }));
  assert.equal(button("↑"), undefined);
  await button("Scelgo").onclick();
  button("Lascia un giudizio").click();
  await button("Salta").onclick();
  assert.ok(!button("Scelgo").disabled);
  assert.ok(button("Lascia un giudizio").hidden);
  await button("Chiedi altri film in chat").onclick();
  assert.match(messages[0], /Film 1/);
});
test("temporary subscriptions do not write settings", async () => {
  const data = { status: "platforms", country: "IT", providers: [{ name: "Test TV", id: 8 }], selected: [8] };
  for (const save of [false, true]) {
    const { calls, messages, button, step } = fixture(data, () => ({ status: "saved" }));
    await button(save ? "Salva e continua" : "Solo stasera").onclick();
    assert.equal(calls.length, Number(save));
    assert.match(messages[0], /Test TV/);
  }
});
test("MCP Apps bridge renders the selection once on repeated delivery", async () => {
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
      if (method === "ui/notifications/initialized") {
        deliver(deckData());
        deliver(deckData());
      }
      if (method === "tools/call") {
        requests.push(params.name);
        reply({ id, result: { structuredContent: { status: "selection_state", excluded: [] } } });
      }
    };
    doc.open();
    doc.write(html);
    doc.close();
    await new Promise((resolve) => setImmediate(resolve));
    assert.deepEqual(requests, ["selection_state"]);
    assert.equal(doc.querySelectorAll(".slide").length, 12);
    assert.equal(doc.querySelector(".counter").textContent, "1 / 12");
  } finally {
    host.close();
  }
});

test("reopening restores choice and previous views without a write", async () => {
  const { doc, button, calls } = fixture(deckData(), undefined, { chosen: 6, excluded: [2] });
  await new Promise((done) => setImmediate(done));
  assert.equal(doc.querySelector(".counter").textContent, "6 / 12");
  assert.ok(button("Scelto"));
  doc.querySelectorAll(".progress button")[1].click();
  assert.ok(button("Visto").disabled);
  assert.equal(calls.length, 0);
});
test("automatic save allows undo and writes exactly once", async () => {
  const { button, calls } = fixture(deckData(), () => ({ status: "saved", added: 1, preserved: 0 }));
  button("Già visto").click();
  button("Annulla").click();
  assert.equal(calls.length, 0);
  button("Già visto").click();
  await new Promise((done) => setTimeout(done, 2100));
  assert.equal(calls.length, 1);
  assert.ok(button("Visto").disabled);
});

test("card halves navigate within bounds and keep all five actions available", async () => {
  const { doc, calls, messages, button, step } = fixture(selection(0));
  const deck = doc.querySelector(".deck");
  deck.getBoundingClientRect = () => ({ left: 100, width: 320 });
  const click = (clientX) => deck.dispatchEvent(new doc.defaultView.MouseEvent("click", { clientX }));
  const position = () => doc.querySelector(".counter").textContent;
  click(230);
  assert.equal(position(), "1 / 3");
  click(300);
  assert.equal(position(), "2 / 3");
  step("Enter");
  click(410);
  assert.equal(position(), "3 / 3");
  click(230);
  assert.equal(position(), "2 / 3");
  assert.equal(doc.querySelectorAll(".dock button svg").length, 5);
  assert.equal(doc.querySelector("[aria-expanded]"), null);
  assert.equal(calls.length + messages.length, 0);
  await button("Dettagli").onclick();
  assert.match(messages[0], /Film 2.*senza spoiler/);
});

test("dragging and the subsequent click advance only once, even after reversing direction", () => {
  const { doc } = fixture(selection(0));
  const deck = doc.querySelector(".deck");
  Object.defineProperty(deck, "clientWidth", { value: 320 });
  deck.setPointerCapture = () => {};
  deck.onpointerdown({ pointerType: "mouse", button: 0, clientX: 310 });
  deck.onpointermove({ clientX: 50 });
  deck.onlostpointercapture();
  deck.onclick({ clientX: 50 });
  assert.equal(doc.querySelector(".counter").textContent, "2 / 3");
  deck.onpointerdown({ pointerType: "mouse", button: 0, clientX: 310 });
  deck.onpointermove({ clientX: 280 });
  deck.onpointermove({ clientX: 310 });
  deck.onlostpointercapture();
  deck.onclick({ clientX: 310 });
  assert.equal(doc.querySelector(".counter").textContent, "2 / 3");
});

test("MCP iframe reports intrinsic height after initialization, including growth and shrinkage", async () => {
  const { window: host } = new JSDOM("<iframe></iframe>", { runScripts: "dangerously" });
  const frame = host.document.querySelector("iframe").contentWindow;
  const messages = [];
  host.postMessage = (message) => messages.push(message);
  const send = (payload) =>
    frame.dispatchEvent(new frame.MessageEvent("message", { source: host, data: { jsonrpc: "2.0", ...payload } }));
  let resize;
  frame.ResizeObserver = class {
    constructor(callback) {
      resize = callback;
    }
    observe(target) {
      assert.equal(target, frame.document.body);
    }
  };
  frame.document.open();
  frame.document.write(html);
  frame.document.close();
  assert.equal(messages[0].method, "ui/initialize");
  assert.equal(resize, undefined);
  send({ id: messages[0].id, result: { hostContext: { containerDimensions: { maxHeight: 500 } } } });
  await new Promise(setImmediate);
  assert.equal(messages[1].method, "ui/notifications/initialized");
  const body = frame.document.body;
  assert.equal(body.style.getPropertyValue("--host-height"), "500px");
  send({ method: "ui/notifications/host-context-changed", params: { containerDimensions: { width: 736 } } });
  assert.equal(body.style.getPropertyValue("--host-height"), "");
  for (const height of [0, 540.58, 541, 689, 540.58]) {
    body.getBoundingClientRect = () => ({ height });
    resize();
  }
  assert.deepEqual(
    messages.slice(2).map(({ method, params }) => [method, params.height]),
    [541, 689, 541].map((height) => ["ui/notifications/size-changed", height]),
  );
  host.close();
});
