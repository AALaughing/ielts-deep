import { esc, mediaUrl } from "./ui.js";

export function indexPaper(paper) {
  const items = new Map();
  const numbers = new Map();
  for (const group of paper.groups || []) {
    for (const item of group.items || []) {
      items.set(item.id, { ...item, group });
      for (const number of item.numbers || []) numbers.set(number, item.id);
    }
  }
  return { items, numbers };
}

export function answerText(answers, itemId) {
  const value = answers?.[itemId];
  return value?.kind === "text" ? value.value || "" : "";
}

export function answerSingle(answers, itemId) {
  const value = answers?.[itemId];
  return value?.kind === "single" ? value.optionId || "" : "";
}

export function answerMulti(answers, itemId) {
  const value = answers?.[itemId];
  return value?.kind === "multi" ? value.optionIds || [] : [];
}

function numberLabel(item) {
  const nums = item.numbers || [];
  if (nums.length <= 1) return String(nums[0] ?? "");
  return `${nums[0]}–${nums[nums.length - 1]}`;
}

function gapIdsInBlocks(blocks) {
  const ids = new Set();
  const visitRuns = (runs) => {
    for (const run of runs || []) if (run.type === "gap" && run.itemId) ids.add(run.itemId);
  };
  const visitBlock = (block) => {
    if (!block) return;
    visitRuns(block.runs);
    for (const row of block.rows || []) {
      for (const cell of row) visitRuns(cell?.runs);
    }
    for (const node of block.nodes || []) visitRuns(node.runs);
  };
  for (const block of blocks || []) visitBlock(block);
  return ids;
}

export function renderRun(run, { answers, items, onChange, disabled = false } = {}) {
  if (run.type === "text") return esc(run.text || "");
  if (run.type === "gap") {
    const item = items?.get(run.itemId);
    const nums = item ? numberLabel(item) : "";
    if (item?.input === "single") {
      const selected = answerSingle(answers, run.itemId);
      const choices = (item.options || []).map((option) =>
        `<option value="${esc(option.id)}" ${selected === option.id ? "selected" : ""}>${esc(option.id)}</option>`
      ).join("");
      return `<span class="gap-wrap" data-num="${esc(nums)}"><select class="gap-input" data-item-id="${esc(run.itemId)}" aria-label="Answer ${esc(nums)}" ${disabled ? "disabled" : ""}><option value="">—</option>${choices}</select></span>`;
    }
    const value = answerText(answers, run.itemId);
    // The number is drawn via CSS (attr(data-num)) so it adds no text nodes and
    // never shifts the character offsets used by saved highlights.
    return `<span class="gap-wrap" data-num="${esc(nums)}"><input class="gap-input" type="text" data-item-id="${esc(run.itemId)}" aria-label="Answer ${esc(nums)}" value="${esc(value)}" ${disabled ? "disabled" : ""} autocomplete="off" spellcheck="false"></span>`;
  }
  return "";
}

export function renderBlock(block, context = {}) {
  const { answers, items, onChange, versionId, disabled = false } = context;
  const blockId = esc(block.id || "");
  if (block.type === "paragraph" || !block.type) {
    const runs = (block.runs || []).map((run) => renderRun(run, context)).join("");
    return `<div class="block" data-block-id="${blockId}"><p>${runs}</p></div>`;
  }
  if (block.type === "table") {
    const rows = (block.rows || [])
      .map((row) => `<tr>${row.map((cell) => `<td>${(cell?.runs || []).map((run) => renderRun(run, context)).join("")}</td>`).join("")}</tr>`)
      .join("");
    return `<div class="block" data-block-id="${blockId}"><table class="completion-table">${rows}</table></div>`;
  }
  if (block.type === "image") {
    const src = mediaUrl(versionId, block.assetId);
    return `<figure class="block" data-block-id="${blockId}"><img src="${src}" alt="${esc(block.alt || "")}" style="max-width:100%"><figcaption class="small muted">${esc(block.alt || "")}</figcaption></figure>`;
  }
  if (block.type === "flow") {
    const nodes = (block.nodes || [])
      .map((node) => `<div class="flow-node"><strong>${esc(node.label || node.id || "")}</strong>${node.runs ? `<div>${node.runs.map((run) => renderRun(run, context)).join("")}</div>` : ""}</div>`)
      .join('<div class="flow-arrow">↓</div>');
    return `<div class="block flow" data-block-id="${blockId}">${nodes}</div>`;
  }
  if (block.type === "diagram") {
    const anchors = (block.anchors || [])
      .map((anchor) => {
        const item = items?.get(anchor.itemId);
        const value = answerText(answers, anchor.itemId);
        const style = `left:${Number(anchor.x) * 100}%;top:${Number(anchor.y) * 100}%`;
        return `<input class="gap-input diagram-input" style="${style}" data-item-id="${esc(anchor.itemId)}" aria-label="Answer ${esc(numberLabel(item || {}))}" value="${esc(value)}" ${disabled ? "disabled" : ""}>`;
      })
      .join("");
    return `<div class="block diagram" data-block-id="${blockId}" style="position:relative"><img src="${mediaUrl(versionId, block.assetId)}" alt="${esc(block.alt || "")}" style="max-width:100%">${anchors}</div>`;
  }
  return "";
}

