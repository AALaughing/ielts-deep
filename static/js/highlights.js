import { esc, showModal } from "./ui.js";
import { formatStudyNote, renderNoteHtml } from "./note_format.js";

export { formatStudyNote, renderNoteHtml };

const COLORS = new Set(["yellow", "blue", "pink"]);
export const HIGHLIGHT_CHOICES = [
  ["yellow", "不理解"],
  ["blue", "做题关键"],
  ["pink", "句中单词"],
];

export function normalizeHighlightColor(color) {
  if (color === "none") return "none";
  if (color === "pink") return "pink";
  if (color === "blue" || color === "green" || color === "cyan") return "blue";
  return "yellow";
}

export function preferredHighlightColor(info, annotations) {
  const quote = String(info?.quote || "").trim();
  const singleWord = /^[\p{L}\p{N}]+(?:['’-][\p{L}\p{N}]+)*$/u.test(quote);
  if (!singleWord) return "yellow";
  const insideSentence = (annotations || []).some((annotation) => {
    const color = normalizeHighlightColor(annotation.color);
    return annotation.blockId === info.blockId
      && color !== "pink"
      && color !== "none"
      && annotation.startOffset <= info.startOffset
      && annotation.endOffset >= info.endOffset
      && (annotation.endOffset - annotation.startOffset) > (info.endOffset - info.startOffset);
  });
  return insideSentence ? "pink" : "yellow";
}
const WORD_TOKEN_RE = /[\p{L}\p{N}_]+(?:(?:['’]|-)[\p{L}\p{N}_]+)*/gu;

export function blockText(block) {
  return (block?.runs || []).map((run) => run.text || "").join("");
}

function normalizeWithOffsets(text) {
  let value = "";
  const offsets = [];
  for (let offset = 0; offset < text.length;) {
    const character = String.fromCodePoint(text.codePointAt(offset));
    const normalized = /[\p{L}\p{N}]/u.test(character) ? character.toLowerCase() : "";
    value += normalized;
    for (let i = 0; i < normalized.length; i += 1) offsets.push({ start: offset, end: offset + character.length });
    offset += character.length;
  }
  return { value, offsets };
}

function isIgnoredNode(node) {
  const el = node?.nodeType === Node.ELEMENT_NODE ? node : node?.parentElement;
  return Boolean(el?.closest?.(".gap-wrap, .question-review-correct-inline, select, option"));
}

function collectTextNodes(target) {
  const walker = document.createTreeWalker(target, NodeFilter.SHOW_TEXT);
  const nodes = [];
  let current;
  while ((current = walker.nextNode())) {
    if (!isIgnoredNode(current)) nodes.push(current);
  }
  return nodes;
}

function visibleBlockText(target) {
  return collectTextNodes(target).map((node) => node.data).join("");
}

export function repeatedNoteReferences(passageEl, annotations) {
  const references = new Map();
  if (!passageEl) return references;

  const blocks = Array.from(passageEl.querySelectorAll(".block[data-block-id]"))
    .map((blockEl, index) => {
      const target = blockEl.querySelector("p");
      if (!target) return null;
      const text = visibleBlockText(target);
      return {
        blockId: blockEl.dataset.blockId,
        order: index,
        text,
        normalized: normalizeWithOffsets(text),
      };
    })
    .filter(Boolean);
  const blockById = new Map(blocks.map((block) => [block.blockId, block]));
  const blockOrder = new Map(blocks.map((block) => [block.blockId, block.order]));
  const notes = (annotations || [])
    .filter((annotation) => annotation.note?.trim() && blockById.has(annotation.blockId))
    .map((annotation) => {
      const key = normalizeWithOffsets(String(annotation.quote || "")).value;
      if (!key) return null;
      return {
        annotation,
        block: blockById.get(annotation.blockId),
        key,
      };
    })
    .filter(Boolean)
    .sort((a, b) => blockOrder.get(a.block.blockId) - blockOrder.get(b.block.blockId)
      || a.annotation.startOffset - b.annotation.startOffset
      || Number(a.annotation.id) - Number(b.annotation.id));

  const annotatedPhrases = new Set();
  const candidates = [];
  for (const source of notes) {
    if (annotatedPhrases.has(source.key)) continue;
    annotatedPhrases.add(source.key);
    for (const block of blocks) {
      if (block.order < source.block.order) continue;
      const normalized = block.normalized;
      let searchFrom = 0;
      while (searchFrom <= normalized.value.length - source.key.length) {
        const matchAt = normalized.value.indexOf(source.key, searchFrom);
        if (matchAt < 0) break;
        searchFrom = matchAt + 1;
        const startOffset = normalized.offsets[matchAt]?.start;
        const endOffset = normalized.offsets[matchAt + source.key.length - 1]?.end;
        if (!Number.isInteger(startOffset) || !Number.isInteger(endOffset)) continue;
        if (block.order === source.block.order && startOffset < source.annotation.endOffset) continue;
        const before = block.text.slice(0, startOffset);
        const after = block.text.slice(endOffset);
        if ((before && /[\p{L}\p{N}_]$/u.test(before)) || (after && /^[\p{L}\p{N}_]/u.test(after))) continue;
        const exactAnnotation = (annotations || []).some((annotation) => annotation.blockId === block.blockId
          && startOffset === annotation.startOffset && endOffset === annotation.endOffset);
        if (exactAnnotation) continue;
        candidates.push({
          block,
          startOffset,
          endOffset,
          source,
        });
      }
    }
  }

  candidates.sort((a, b) => a.block.order - b.block.order
    || a.startOffset - b.startOffset
    || (b.endOffset - b.startOffset) - (a.endOffset - a.startOffset)
    || Number(a.source.annotation.id) - Number(b.source.annotation.id));
  for (const candidate of candidates) {
    const existing = references.get(candidate.block.blockId) || [];
    if (existing.some((reference) => candidate.startOffset === reference.startOffset
      && candidate.endOffset === reference.endOffset)) continue;
    existing.push({
      id: candidate.source.annotation.id,
      startOffset: candidate.startOffset,
      endOffset: candidate.endOffset,
      quote: candidate.block.text.slice(candidate.startOffset, candidate.endOffset),
      note: candidate.source.annotation.note,
      color: candidate.source.annotation.color,
      alias: true,
    });
    references.set(candidate.block.blockId, existing);
  }
  return references;
}

export function applyHighlights(blockEl, annotations, references = [], evidenceRanges = [], searchRanges = [], vocabHits = []) {
  if (!blockEl) return;
  const target = blockEl.querySelector("p") || blockEl;
  target.querySelectorAll("mark.hl, .hl-reference, mark.hl-evidence, mark.hl-search, span.hl-vocab").forEach((mark) => {
    mark.replaceWith(...Array.from(mark.childNodes));
  });
  target.normalize();
  const textNodes = collectTextNodes(target);
  const text = textNodes.map((node) => node.data).join("");
  const evidenceItems = (evidenceRanges || []).map((ev, index) => ({
    id: `ev-${index}`,
    startOffset: Number(ev.startOffset ?? ev.start ?? 0),
    endOffset: Number(ev.endOffset ?? ev.end ?? 0),
    evidence: true,
  }));
  const searchItems = (searchRanges || []).map((sr, index) => ({
    id: `sr-${index}`,
    startOffset: Number(sr.startOffset ?? sr.start ?? 0),
    endOffset: Number(sr.endOffset ?? sr.end ?? 0),
    search: true,
    active: Boolean(sr.active),
  }));
  const vocabItems = (vocabHits || []).map((vh, index) => ({
    id: `vc-${index}`,
    startOffset: Number(vh.s ?? vh.startOffset ?? 0),
    endOffset: Number(vh.e ?? vh.endOffset ?? 0),
    vocab: true,
    hit: vh,
  }));
  const valid = [...(annotations || []), ...(references || []), ...evidenceItems, ...searchItems, ...vocabItems]
    .filter((a) => Number.isInteger(a.startOffset) && Number.isInteger(a.endOffset) && a.startOffset >= 0 && a.endOffset > a.startOffset && a.endOffset <= text.length)
    .sort((a, b) => a.startOffset - b.startOffset || b.endOffset - a.endOffset);
  let nodeOffset = 0;
  for (const original of textNodes) {
    const nodeStart = nodeOffset;
    const nodeEnd = nodeStart + original.data.length;
    nodeOffset = nodeEnd;
    const boundaries = [...new Set([
      nodeStart,
      nodeEnd,
      ...valid.flatMap((a) => [a.startOffset, a.endOffset]).filter((at) => at > nodeStart && at < nodeEnd),
    ])].sort((a, b) => a - b);
    const fragment = document.createDocumentFragment();
    for (let i = 0; i < boundaries.length - 1; i += 1) {
      const start = boundaries[i];
      const end = boundaries[i + 1];
      if (end <= start) continue;
      const active = valid.filter((a) => a.startOffset <= start && a.endOffset >= end);
      let node = document.createTextNode(original.data.slice(start - nodeStart, end - nodeStart));
      if (!active.length) {
        fragment.append(node);
        continue;
      }
      active.sort((a, b) => {
        if (Boolean(a.vocab) !== Boolean(b.vocab)) return a.vocab ? -1 : 1;
        const lengthOrder = (a.endOffset - a.startOffset) - (b.endOffset - b.startOffset);
        if (lengthOrder) return lengthOrder;
        if (Boolean(a.search) !== Boolean(b.search)) return a.search ? -1 : 1;
        if (Boolean(a.evidence) !== Boolean(b.evidence)) return a.evidence ? -1 : 1;
        return Number(b.id) - Number(a.id);
      });
      for (const annotation of active) {
        if (annotation.vocab) {
          const hit = annotation.hit;
          const span = document.createElement("span");
          const isVar = hit.t && hit.t !== "exact";
          span.className = `hl-vocab ${isVar ? "hl-vocab-variant" : "hl-vocab-exact"}`;
          span.dataset.vocabKey = String(hit.k || "");
          span.dataset.vocabLemma = String(hit.l || "");
          span.dataset.vocabLemmaKey = String(hit.lk || "");
          span.dataset.vocabType = String(hit.t || "exact");
          span.dataset.vocabChange = String(hit.c || "");
          span.dataset.vocabStart = String(annotation.startOffset);
          span.dataset.vocabEnd = String(annotation.endOffset);
          span.title = isVar
            ? `${hit.w}（${hit.c} · 真经原型：${hit.l}）点击查看精讲`
            : `${hit.w}（雅思词汇真经）点击查看精讲`;
          span.append(node);
          node = span;
          continue;
        }
        if (annotation.search) {
          const mark = document.createElement("mark");
          mark.className = annotation.active ? "hl-search active" : "hl-search";
          mark.append(node);
          node = mark;
          continue;
        }
        if (annotation.evidence) {
          const mark = document.createElement("mark");
          mark.className = "hl-evidence";
          mark.append(node);
          node = mark;
          continue;
        }
        const hiddenHighlight = annotation.alias || annotation.color === "none";
        const mark = document.createElement(hiddenHighlight ? "span" : "mark");
        mark.className = hiddenHighlight
          ? "hl-reference"
          : `hl ${COLORS.has(normalizeHighlightColor(annotation.color)) ? normalizeHighlightColor(annotation.color) : "yellow"} ${annotation.note ? "note" : ""}`.trim();
        mark.dataset.annotationId = String(annotation.id);
        mark.append(node);
        node = mark;
      }
      fragment.append(node);
    }
    original.replaceWith(fragment);
  }
}

export function bindAnnotationNotePreview(root, getAnnotations) {
  if (!root) return () => {};
  const selector = "mark.hl[data-annotation-id], .hl-reference[data-annotation-id]";
  let card = null;
  let anchor = null;
  let pendingTarget = null;
  let showTimer = null;
  let hideTimer = null;

  const clearShowTimer = () => {
    window.clearTimeout(showTimer);
    showTimer = null;
    pendingTarget = null;
  };
  const clearHideTimer = () => {
    window.clearTimeout(hideTimer);
    hideTimer = null;
  };
  const close = () => {
    clearShowTimer();
    clearHideTimer();
    card?.remove();
    card = null;
    anchor = null;
  };
  const position = () => {
    if (!card || !anchor?.isConnected) return;
    const rect = anchor.getBoundingClientRect();
    card.style.maxWidth = `${Math.max(260, Math.min(540, window.innerWidth - 24))}px`;
    const size = card.getBoundingClientRect();
    const left = Math.max(8, Math.min(rect.left, window.innerWidth - size.width - 8));
    let top = rect.bottom + 5;
    if (top + size.height > window.innerHeight - 8) top = Math.max(8, rect.top - size.height - 5);
    card.style.left = `${left}px`;
    card.style.top = `${top}px`;
  };
  const show = (target, annotation) => {
    clearHideTimer();
    if (card && anchor === target) {
      position();
      return;
    }
    card?.remove();
    anchor = target;
    card = document.createElement("div");
    card.className = "annotation-preview";
    card.setAttribute("role", "tooltip");
    const quote = document.createElement("div");
    quote.className = "annotation-preview-quote";
    quote.textContent = annotation.quote || "";
    const note = document.createElement("div");
    note.className = "annotation-preview-note";
    note.innerHTML = renderNoteHtml(annotation.note || "");
    card.append(quote, note);
    card.addEventListener("pointerenter", clearHideTimer);
    card.addEventListener("pointerleave", (event) => {
      if (event.relatedTarget && anchor?.contains(event.relatedTarget)) {
        clearHideTimer();
        return;
      }
      hideTimer = window.setTimeout(close, 400);
    });
    document.body.append(card);
    position();
  };
  const annotationFor = (target) => (getAnnotations() || [])
    .find((annotation) => String(annotation.id) === String(target.dataset.annotationId));

  const onPointerOver = (event) => {
    if (event.pointerType === "touch") return;
    const target = event.target.closest?.(selector);
    if (!target || !root.contains(target) || (event.relatedTarget && target.contains(event.relatedTarget))) return;
    const annotation = annotationFor(target);
    if (!annotation?.note) return;
    clearHideTimer();
    if (anchor === target && card) return;
    clearShowTimer();
    pendingTarget = target;
    showTimer = window.setTimeout(() => {
      if (pendingTarget !== target || !target.isConnected) return;
      const selection = window.getSelection();
      if (selection && !selection.isCollapsed) return;
      const current = annotationFor(target);
      if (current?.note) show(target, current);
      pendingTarget = null;
      showTimer = null;
    }, 300);
  };
  const onPointerOut = (event) => {
    const target = event.target.closest?.(selector);
    const next = event.relatedTarget;
    if (target && target === pendingTarget && !target.contains(next)) clearShowTimer();
    if (target !== anchor || target.contains(next) || card?.contains(next)) return;
    hideTimer = window.setTimeout(close, 400);
  };
  const onPointerDown = () => close();
  const onScroll = () => close();

  root.addEventListener("pointerover", onPointerOver);
  root.addEventListener("pointerout", onPointerOut);
  root.addEventListener("pointerdown", onPointerDown);
  root.addEventListener("scroll", onScroll, true);
  window.addEventListener("resize", onScroll);

  const cleanup = () => {
    close();
    root.removeEventListener("pointerover", onPointerOver);
    root.removeEventListener("pointerout", onPointerOut);
    root.removeEventListener("pointerdown", onPointerDown);
    root.removeEventListener("scroll", onScroll, true);
    window.removeEventListener("resize", onScroll);
  };
  cleanup.hide = close;
  return cleanup;
}

function offsetIn(target, node, offset) {
  if (!node || isIgnoredNode(node)) return null;
  const textNodes = collectTextNodes(target);
  if (node.nodeType === Node.TEXT_NODE) {
    let total = 0;
    for (const current of textNodes) {
      if (current === node) return total + offset;
      total += current.data.length;
    }
    return null;
  }
  const probe = document.createRange();
  try {
    probe.setStart(node, offset);
    probe.collapse(true);
  } catch {
    return null;
  }
  let total = 0;
  for (const current of textNodes) {
    if (probe.comparePoint(current, 0) >= 0) break;
    total += current.data.length;
  }
  return total;
}

export function selectionInfo(blockEl) {
  const selection = window.getSelection();
  if (!selection || selection.rangeCount === 0 || selection.isCollapsed) return null;
  const range = selection.getRangeAt(0);
  const target = blockEl.querySelector("p") || blockEl;
  if (!target.contains(range.commonAncestorContainer)) return null;
  const start = offsetIn(target, range.startContainer, range.startOffset);
  const end = offsetIn(target, range.endContainer, range.endOffset);
  if (start === null || end === null) return null;
  const from = Math.min(start, end);
  const to = Math.max(start, end);
  if (to - from < 1) return null;
  const text = visibleBlockText(target);
  let quoteStart = from;
  let quoteEnd = to;
  const isWordChar = (ch) => Boolean(ch) && /[\p{L}\p{N}_'’-]/u.test(ch);
  if (quoteStart > 0 && quoteStart < text.length && isWordChar(text[quoteStart]) && isWordChar(text[quoteStart - 1])) {
    while (quoteStart > 0 && isWordChar(text[quoteStart - 1])) quoteStart -= 1;
  }
  if (quoteEnd > 0 && quoteEnd < text.length && isWordChar(text[quoteEnd - 1]) && isWordChar(text[quoteEnd])) {
    while (quoteEnd < text.length && isWordChar(text[quoteEnd])) quoteEnd += 1;
  }
  while (quoteStart < quoteEnd && /\s/u.test(text[quoteStart])) quoteStart += 1;
  while (quoteEnd > quoteStart && /\s/u.test(text[quoteEnd - 1])) quoteEnd -= 1;
  const selectedWords = Array.from(text.slice(quoteStart, quoteEnd).matchAll(WORD_TOKEN_RE));
  if (selectedWords.length === 1) {
    quoteStart += selectedWords[0].index;
    quoteEnd = quoteStart + selectedWords[0][0].length;
  }
  return {
    blockId: blockEl.dataset.blockId,
    startOffset: quoteStart,
    endOffset: quoteEnd,
    quote: text.slice(quoteStart, quoteEnd),
    rect: range.getBoundingClientRect(),
  };
}

let activeMenuCleanup = null;

export function hideSelectionMenu() {
  if (activeMenuCleanup) {
    activeMenuCleanup();
    activeMenuCleanup = null;
  }
  document.querySelectorAll(".selection-menu").forEach((node) => node.remove());
}

export function showSelectionMenu(rect, { onHighlight, onNote, onCopy, preferredColor = "yellow" }) {
  hideSelectionMenu();
  const menu = document.createElement("div");
  menu.className = "selection-menu";

  for (const [color, title] of HIGHLIGHT_CHOICES) {
    const choice = document.createElement("button");
    choice.type = "button";
    choice.className = `hl-choice ${color}${color === preferredColor ? " preferred" : ""}`;
    choice.title = title;
    choice.setAttribute("aria-label", title);
    choice.innerHTML = `<span class="hl-swatch ${color}" aria-hidden="true"></span><span>${title}</span>`;
    choice.addEventListener("click", () => {
      hideSelectionMenu();
      onHighlight(color);
    });
    menu.append(choice);
  }

  const sep = document.createElement("span");
  sep.className = "menu-sep";
  menu.append(sep);

  const note = document.createElement("button");
  note.type = "button";
  note.textContent = "记笔记";
  note.addEventListener("click", () => {
    hideSelectionMenu();
    onNote();
  });
  menu.append(note);

  if (onCopy) {
    const copy = document.createElement("button");
    copy.type = "button";
    copy.textContent = "复制";
    copy.addEventListener("click", () => {
      hideSelectionMenu();
      onCopy();
    });
    menu.append(copy);
  }

  document.body.append(menu);
  const menuWidth = menu.offsetWidth || 240;
  const top = Math.min(window.innerHeight - 54, Math.max(8, rect.bottom + 6));
  const left = Math.min(window.innerWidth - menuWidth - 8, Math.max(8, rect.left));
  menu.style.top = `${top}px`;
  menu.style.left = `${left}px`;
  const close = (event) => {
    if (!menu.contains(event.target)) hideSelectionMenu();
  };
  const timer = window.setTimeout(() => document.addEventListener("mousedown", close), 0);
  activeMenuCleanup = () => {
    window.clearTimeout(timer);
    document.removeEventListener("mousedown", close);
    menu.remove();
  };
}

const AUTO_PASTE_KEY = "ielts:note-auto-paste";
const BLOCK_TAGS = new Set(["DIV", "P", "LI", "H1", "H2", "H3", "H4", "H5", "H6", "BLOCKQUOTE", "PRE", "TR"]);

function isBoldElement(el) {
  if (!el || el.nodeType !== Node.ELEMENT_NODE) return false;
  if (el.tagName === "B" || el.tagName === "STRONG") return true;
  const fw = String(el.style?.fontWeight || "").toLowerCase();
  if (fw === "bold" || fw === "bolder") return true;
  const num = Number(fw);
  return Number.isFinite(num) && num >= 600;
}

function wrapBoldSegments(text) {
  return String(text || "")
    .split("\n")
    .map((line) => {
      const m = /^(\s*)(.*?)(\s*)$/.exec(line);
      if (!m || !m[2]) return line;
      return `${m[1]}**${m[2]}**${m[3]}`;
    })
    .join("\n");
}

function serializeNodes(node, inBold = false, inCode = false) {
  let out = "";
  const children = Array.from(node.childNodes || []);
  for (let i = 0; i < children.length; i += 1) {
    const child = children[i];
    if (child.nodeType === Node.TEXT_NODE) {
      const clean = child.data.replace(/\u00A0/g, " ").replace(/\u200B/g, "");
      if (!clean) continue;
      if (inCode) {
        out += `\`${clean.replace(/`/g, "'")}\``;
      } else if (inBold) {
        out += wrapBoldSegments(clean);
      } else {
        out += clean;
      }
      continue;
    }
    if (child.nodeType !== Node.ELEMENT_NODE) continue;
    const tag = child.tagName;
    if (tag === "BR") {
      // Skip placeholder trailing <br> inside an otherwise populated block element.
      const isTrailingBlockBr = i === children.length - 1
        && node !== node.getRootNode?.()
        && BLOCK_TAGS.has(node.tagName)
        && children.length > 1;
      if (!isTrailingBlockBr) out += "\n";
      continue;
    }
    if (BLOCK_TAGS.has(tag)) {
      if (out && !out.endsWith("\n")) out += "\n";
      const innerOnlyBr = child.childNodes.length === 1 && child.firstChild?.tagName === "BR";
      if (innerOnlyBr) {
        out += "\n";
      } else {
        const inner = serializeNodes(child, inBold || isBoldElement(child), inCode || tag === "CODE");
        out += inner;
        if (i < children.length - 1 && !inner.endsWith("\n")) out += "\n";
      }
      continue;
    }
    out += serializeNodes(child, inBold || isBoldElement(child), inCode || tag === "CODE");
  }
  return out;
}

export function serializeNoteEditor(editorEl) {
  if (!editorEl) return "";
  return serializeNodes(editorEl)
    .replace(/\*\*\*\*/g, "")
    .replace(/\n{3,}/g, "\n\n")
    .replace(/^\n+|\n+$/g, "");
}

function clipboardToMarkdown(clipboardData) {
  const html = clipboardData?.getData?.("text/html") || "";
  if (html && typeof DOMParser !== "undefined") {
    try {
      const doc = new DOMParser().parseFromString(html, "text/html");
      doc.querySelectorAll("script, style, meta, link").forEach((el) => el.remove());
      const md = serializeNodes(doc.body)
        .replace(/\*\*\*\*/g, "")
        .replace(/\n{3,}/g, "\n\n")
        .trim();
      if (md) return md;
    } catch {
      // Fall back to plain text.
    }
  }
  return (clipboardData?.getData?.("text/plain") || "").replace(/\r\n?/g, "\n");
}

function placeCaretAtEnd(el) {
  el.focus();
  const sel = window.getSelection();
  if (!sel) return;
  const range = document.createRange();
  range.selectNodeContents(el);
  range.collapse(false);
  sel.removeAllRanges();
  sel.addRange(range);
}

function insertHtmlAtSelection(editor, html) {
  const sel = window.getSelection();
  if (!sel || sel.rangeCount === 0 || !editor.contains(sel.getRangeAt(0).commonAncestorContainer)) {
    editor.insertAdjacentHTML("beforeend", html);
    placeCaretAtEnd(editor);
    return;
  }
  const range = sel.getRangeAt(0);
  range.deleteContents();
  const tpl = document.createElement("template");
  tpl.innerHTML = html;
  const frag = tpl.content;
  const lastNode = frag.lastChild;
  range.insertNode(frag);
  if (lastNode) {
    const nextRange = document.createRange();
    nextRange.setStartAfter(lastNode);
    nextRange.collapse(true);
    sel.removeAllRanges();
    sel.addRange(nextRange);
  }
}

function readAutoPasteSetting() {
  try {
    return localStorage.getItem(AUTO_PASTE_KEY) !== "0";
  } catch {
    return true;
  }
}

export function createNoteEditor({ initialValue = "", id = "note-editor" } = {}) {
  const wrap = document.createElement("div");
  wrap.className = "note-editor-wrap";
  const autoPaste = readAutoPasteSetting();
  wrap.innerHTML = `
    <div class="note-editor-toolbar">
      <button type="button" class="note-tool-btn" data-note-bold title="加粗 / 取消加粗 (Ctrl+B)"><b>B</b> 加粗</button>
      <button type="button" class="note-tool-btn" data-note-format title="按英语笔记结构一键整理格式">一键排版</button>
      <button type="button" class="note-tool-btn" data-note-undo disabled title="撤回上一次自动排版">撤回</button>
      <label class="check tiny note-auto-paste" title="从网页或词典粘贴多行/多空格文本时自动整理格式">
        <input type="checkbox" data-note-auto-paste ${autoPaste ? "checked" : ""}> 粘贴时自动排版
      </label>
    </div>
    <div class="note-rich-editor" id="${esc(id)}" contenteditable="true" role="textbox" aria-multiline="true" data-placeholder="输入笔记或粘贴解析，选中文字按 Ctrl+B 加粗…"></div>`;

  const editor = wrap.querySelector(".note-rich-editor");
  const boldBtn = wrap.querySelector("[data-note-bold]");
  const formatBtn = wrap.querySelector("[data-note-format]");
  const undoBtn = wrap.querySelector("[data-note-undo]");
  const autoPasteInput = wrap.querySelector("[data-note-auto-paste]");
  const undoStack = [];

  const getValue = () => serializeNoteEditor(editor);
  const setValue = (md) => {
    editor.innerHTML = renderNoteHtml(md || "");
  };
  setValue(initialValue);

  const syncButtons = () => {
    undoBtn.disabled = undoStack.length === 0;
    const sel = window.getSelection();
    const inside = Boolean(sel && sel.rangeCount > 0 && editor.contains(sel.getRangeAt(0).commonAncestorContainer));
    let isBold = false;
    if (inside) {
      try {
        isBold = document.queryCommandState("bold");
      } catch {
        isBold = false;
      }
    }
    boldBtn.classList.toggle("active", isBold);
  };

  const toggleBold = () => {
    editor.focus();
    try {
      document.execCommand("bold");
    } catch {
      // Fallback ignored if unsupported.
    }
    syncButtons();
  };

  const applyFormat = ({ fromPaste = false } = {}) => {
    const raw = getValue();
    const formatted = formatStudyNote(raw);
    if (!formatted || formatted === raw) {
      if (!fromPaste) syncButtons();
      return false;
    }
    undoStack.push(raw);
    setValue(formatted);
    placeCaretAtEnd(editor);
    syncButtons();
    return true;
  };

  boldBtn.addEventListener("mousedown", (e) => {
    e.preventDefault();
    toggleBold();
  });
  formatBtn.addEventListener("click", () => {
    applyFormat({ fromPaste: false });
    editor.focus();
  });
  undoBtn.addEventListener("click", () => {
    if (!undoStack.length) return;
    const prev = undoStack.pop();
    setValue(prev);
    placeCaretAtEnd(editor);
    syncButtons();
  });
  autoPasteInput.addEventListener("change", () => {
    try {
      localStorage.setItem(AUTO_PASTE_KEY, autoPasteInput.checked ? "1" : "0");
    } catch {
      // Ignore storage errors.
    }
  });

  editor.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && !event.altKey && event.key.toLowerCase() === "b") {
      event.preventDefault();
      toggleBold();
    }
  });
  editor.addEventListener("keyup", syncButtons);
  editor.addEventListener("mouseup", syncButtons);
  editor.addEventListener("input", syncButtons);
  editor.addEventListener("paste", (event) => {
    event.preventDefault();
    const pastedMd = clipboardToMarkdown(event.clipboardData);
    if (!pastedMd) return;
    insertHtmlAtSelection(editor, renderNoteHtml(pastedMd));
    if (autoPasteInput.checked) {
      applyFormat({ fromPaste: true });
    } else {
      syncButtons();
    }
  });

  return {
    el: wrap,
    editor,
    getValue,
    setValue,
    focus: () => placeCaretAtEnd(editor),
  };
}

export function highlightElement(annotations, annotationId) {
  return (annotations || []).find((a) => String(a.id) === String(annotationId)) || null;
}

export function noteDialog(annotation, { onSave, onDelete, onUnhighlight }) {
  const body = document.createElement("div");
  let unhighlightNote = annotation.note || "";
  body.innerHTML = `<p class="small muted">${esc(annotation.quote || "")}</p>`;
  const noteField = document.createElement("div");
  noteField.className = "field";
  const noteLabel = document.createElement("span");
  noteLabel.textContent = "笔记内容";
  const editor = createNoteEditor({ initialValue: annotation.note || "", id: "note-text" });
  noteField.append(noteLabel, editor.el);
  const colorWrap = document.createElement("div");
  colorWrap.innerHTML = `
    <label class="field mt-2"><span>高亮颜色</span>
      <select id="note-color">
        <option value="yellow" ${normalizeHighlightColor(annotation.color) === "yellow" ? "selected" : ""}>不理解</option>
        <option value="blue" ${normalizeHighlightColor(annotation.color) === "blue" ? "selected" : ""}>做题关键</option>
        <option value="pink" ${normalizeHighlightColor(annotation.color) === "pink" ? "selected" : ""}>句中单词</option>
        <option value="none" ${annotation.color === "none" ? "selected" : ""}>取消高亮（仅保留笔记）</option>
      </select>
    </label>`;
  body.append(noteField, colorWrap.firstElementChild);
  const actions = [
    {
      label: "取消高亮",
      value: "unhighlight",
      onClick: () => {
        unhighlightNote = editor.getValue();
        return true;
      },
    },
    ...(annotation.note?.trim() ? [{ label: "删除标注", value: "delete", danger: true }] : []),
    { label: "取消", value: null },
    {
      label: "保存",
      value: "save",
      primary: true,
      onClick: () => {
        const note = editor.getValue();
        const color = document.getElementById("note-color")?.value || "yellow";
        onSave({ note, color });
        return true;
      },
    },
  ];
  return showModal({
    title: "编辑高亮与笔记",
    body,
    actions,
    onMount: () => {
      editor.focus();
    },
  }).then((action) => {
    if (action === "delete") onDelete();
    if (action === "unhighlight") onUnhighlight({ note: unhighlightNote });
  });
}
