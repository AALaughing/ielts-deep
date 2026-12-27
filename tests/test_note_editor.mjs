import assert from "node:assert/strict";
import { escapeHtml, formatStudyNote, renderNoteHtml } from "../static/js/note_format.js";

// 1. Sentence note matching user's exact format with ` → `
const rawSentence = [
  "prevent sb. from doing sth. 有一个核心意思：让某人身上的某个动作或情况不发生。",
  "1.有人要做某事，被拦住了    阻止、不让",
  "The guard prevented him from entering the building. 保安拦住了他，没让他进楼。",
  "2.某个条件让人做不了某事    使……无法、让……没能",
  "Heavy snow prevented us from getting home. 大雪让我们没能回家。",
].join("\n");

const formattedSentence = formatStudyNote(rawSentence);
assert.equal(formattedSentence, [
  "prevent sb. from doing sth. 有一个核心意思：让某人身上的某个动作或情况不发生。",
  "",
  "1. 有人要做某事，被拦住了 → 阻止、不让",
  "The guard prevented him from entering the building. 保安拦住了他，没让他进楼。",
  "",
  "2. 某个条件让人做不了某事 → 使……无法、让……没能",
  "Heavy snow prevented us from getting home. 大雪让我们没能回家。",
].join("\n"));

// 2. Word note: POS bolding, multi-POS split, study labels, arrow separator
const rawWord = [
  "v. 处理，解决    应对问题",
  "We need to address this issue immediately. 我们需要立刻解决这个问题。",
  "n. 地址    演说    adj. 正式的",
  "句中用法:   这里表示“着手处理、应对”。",
].join("\n");

const formattedWord = formatStudyNote(rawWord);
assert.equal(formattedWord, [
  "**v.** 处理，解决 → 应对问题",
  "We need to address this issue immediately. 我们需要立刻解决这个问题。",
  "",
  "**n.** 地址 → 演说",
  "**adj.** 正式的",
  "",
  "**句中用法：** 这里表示“着手处理、应对”。",
].join("\n"));

// 3. Idempotence, bold-preserving label body, & 1-line note protection
assert.equal(formatStudyNote(formattedSentence), formattedSentence);
assert.equal(formatStudyNote(formattedWord), formattedWord);
assert.equal(
  formatStudyNote("句中用法：**重点** 搭配\nv. **主动** 处理"),
  "**句中用法：** **重点** 搭配\n\n**v.** **主动** 处理",
);
assert.equal(formatStudyNote("可观的；显著的"), "可观的；显著的");

// 4. Safe HTML rendering (XSS escaped + **bold** + `code`)
const rendered = renderNoteHtml("`<script>` **重要** `from` <a>");
assert.equal(
  rendered,
  '<code class="note-code">&lt;script&gt;</code> <strong>重要</strong> <code class="note-code">from</code> &lt;a&gt;',
);
assert.equal(escapeHtml('a&"b'), "a&amp;&quot;b");

console.log("Note formatter & safe renderer checks passed.");
