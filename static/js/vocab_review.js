import { api } from "./api.js";
import { esc, toast } from "./ui.js";

const CARD_CACHE = new Map();
let activePopover = null;
let activeAnchor = null;
let activeAudio = null;
let globalDismissBound = false;

function sanitizeRichInline(html) {
  // Allow only safe inline tags (<span class="highlight-important">, <b>, <strong>, <em>, <i>, <br>)
  const raw = String(html || "");
  const tokens = [];
  const safe = raw.replace(/<\/?(span(?:\s+class="highlight-important")?|b|strong|em|i|br)\s*\/?>/gi, (match) => {
    const idx = tokens.length;
    tokens.push(match);
    return `\u0000TAG${idx}\u0000`;
  });
  let escaped = esc(safe);
  escaped = escaped.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  escaped = escaped.replace(/\u0000TAG(\d+)\u0000/g, (_m, i) => tokens[Number(i)] || "");
  return escaped;
}

export function playWordAudio(word, accent = "uk") {
  const clean = String(word || "").trim();
  if (!clean) return;
  try {
    activeAudio?.pause();
  } catch { /* ignore */ }
  const type = accent === "us" ? 2 : 1;
  const audio = new Audio(`https://dict.youdao.com/dictvoice?audio=${encodeURIComponent(clean)}&type=${type}`);
  activeAudio = audio;
  audio.play().catch(() => {
    // Fallback to browser SpeechSynthesis if offline
    if ("speechSynthesis" in window) {
      try {
        window.speechSynthesis.cancel();
        const u = new SpeechSynthesisUtterance(clean);
        u.lang = accent === "us" ? "en-US" : "en-GB";
        window.speechSynthesis.speak(u);
      } catch { /* ignore */ }
    }
  });
}

export function closeVocabCard() {
  if (activePopover) {
    activePopover.remove();
    activePopover = null;
  }
  if (activeAnchor) {
    activeAnchor.classList.remove("vocab-active");
    activeAnchor = null;
  }
}

function bindGlobalDismiss() {
  if (globalDismissBound) return;
  globalDismissBound = true;
  document.addEventListener("pointerdown", (event) => {
    if (!activePopover) return;
    if (activePopover.contains(event.target)) return;
    if (event.target.closest?.(".hl-vocab")) return;
    closeVocabCard();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && activePopover) {
      closeVocabCard();
    }
  });
}

function positionPopover(pop, anchor) {
  if (!pop || !anchor?.isConnected) return;
  const rect = anchor.getBoundingClientRect();
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const width = Math.min(520, vw - 24);
  pop.style.width = `${width}px`;
  const popRect = pop.getBoundingClientRect();
  let left = rect.left;
  if (left + popRect.width > vw - 12) left = vw - popRect.width - 12;
  if (left < 12) left = 12;

  let top = rect.bottom + 8;
  if (top + popRect.height > vh - 12) {
    const above = rect.top - popRect.height - 8;
    if (above >= 12) {
      top = above;
    } else {
      top = Math.max(12, vh - popRect.height - 12);
    }
  }
  pop.style.left = `${Math.round(left)}px`;
  pop.style.top = `${Math.round(top)}px`;
}

function renderAiDefinition(aiDef, { labelPrefix = "" } = {}) {
  if (!aiDef) return "";
  const overview = aiDef.overview
    ? `<p class="vc-overview">${labelPrefix ? `<span class="vc-sub-tag">${esc(labelPrefix)}</span>` : ""}${sanitizeRichInline(aiDef.overview)}</p>`
    : "";
  const sections = (aiDef.sections || []).map((sec) => {
    const blocks = (sec.blocks || []).map((blk) => {
      if (blk.type === "ul") {
        return `<ul class="vc-list">${(blk.items || []).map((it) => `<li>${sanitizeRichInline(it)}</li>`).join("")}</ul>`;
      }
      return `<p class="vc-para">${sanitizeRichInline(blk.html || "")}</p>`;
    }).join("");
    return `<div class="vc-section"><div class="vc-sec-title">${esc(sec.title)}</div>${blocks}</div>`;
  }).join("");
  return `${overview}${sections}`;
}