function renderTextItem(item, context) {
  const value = answerText(context.answers, item.id);
  return `
    <div class="q-item" data-item-id="${esc(item.id)}" data-number="${esc(numberLabel(item))}">
      <div class="q-item-head">
        <span class="q-number">${esc(numberLabel(item))}</span>
        <div class="q-prompt" data-block-id="question:${esc(item.id)}">${esc(item.prompt || "")}</div>
      </div>
      <div style="margin-left:38px">
        <input class="q-input" type="text" data-item-id="${esc(item.id)}" aria-label="Answer ${esc(numberLabel(item))}"
          value="${esc(value)}" ${context.disabled ? "disabled" : ""} autocomplete="off" spellcheck="false">
      </div>
    </div>`;
}

function optionLetter(option, index) {
  return option.id || String.fromCharCode(65 + index);
}

function renderSingleItem(item, context, { matching = false } = {}) {
  const selected = answerSingle(context.answers, item.id);
  const numbers = numberLabel(item);
  if (matching) {
    const options = (item.options || [])
      .map((option) => `<option value="${esc(option.id)}" ${selected === option.id ? "selected" : ""}>${esc(option.id)}. ${esc(option.text)}</option>`)
      .join("");
    return `
      <div class="q-item" data-item-id="${esc(item.id)}" data-number="${esc(numbers)}">
        <div class="matching-row">
          <div><span class="q-number">${esc(numbers)}</span> <span class="q-prompt" data-block-id="question:${esc(item.id)}">${esc(item.prompt || "")}</span></div>
          <select data-item-id="${esc(item.id)}" aria-label="Answer ${esc(numbers)}" ${context.disabled ? "disabled" : ""}>
            <option value="">— 选择 —</option>${options}
          </select>
        </div>
      </div>`;
  }
  const options = (item.options || [])
    .map((option, index) => {
      const checked = selected === option.id;
      const showLetter = option.id !== option.text;
      return `<label class="option ${checked ? "selected" : ""}" data-option="${esc(option.id)}">
        <input type="radio" name="item-${esc(item.id)}" value="${esc(option.id)}" data-item-id="${esc(item.id)}" ${checked ? "checked" : ""} ${context.disabled ? "disabled" : ""}>
        ${showLetter ? `<span class="letter">${esc(optionLetter(option, index))}</span>` : ""}<span class="option-text" data-block-id="question-option:${esc(item.id)}:${esc(option.id)}">${esc(option.text)}</span>
      </label>`;
    })
    .join("");
  return `
    <div class="q-item" data-item-id="${esc(item.id)}" data-number="${esc(numbers)}">
      <div class="q-item-head">
        <span class="q-number">${esc(numbers)}</span>
        <div class="q-prompt" data-block-id="question:${esc(item.id)}">${esc(item.prompt || "")}</div>
      </div>
      <div class="options">${options}</div>
    </div>`;
}

function renderMultiItem(item, context) {
  const selected = new Set(answerMulti(context.answers, item.id));
  const max = Number(item.maxSelections || 0) || 99;
  const options = (item.options || [])
    .map((option, index) => {
      const checked = selected.has(option.id);
      const disabled = context.disabled || (!checked && selected.size >= max);
      return `<label class="option ${checked ? "selected" : ""}" data-option="${esc(option.id)}">
        <input type="checkbox" value="${esc(option.id)}" data-item-id="${esc(item.id)}" ${checked ? "checked" : ""} ${disabled ? "disabled" : ""}>
        <span class="letter">${esc(optionLetter(option, index))}</span><span class="option-text" data-block-id="question-option:${esc(item.id)}:${esc(option.id)}">${esc(option.text)}</span>
      </label>`;
    })
    .join("");
  return `
    <div class="q-item" data-item-id="${esc(item.id)}" data-number="${esc(numberLabel(item))}">
      <div class="q-item-head">
        <span class="q-number">${esc(numberLabel(item))}</span>
        <div class="q-prompt" data-block-id="question:${esc(item.id)}">${esc(item.prompt || "")}</div><div class="tiny muted">最多选择 ${max} 项；达到上限后需先取消一项。</div>
      </div>
      <div class="options">${options}</div>
    </div>`;
}

