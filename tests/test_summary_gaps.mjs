import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { SourceTextModule, SyntheticModule } from "node:vm";

const source = new SourceTextModule(readFileSync(
  new URL("../static/js/questions.js", import.meta.url), "utf8"));
await source.link(() => new SyntheticModule(["esc", "mediaUrl"], function () {
  this.setExport("esc", (value) => String(value));
  this.setExport("mediaUrl", () => "");
}));
await source.evaluate();
const { renderRun, bindGroupEvents } = source.namespace;

const item = { id: "r30", numbers: [30], input: "single",
  options: [{ id: "A", text: "first" }, { id: "F", text: "communication" }] };
const items = new Map([[item.id, item]]);
const html = renderRun({ type: "gap", itemId: item.id }, {
  items, answers: { r30: { kind: "single", optionId: "F" } },
});
assert.match(html, /<select/);
assert.match(html, /value="F" selected/);
assert.doesNotMatch(html, /<input/);
assert.match(renderRun({ type: "gap", itemId: item.id }, { items, disabled: true }), / disabled/);

const inputItem = { id: "r4", numbers: [4], input: "text" };
assert.match(renderRun({ type: "gap", itemId: "r4" }, {
  items: new Map([["r4", inputItem]]), answers: { r4: { kind: "text", value: "clerks" } },
}), /<input[^>]+value="clerks"/);

const listeners = {};
const select = { dataset: { itemId: "r30" }, value: "F",
  addEventListener(event, callback) { listeners[event] = callback; } };
const changes = [];
const root = { querySelectorAll(selector) {
  return selector === "select[data-item-id]" ? [select] : [];
} };
bindGroupEvents(root, (...args) => changes.push(args));
listeners.change();
assert.deepEqual(changes[0], ["r30", { kind: "single", optionId: "F" }]);
select.value = "";
listeners.change();
assert.deepEqual(changes[1], ["r30", { kind: "single", optionId: null }]);
delete listeners.change;
bindGroupEvents(root, () => assert.fail("read-only input changed"), { disabled: true });
assert.equal(listeners.change, undefined);
console.log("Summary gaps: selection, saved answer, read-only review, text fallback, and answer shape passed.");