function renderConciseTab(card, detail) {
  const trs = card?.concise || [];
  if (!trs.length) {
    if (detail.zhenjingMeaning) {
      return `<div class="vc-dict-lines">${detail.zhenjingMeaning.split("\n").map((ln) => `<div class="vc-dict-line">${esc(ln)}</div>`).join("")}</div>`;
    }
    return `<div class="small muted">暂无简明释义，可点击右上角“联网刷新”重试。</div>`;
  }
  return `<div class="vc-dict-lines">${trs.map((t) => `<div class="vc-dict-line">${t.pos ? `<span class="vc-pos">${esc(t.pos)}</span>` : ""}<span>${esc(t.tran)}</span></div>`).join("")}</div>`;
}

function renderZhenjingTab(detail) {
  const ids = (detail.zhenjingIds || []).map((id) => `#${id}`).join(" / ");
  const lines = String(detail.zhenjingMeaning || "").split("\n").filter(Boolean);
  return `
    <div class="vc-zj-head">
      <strong>${esc(detail.lemma)}</strong>
      ${ids ? `<span class="vc-id-badge">真经 ${esc(ids)}</span>` : ""}
    </div>
    <div class="vc-dict-lines">
      ${lines.length ? lines.map((ln) => `<div class="vc-dict-line">${esc(ln)}</div>`).join("") : `<div class="small muted">暂无真经原义记录</div>`}
    </div>`;
}

function renderCollinsTab(card, fallbackCard) {
  const list = (card?.collins?.length ? card.collins : fallbackCard?.collins) || [];
  if (!list.length) return `<div class="small muted">暂无柯林斯双解词条。</div>`;
  const usedFallback = !(card?.collins?.length) && Boolean(fallbackCard?.collins?.length);
  return `${usedFallback ? `<div class="tiny muted mb-1">（以下为原型词的柯林斯释义）</div>` : ""}
    <div class="vc-collins-list">${list.map((item, idx) => `
      <div class="vc-collins-item">
        <div class="vc-collins-def">
          <span class="vc-num">${idx + 1}.</span>
          ${item.pos ? `<span class="vc-pos">${esc(item.pos)}</span>` : ""}
          <span>${sanitizeRichInline(item.tran)}</span>
        </div>
        ${(item.examples || []).map((ex) => `<div class="vc-ex"><div class="vc-ex-en">${sanitizeRichInline(ex.en)}</div>${ex.zh ? `<div class="vc-ex-zh">${esc(ex.zh)}</div>` : ""}</div>`).join("")}
      </div>`).join("")}
    </div>`;
}

function renderWordnetTab(card, fallbackCard) {
  const list = (card?.wordnet?.length ? card.wordnet : fallbackCard?.wordnet) || [];
  if (!list.length) return `<div class="small muted">暂无英英释义。</div>`;
  return `<div class="vc-dict-lines">${list.map((grp) => `
    <div class="vc-ee-group">
      ${grp.pos ? `<span class="vc-pos">${esc(grp.pos)}</span>` : ""}
      <ol class="vc-ee-list">${(grp.defs || []).map((d) => `<li>${esc(d)}</li>`).join("")}</ol>
    </div>`).join("")}</div>`;
}

function renderExamplesTab(card, fallbackCard, contextSentence) {
  const examples = (card?.examples?.length ? card.examples : fallbackCard?.examples) || [];
  const phrases = (card?.phrases?.length ? card.phrases : fallbackCard?.phrases) || [];
  const parts = [];
  if (contextSentence) {
    parts.push(`<div class="vc-ctx-sent"><div class="tiny muted">本篇阅读原句</div><div class="vc-ex-en">${esc(contextSentence)}</div></div>`);
  }
  if (phrases.length) {
    parts.push(`<div class="vc-phrases"><div class="tiny muted mb-1">常见搭配</div><div class="vc-phrase-grid">${phrases.slice(0, 6).map((p) => `<div class="vc-phrase-row"><strong>${esc(p.phrase)}</strong><span>${esc(p.tran)}</span></div>`).join("")}</div></div>`);
  }
  if (examples.length) {
    parts.push(`<div class="vc-examples"><div class="tiny muted mb-1">双语例句</div>${examples.map((ex) => `
      <div class="vc-ex">
        <div class="vc-ex-en">${sanitizeRichInline(ex.enHtml || ex.en || "")}</div>
        ${ex.zh ? `<div class="vc-ex-zh">${esc(ex.zh)}</div>` : ""}
        ${ex.source ? `<div class="tiny muted">${esc(ex.source)}</div>` : ""}
      </div>`).join("")}</div>`);
  }
  return parts.length ? parts.join("") : `<div class="small muted">暂无例句。</div>`;
}