function renderItem(item, context, { matching = false } = {}) {
  if (item.input === "text") return renderTextItem(item, context);
  if (item.input === "multi") return renderMultiItem(item, context);
  return renderSingleItem(item, context, { matching });
}

export function bindGroupEvents(root, onChange, { disabled = false } = {}) {
  if (disabled) return;
  root.querySelectorAll("input.gap-input, input.q-input").forEach((input) => {
    input.addEventListener("input", () => {
      onChange(input.dataset.itemId, { kind: "text", value: input.value });
    });
  });
  root.querySelectorAll('input[type="radio"][data-item-id]').forEach((input) => {
    input.addEventListener("change", () => {
      const itemId = input.dataset.itemId;
      root.querySelectorAll(`input[type="radio"][data-item-id="${CSS.escape(itemId)}"]`).forEach((other) => {
        other.closest(".option")?.classList.toggle("selected", other.checked);
      });
      onChange(itemId, { kind: "single", optionId: input.value });
    });
  });
  root.querySelectorAll("select[data-item-id]").forEach((select) => {
    select.addEventListener("change", () => {
      onChange(select.dataset.itemId, { kind: "single", optionId: select.value || null });
    });
  });
  root.querySelectorAll('input[type="checkbox"][data-item-id]').forEach((input) => {
    input.addEventListener("change", () => {
      const itemId = input.dataset.itemId;
      const boxes = Array.from(root.querySelectorAll(`input[type="checkbox"][data-item-id="${CSS.escape(itemId)}"]`));
      const checked = boxes.filter((box) => box.checked);
      const item = boxes[0]?.closest(".q-item");
      const max = Number(item?.dataset.maxSelections || 0) || Number.MAX_SAFE_INTEGER;
      boxes.forEach((box) => {
        box.closest(".option")?.classList.toggle("selected", box.checked);
        if (!box.checked) box.disabled = checked.length >= max;
      });
      onChange(itemId, { kind: "multi", optionIds: checked.map((box) => box.value) });
    });
  });
}

function buildReviewBar(item, result, options) {
  const reasonLabel = {
    correct: "正确",
    wrong: "错误",
    blank: "未作答",
    word_limit: "超字数",
    invalid: "无效",
  }[result.reason] || result.reason;
  const reasonCls = result.reason === "correct" ? "ok" : result.reason === "blank" ? "warn" : "danger";
  const answer = formatCorrectAnswer(result.correctAnswer);
  const wrap = document.createElement("div");

  const bar = document.createElement("div");
  bar.className = "question-review-bar";
  bar.innerHTML = `<span class="badge ${reasonCls}">${esc(reasonLabel)}</span>`
    + (result.reason !== "correct" && answer ? `<span class="question-review-correct-inline">正确答案：${esc(answer)}</span>` : "");

  let explainBox = null;
  if (result.explanation) {
    const expBtn = document.createElement("button");
    expBtn.type = "button";
    expBtn.className = "btn small";
    expBtn.textContent = "查看解析";
    explainBox = document.createElement("div");
    explainBox.className = "question-review-explain";
    explainBox.hidden = true;
    explainBox.textContent = result.explanation;
    expBtn.addEventListener("click", () => {
      explainBox.hidden = !explainBox.hidden;
      expBtn.textContent = explainBox.hidden ? "查看解析" : "收起解析";
    });
    bar.append(expBtn);
  }

  if (result.evidence?.length && options.onLocateEvidence) {
    const locBtn = document.createElement("button");
    locBtn.type = "button";
    locBtn.className = "btn small";
    locBtn.textContent = "定位原文";
    locBtn.addEventListener("click", () => options.onLocateEvidence(item, result.evidence[0]));
    bar.append(locBtn);
  }

  if (result.audioEvidence?.length && options.onLocateAudioEvidence) {
    const locBtn = document.createElement("button");
    locBtn.type = "button";
    locBtn.className = "btn small";
    locBtn.textContent = "定位原文";
    locBtn.addEventListener("click", () => options.onLocateAudioEvidence(item, result.audioEvidence[0]));
    bar.append(locBtn);
  }

  if (result.audioEvidence?.length && options.onPlayAudioEvidence) {
    const audBtn = document.createElement("button");
    audBtn.type = "button";
    audBtn.className = "btn small";
    audBtn.textContent = "▶ 听原句";
    audBtn.addEventListener("click", () => options.onPlayAudioEvidence(item, result.audioEvidence[0]));
    bar.append(audBtn);
  }

  wrap.append(bar);
  if (explainBox) wrap.append(explainBox);
  return wrap;
}

