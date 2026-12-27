const POS_SOURCE = "(?:n|v|vt|vi|adj|adv|prep|conj|pron|phr|num|art|interj)\\.";
const SPLIT_MULTI_POS_RE = new RegExp(`(?:\\t| {2,})(?=(?:\\*\\*)?${POS_SOURCE}(?:\\*\\*)?(?:\\s|$))`, "gi");
const LABELS = "句中用法|常见搭配|固定搭配|同义替换|同义词|反义词|派生词|辨析|例句|注意|补充|核心意思";
const POS_LINE_RE = new RegExp(`^(?:\\*\\*(${POS_SOURCE})\\*\\*|(${POS_SOURCE}))\\s*(.*)$`, "i");
const NUM_PREFIX_RE = /^(?:(\d{1,2})\s*[.、．)]\s*|([①②③④⑤⑥⑦⑧⑨⑩])\s*)(.+)$/;
const LABEL_PREFIX_RE = new RegExp(
  `^(?:\\*\\*\\s*(${LABELS})\\s*[：:]?\\s*\\*\\*\\s*[：:]?|(${LABELS})\\s*[：:])\\s*(.*)$`,
);
const CIRCLED_NUM_MAP = {
  "①": "1", "②": "2", "③": "3", "④": "4", "⑤": "5",
  "⑥": "6", "⑦": "7", "⑧": "8", "⑨": "9", "⑩": "10",
};

export function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

/**
 * Safely render lightweight Markdown note text (`**bold**` and `` `code` ``).
 */
export function renderNoteHtml(markdownText) {
  const escaped = escapeHtml(String(markdownText ?? ""));
  return escaped
    .replace(/\*\*([^*\n]+?)\*\*/g, "<strong>$1</strong>")
    .replace(/`([^`\n]+?)`/g, '<code class="note-code">$1</code>');
}

function collapseSpacesToArrow(text) {
  if (!/(?:\t| {2,})/.test(text)) return text;
  const parts = text
    .split(/(?:\t+| {2,})/)
    .map((s) => s.trim())
    .filter(Boolean);
  if (parts.length <= 1) return parts[0] || "";
  return parts.join(" → ").replace(/\s*→\s*→\s*/g, " → ");
}

function normalizePosPrefix(text) {
  const m = POS_LINE_RE.exec(text);
  if (!m) return null;
  const pos = (m[1] || m[2]).toLowerCase();
  const body = (m[3] || "").trim();
  return body ? `**${pos}** ${body}` : `**${pos}**`;
}

function classifyLine(line) {
  const labelMatch = LABEL_PREFIX_RE.exec(line);
  if (labelMatch) {
    const label = labelMatch[1] || labelMatch[2];
    const body = collapseSpacesToArrow((labelMatch[3] || "").trim());
    return { kind: "label", text: body ? `**${label}：** ${body}` : `**${label}：**` };
  }
  const numMatch = NUM_PREFIX_RE.exec(line);
  if (numMatch) {
    const num = numMatch[1] || CIRCLED_NUM_MAP[numMatch[2]] || "1";
    const rest = collapseSpacesToArrow((numMatch[3] || "").trim());
    const posNorm = normalizePosPrefix(rest);
    return { kind: "numbered", text: `${num}. ${posNorm || rest}` };
  }
  const arrowLine = collapseSpacesToArrow(line);
  const posLine = normalizePosPrefix(arrowLine);
  if (posLine) {
    return { kind: "pos", text: posLine };
  }
  return { kind: "text", text: arrowLine };
}

/**
 * Normalize messy pasted/typed English study notes into clean structured Markdown.
 */
export function formatStudyNote(rawText) {
  const normalized = String(rawText ?? "")
    .replace(/\r\n?/g, "\n")
    .replace(/\u3000/g, " ")
    .replace(/[ \t]+\n/g, "\n");
  const rawLines = normalized.split("\n");
  const nonEmpty = rawLines.map((l) => l.trim()).filter(Boolean);
  if (!nonEmpty.length) return "";

  if (
    nonEmpty.length === 1
    && !NUM_PREFIX_RE.test(nonEmpty[0])
    && !POS_LINE_RE.test(nonEmpty[0])
    && !LABEL_PREFIX_RE.test(nonEmpty[0])
    && !/(?:\t| {2,})/.test(nonEmpty[0])
  ) {
    return nonEmpty[0];
  }

  const tokens = [];
  for (const rawLine of rawLines) {
    const trimmed = rawLine.trim();
    if (!trimmed) {
      if (tokens.length && tokens[tokens.length - 1].kind !== "blank") {
        tokens.push({ kind: "blank", text: "" });
      }
      continue;
    }
    const expandedLines = trimmed
      .split(SPLIT_MULTI_POS_RE)
      .map((s) => s.trim())
      .filter(Boolean);
    for (const part of expandedLines) {
      tokens.push(classifyLine(part));
    }
  }

  const out = [];
  let prevNonBlankKind = null;
  let pendingBlank = false;

  for (const tok of tokens) {
    if (tok.kind === "blank") {
      if (out.length) pendingBlank = true;
      continue;
    }
    const needsBlank = out.length > 0 && (
      tok.kind === "numbered"
      || tok.kind === "label"
      || (tok.kind === "pos" && (pendingBlank || prevNonBlankKind === "text" || prevNonBlankKind === "label"))
      || (tok.kind === "text" && pendingBlank && prevNonBlankKind !== "numbered" && prevNonBlankKind !== "pos")
    );
    if (needsBlank && out[out.length - 1] !== "") {
      out.push("");
    }
    out.push(tok.text);
    prevNonBlankKind = tok.kind;
    pendingBlank = false;
  }

  while (out.length && out[0] === "") out.shift();
  while (out.length && out[out.length - 1] === "") out.pop();
  return out.join("\n");
}