function buildNoteTextFromDetail(detail) {
  const card = detail.card || {};
  const parts = [];
  const ids = (detail.zhenjingIds || []).map((id) => `#${id}`).join("/");
  if (detail.isVariant) {
    parts.push(`**${detail.surface}**（${detail.changeLabel} · 真经原型：**${detail.lemma}** ${ids}）`);
  } else {
    parts.push(`**${detail.surface}**（雅思词汇真经 ${ids}）`);
  }
  if (card.concise?.length) {
    parts.push("变形/词典释义：" + card.concise.slice(0, 3).map((t) => `${t.pos ? `${t.pos} ` : ""}${t.tran}`).join("；"));
  }
  if (detail.zhenjingMeaning) {
    parts.push("真经原义：" + detail.zhenjingMeaning.replace(/\n+/g, "；"));
  }
  return parts.join("\n");
}

function renderCardContent(pop, detail, { onToggleMastered, onSaveAsNote, onRefresh, contextSentence }) {
  const card = detail.card || null;
  const lemmaCard = detail.lemmaCard || null;
  const idsText = (detail.zhenjingIds || []).map((id) => `#${id}`).join(" / ");
  const ukPhone = card?.ukphone || lemmaCard?.ukphone || "";
  const usPhone = card?.usphone || lemmaCard?.usphone || "";
  const examTags = (card?.examTypes?.length ? card.examTypes : lemmaCard?.examTypes) || [];

  // Decide AI deep explanation content (prefer surface's own aiDefinition, else show surface concise + lemma's aiDefinition)
  const hasSurfaceAi = Boolean(card?.aiDefinition);
  const hasLemmaAi = Boolean(detail.isVariant && lemmaCard?.aiDefinition);
  const aiHtml = hasSurfaceAi
    ? renderAiDefinition(card.aiDefinition)
    : (hasLemmaAi ? renderAiDefinition(lemmaCard.aiDefinition, { labelPrefix: `原型 ${detail.lemma} 精讲` }) : "");

  // Prototype contrast banner for inflected/derived forms
  const zjBrief = String(detail.zhenjingMeaning || "").replace(/\n+/g, " ； ");
  const variantBanner = detail.isVariant
    ? `<div class="vc-variant-box">
        <div class="vc-variant-row">
          <span class="vc-badge variant">${esc(detail.changeLabel || "形式变化")}</span>
          <span class="vc-proto-text">真经原型：<strong>${esc(detail.lemma)}</strong>${idsText ? ` <span class="vc-id-badge">${esc(idsText)}</span>` : ""}</span>
        </div>
        ${zjBrief ? `<div class="vc-proto-meaning">原型释义：${esc(zjBrief)}</div>` : ""}
      </div>`
    : `<div class="vc-variant-row exact-row">
        <span class="vc-badge exact">真经原型</span>
        ${idsText ? `<span class="vc-id-badge">真经 ${esc(idsText)}</span>` : ""}
        ${examTags.slice(0, 4).map((t) => `<span class="vc-exam-tag">${esc(t)}</span>`).join("")}
      </div>`;

  // Tabs (like Fig-2 bottom bar)
  const tabs = [
    { id: "concise", label: "简明" },
    { id: "zhenjing", label: "真经原义" },
  ];
  if (card?.collins?.length || lemmaCard?.collins?.length) {
    tabs.push({ id: "collins", label: "柯林斯" });
  }
  if (card?.wordnet?.length || lemmaCard?.wordnet?.length) {
    tabs.push({ id: "wordnet", label: "英英" });
  }
  if (card?.examples?.length || lemmaCard?.examples?.length || card?.phrases?.length || contextSentence) {
    tabs.push({ id: "examples", label: "例句" });
  }

  pop.innerHTML = `
    <div class="vc-head">
      <div class="vc-head-main">
        <div class="vc-word-line">
          <span class="vc-word">${esc(detail.surface)}</span>
          ${ukPhone ? `<button type="button" class="vc-phone-btn" data-vc-audio="uk" title="播放英式发音">英 /${esc(ukPhone)}/ 🔊</button>` : `<button type="button" class="vc-phone-btn" data-vc-audio="uk" title="播放发音">🔊</button>`}
          ${usPhone && usPhone !== ukPhone ? `<button type="button" class="vc-phone-btn" data-vc-audio="us" title="播放美式发音">美 /${esc(usPhone)}/ 🔊</button>` : ""}
        </div>
        ${variantBanner}
      </div>
      <div class="vc-head-actions">
        <button type="button" class="btn small ${detail.mastered ? "primary" : ""}" data-vc-mastered title="标记为已掌握后，在“隐藏已掌握”模式下将不再标下划线">
          ${detail.mastered ? "✓ 已掌握" : "标为掌握"}
        </button>
        ${onSaveAsNote ? `<button type="button" class="btn small" data-vc-note title="一键存入本篇个人笔记">+ 记笔记</button>` : ""}
        <button type="button" class="btn small" data-vc-refresh title="联网重新查词">↻</button>
        <button type="button" class="btn small" data-vc-close aria-label="关闭">✕</button>
      </div>
    </div>
    <div class="vc-scroll">
      ${aiHtml ? `
        <div class="vc-ai-wrap" data-vc-ai-wrap>
          <div class="vc-ai-body" data-vc-ai-body>${aiHtml}</div>
          <button type="button" class="vc-collapse-btn" data-vc-toggle-ai>收起释义 ⌃</button>
        </div>` : ""}
      <div class="vc-dict-wrap">
        <div class="vc-tabs" role="tablist">
          ${tabs.map((t, idx) => `<button type="button" class="vc-tab ${idx === 0 ? "active" : ""}" data-vc-tab="${t.id}" role="tab">${esc(t.label)}</button>`).join("")}
        </div>
        <div class="vc-tab-panel" data-vc-panel>${renderConciseTab(card, detail)}</div>
      </div>
    </div>`;

  pop.querySelector("[data-vc-close]")?.addEventListener("click", closeVocabCard);
  pop.querySelectorAll("[data-vc-audio]").forEach((btn) => {
    btn.addEventListener("click", () => playWordAudio(detail.surface, btn.dataset.vcAudio));
  });
  pop.querySelector("[data-vc-mastered]")?.addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    const next = !detail.mastered;
    try {
      await onToggleMastered?.(detail.lemmaKey, next);
      detail.mastered = next;
      // Update cached detail too
      CARD_CACHE.forEach((cached) => {
        if (cached.lemmaKey === detail.lemmaKey) cached.mastered = next;
      });
      btn.classList.toggle("primary", next);
      btn.textContent = next ? "✓ 已掌握" : "标为掌握";
    } catch (err) {
      toast(err.message || "更新掌握状态失败", "error");
    } finally {
      btn.disabled = false;
    }
  });
  pop.querySelector("[data-vc-note]")?.addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      await onSaveAsNote?.(buildNoteTextFromDetail(detail));
    } finally {
      btn.disabled = false;
    }
  });
  pop.querySelector("[data-vc-refresh]")?.addEventListener("click", async () => {
    await onRefresh?.();
  });

  const aiBody = pop.querySelector("[data-vc-ai-body]");
  const toggleAiBtn = pop.querySelector("[data-vc-toggle-ai]");
  toggleAiBtn?.addEventListener("click", () => {
    if (!aiBody) return;
    const collapsed = aiBody.classList.toggle("collapsed");
    toggleAiBtn.textContent = collapsed ? "展开精讲 ⌄" : "收起释义 ⌃";
    positionPopover(pop, activeAnchor);
  });

  const panel = pop.querySelector("[data-vc-panel]");
  pop.querySelectorAll("[data-vc-tab]").forEach((tabBtn) => {
    tabBtn.addEventListener("click", () => {
      const id = tabBtn.dataset.vcTab;
      pop.querySelectorAll("[data-vc-tab]").forEach((b) => b.classList.toggle("active", b === tabBtn));
      if (!panel) return;
      if (id === "concise") panel.innerHTML = renderConciseTab(card, detail);
      else if (id === "zhenjing") panel.innerHTML = renderZhenjingTab(detail);
      else if (id === "collins") panel.innerHTML = renderCollinsTab(card, lemmaCard);
      else if (id === "wordnet") panel.innerHTML = renderWordnetTab(card, lemmaCard);
      else if (id === "examples") panel.innerHTML = renderExamplesTab(card, lemmaCard, contextSentence);
    });
  });
}