export function renderGroup(group, answers, onChange, options = {}) {
  const context = {
    answers,
    items: options.items,
    onChange,
    versionId: options.versionId,
    disabled: options.disabled,
  };
  const wrap = document.createElement("section");
  wrap.className = "question-group";
  wrap.dataset.groupId = group.id;
  const matching = group.presentation === "matching";
  const gapIds = gapIdsInBlocks(group.blocks || []);
  const selectedIds = new Set(options.selectedItemIds || []);
  const isSubset = selectedIds.size > 0 && (group.items || []).some((item) => !selectedIds.has(item.id));
  let body = "";
  if (group.blocks?.length && !isSubset) {
    body += `<div class="${group.presentation === "completion" ? "listen-notes" : ""}">${group.blocks.map((block) => renderBlock(block, context)).join("")}</div>`;
  }
  if (matching && group.items?.[0]?.options?.length) {
    const bank = group.items[0].options
      .map((option) => `<div><strong>${esc(option.id)}</strong> <span class="option-text" data-block-id="question-bank:${esc(group.id)}:${esc(option.id)}">${esc(option.text)}</span></div>`)
      .join("");
    body += `<div class="matching-bank">${bank}</div>`;
  }
  const remaining = (group.items || []).filter((item) => (isSubset ? selectedIds.has(item.id) : !gapIds.has(item.id)));
  if (remaining.length) {
    body += `<div class="q-list">${remaining.map((item) => renderItem(item, context, { matching })).join("")}</div>`;
  }
  wrap.innerHTML = `<div class="q-instruction" data-block-id="group:${esc(group.id)}">${esc(group.instruction || "")}</div>${body}`;
  for (const item of group.items || []) {
    const node = wrap.querySelector(`.q-item[data-item-id="${CSS.escape(item.id)}"]`);
    if (node) node.dataset.maxSelections = String(item.maxSelections || "");
  }
  if (options.showCorrectAnswers) {
    const gapReviewRows = [];
    for (const item of group.items || []) {
      const result = options.reviewItems?.[item.id];
      if (!result) continue;
      const answer = formatCorrectAnswer(result.correctAnswer);
      const node = wrap.querySelector(`.q-item[data-item-id="${CSS.escape(item.id)}"]`);
      if (node) {
        if (result.reason !== "correct") node.classList.add("review-incorrect");
        const reviewBlock = buildReviewBar(item, result, options);
        node.append(reviewBlock);
        continue;
      }
      const input = wrap.querySelector(`[data-item-id="${CSS.escape(item.id)}"]`);
      if (input) {
        if (result.reason !== "correct") {
          input.classList.add("review-incorrect-input");
          if (answer && !input.classList.contains("diagram-input")) {
            const inline = document.createElement("span");
            inline.className = "question-review-correct-inline";
            inline.textContent = `(${answer})`;
            input.insertAdjacentElement("afterend", inline);
          }
        }
        const row = document.createElement("div");
        row.className = "gap-review-row";
        row.dataset.itemId = item.id;
        row.innerHTML = `<div class="small"><strong>Q${esc(numberLabel(item))}</strong> · 你的回答：<span class="mono">${esc(result.userDisplay || "未作答")}</span></div>`;
        row.append(buildReviewBar(item, result, options));
        gapReviewRows.push(row);
      }
    }
    if (gapReviewRows.length) {
      const list = document.createElement("div");
      list.className = "gap-review-list";
      gapReviewRows.forEach((r) => list.append(r));
      wrap.append(list);
    }
  }
  bindGroupEvents(wrap, onChange, { disabled: options.disabled });
  return wrap;
}

function formatCorrectAnswer(answer) {
  if (!answer) return "";
  if (answer.kind === "text") return (answer.accepted || []).filter(Boolean).join(" / ");
  if (answer.kind === "single") {
    if (answer.paired) return String(answer.text || answer.optionId || "");
    return answer.text && answer.optionId !== answer.text
      ? `${answer.optionId}. ${answer.text}`
      : String(answer.text || answer.optionId || "");
  }
  if (answer.kind === "multi") {
    return (answer.optionIds || []).map((id, index) => `${id}. ${answer.texts?.[index] || ""}`).join("；");
  }
  return "";
}