export async function openVocabCard(anchorEl, hit, {
  contextSentence = "",
  onToggleMastered = null,
  onSaveAsNote = null,
} = {}) {
  bindGlobalDismiss();
  if (activeAnchor === anchorEl && activePopover?.isConnected) {
    closeVocabCard();
    return;
  }
  closeVocabCard();
  activeAnchor = anchorEl;
  anchorEl.classList.add("vocab-active");

  const pop = document.createElement("div");
  pop.className = "vocab-card-popover";
  pop.setAttribute("role", "dialog");
  pop.setAttribute("aria-label", `词汇精讲：${hit.w || ""}`);
  pop.innerHTML = `
    <div class="vc-head">
      <div class="vc-word-line">
        <span class="vc-word">${esc(hit.w || "")}</span>
        ${hit.t !== "exact" ? `<span class="vc-badge variant">${esc(hit.c || "变形")} · 原型 ${esc(hit.l || "")}</span>` : `<span class="vc-badge exact">真经原型</span>`}
      </div>
      <button type="button" class="btn small" data-vc-close>✕</button>
    </div>
    <div class="vc-loading">正在加载词典精讲…</div>`;
  pop.querySelector("[data-vc-close]")?.addEventListener("click", closeVocabCard);
  document.body.append(pop);
  activePopover = pop;
  positionPopover(pop, anchorEl);

  const cacheKey = `${(hit.k || hit.w || "").toLowerCase()}|${hit.lk || ""}|${hit.t || ""}`;

  const loadDetail = async (refresh = false) => {
    if (!refresh && CARD_CACHE.has(cacheKey)) {
      return CARD_CACHE.get(cacheKey);
    }
    const qs = new URLSearchParams({
      surface: hit.w || hit.k || "",
      lemma: hit.l || "",
      formType: hit.t || "",
      changeLabel: hit.c || "",
    });
    if (refresh) qs.set("refresh", "1");
    const detail = await api.get(`/api/vocab/card?${qs.toString()}`);
    CARD_CACHE.set(cacheKey, detail);
    return detail;
  };

  try {
    const detail = await loadDetail(false);
    if (activePopover !== pop || !pop.isConnected) return;
    renderCardContent(pop, detail, {
      contextSentence,
      onToggleMastered,
      onSaveAsNote,
      onRefresh: async () => {
        pop.querySelector(".vc-scroll")?.insertAdjacentHTML("afterbegin", `<div class="tiny muted mb-1">正在联网更新词典…</div>`);
        try {
          const fresh = await loadDetail(true);
          if (activePopover !== pop || !pop.isConnected) return;
          renderCardContent(pop, fresh, { contextSentence, onToggleMastered, onSaveAsNote, onRefresh: null });
          positionPopover(pop, anchorEl);
          toast("已联网更新词典释义", "ok");
        } catch (err) {
          toast(err.message || "联网查词失败", "error");
        }
      },
    });
    positionPopover(pop, anchorEl);
  } catch (err) {
    if (activePopover !== pop || !pop.isConnected) return;
    pop.innerHTML = `<div class="vc-head"><span class="vc-word">${esc(hit.w || "")}</span><button type="button" class="btn small" data-vc-close>✕</button></div><div class="vc-loading" style="color:var(--danger)">加载失败：${esc(err.message || "未知错误")}</div>`;
    pop.querySelector("[data-vc-close]")?.addEventListener("click", closeVocabCard);
  }
}

export function extractSentenceAround(text, startOffset, endOffset) {
  const s = String(text || "");
  if (!s) return "";
  let left = Math.max(0, startOffset);
  while (left > 0 && !/[.!?。！？\n]/.test(s[left - 1])) left -= 1;
  let right = Math.min(s.length, endOffset);
  while (right < s.length && !/[.!?。！？\n]/.test(s[right])) right += 1;
  if (right < s.length && /[.!?。！？]/.test(s[right])) right += 1;
  return s.slice(left, right).trim();
}
