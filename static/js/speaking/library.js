import { api } from "../api.js";
import { confirmDialog, esc, isRouteCurrent, mount, navigate, setDocumentTitle, shell, showModal, state, toast } from "../ui.js";
import { attachSpeedControls } from "./audio_tools.js";
import { loadSpeakingSettings } from "./settings.js";

const PAGE_SIZE = 24;

function mediaPlayer(url, label) {
  return url
    ? `<div class="sp-reference-audio"><span>${esc(label)}</span><audio controls preload="none" data-speed-control src="${esc(url)}" aria-label="${esc(label)}"></audio></div>`
    : "";
}

function referenceMarkup(question, language) {
  const reference = question.reference || {};
  const ideas = Array.isArray(reference.ideas) ? reference.ideas : [];
  if (!reference.available || !ideas.length) {
    return '<div class="sp-reference-empty">暂无来源参考，仍可直接练习。</div>';
  }
  const zh = language === "zh";
  const example = (band, label) => {
    if (!band || !(band.zh || band.en)) return "";
    const text = zh ? (band.zh || band.en) : (band.en || band.zh);
    const sourceLabel = zh
      ? `来源范文 · Band ${label}（资料标签，不是你的成绩）`
      : `Source sample · Band ${label} (source label, not your score)`;
    return `<section class="sp-reference-example">
      <div class="sp-reference-example-title">${sourceLabel}</div>
      <p>${esc(text).replaceAll("\n", "<br>")}</p>
      ${mediaPlayer(band.audioUrl, zh ? `播放 Band ${label} 来源音频` : `Play Band ${label} source audio`)}
    </section>`;
  };
  const ideaCards = ideas.map((idea) => {
    const title = zh ? (idea.titleZh || idea.titleEn) : (idea.titleEn || idea.titleZh);
    const points = Array.isArray(idea.points) ? idea.points : [];
    const pointItems = points.map((point) => {
      const text = zh ? (point.zh || point.en) : (point.en || point.zh);
      return text ? `<li>${esc(text)}</li>` : "";
    }).filter(Boolean).join("");
    return `<article class="sp-reference-idea">
      ${title ? `<h4>${esc(title)}</h4>` : ""}
      ${pointItems ? `<ul>${pointItems}</ul>` : ""}
      ${example(idea.band6, "6.0")}
      ${example(idea.band7, "7.0")}
    </article>`;
  }).join("");
  const languageLabel = zh ? "Show English" : "显示中文";
  const questionAudio = mediaPlayer(reference.questionAudioUrl, zh ? "播放题目来源音频" : "Play source question audio");
  return `<div class="sp-reference-toolbar">
      <span>${zh ? "以下为题库来源材料，不是你的个人评分。" : "Source material only; it is not your personal score."}</span>
      <button class="btn small" type="button" data-sp-action="reference-language" data-question-id="${esc(question.id)}" aria-pressed="${!zh}">${languageLabel}</button>
    </div>
    ${questionAudio}
    <div class="sp-reference-ideas">${ideaCards}</div>`;
}

function makeHash(values, offset = 0) {
  const next = new URLSearchParams();
  if (values.search) next.set("search", values.search);
  if (values.part) next.set("part", values.part);
  if (values.topic) next.set("topic", values.topic);
  if (values.starred) next.set("starred", "1");
  if (values.review) next.set("review", "1");
  if (offset > 0) next.set("offset", String(offset));
  return `#/speaking${next.toString() ? `?${next.toString()}` : ""}`;
}

function openQuestionEditor(question, topics, onSaved) {
  const topicOptions = topics.map((topic) =>
    `<option value="${esc(topic.id)}" ${question?.topicId === topic.id ? "selected" : ""}>${esc(topic.title)}</option>`
  ).join("");
  const cue = Array.isArray(question?.cue) ? question.cue.join("\n") : "";
  return showModal({
    title: question ? "编辑自建题" : "添加自建题",
    wide: true,
    body: `<form id="sp-custom-question-form" class="sp-custom-question-form">
      <label class="field"><span>考试部分</span>
        <select name="part" required>
          <option value="1" ${question?.part === 1 ? "selected" : ""}>Part 1</option>
          <option value="2" ${question?.part === 2 ? "selected" : ""}>Part 2</option>
          <option value="3" ${question?.part === 3 ? "selected" : ""}>Part 3</option>
        </select>
      </label>
      <label class="field"><span>话题</span>
        <select name="topicId" required><option value="">选择一个话题</option>${topicOptions}</select>
      </label>
      <label class="field"><span>英文题目</span>
        <textarea name="prompt" rows="5" maxlength="5000" required placeholder="例如：Describe a skill you would like to learn.">${esc(question?.prompt || "")}</textarea>
      </label>
      <label class="field sp-custom-cue-field" ${question?.part === 2 ? "" : "hidden"}>
        <span>Part 2 提示点（每行一项）</span>
        <textarea name="cue" rows="4" maxlength="1800" placeholder="What the skill is\nWhy you want to learn it\nHow you would learn it">${esc(cue)}</textarea>
        <span class="small muted">最多 8 项，每项不超过 200 个字符。</span>
      </label>
      <div class="notice danger sp-custom-question-error" role="alert" hidden></div>
      <div class="sp-custom-question-submit"><button class="btn primary" type="submit">保存到本机</button></div>
    </form>`,
    actions: [{ label: "取消", value: null }],
    onMount(modal) {
      const form = modal.querySelector("#sp-custom-question-form");
      const partSelect = form.querySelector('[name="part"]');
      const cueField = form.querySelector(".sp-custom-cue-field");
      const error = form.querySelector(".sp-custom-question-error");
      const saveButton = form.querySelector('button[type="submit"]');
      partSelect.addEventListener("change", () => {
        cueField.hidden = partSelect.value !== "2";
      });
      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        if (!form.reportValidity()) return;
        const fields = new FormData(form);
        const part = Number(fields.get("part"));
        const cueText = part === 2 ? String(fields.get("cue") || "") : "";
        const payload = {
          part,
          topicId: String(fields.get("topicId") || ""),
          prompt: String(fields.get("prompt") || "").trim(),
          cue: cueText.split(/\r?\n/).map((item) => item.trim()).filter(Boolean),
        };
        error.hidden = true;
        saveButton.disabled = true;
        try {
          if (question) {
            await api.put(`/api/speaking/questions/${encodeURIComponent(question.id)}`, payload);
          } else {
            await api.post("/api/speaking/questions", payload);
          }
          toast(question ? "自建题已更新并保存在本机" : "自建题已添加并保存在本机");
          modal.querySelector(".modal-actions button")?.click();
          await onSaved();
        } catch (saveError) {
          error.textContent = saveError.message || "保存失败，请检查填写内容后重试。";
          error.hidden = false;
          saveButton.disabled = false;
        }
      });
    },
  });
}

function openQuestionPackImporter(onImported) {
  return showModal({
    title: "导入 JSON 题包",
    wide: true,
    body: `<form id="sp-question-pack-form" class="sp-question-pack-form">
      <p class="small muted">把题包 JSON 粘贴到下方，或先选择本地 .json 文件。题目将保存在本机；重复导入同一 packId 会更新原题并保留个人标记。</p>
      <label class="field"><span>题包 JSON</span>
        <textarea name="json" rows="14" spellcheck="false" required placeholder="粘贴题包 JSON 内容"></textarea>
      </label>
      <div class="row sp-question-pack-file-row">
        <button class="btn" type="button" data-sp-select-pack>选择本地 JSON 文件</button>
        <span class="small muted" data-sp-file-name>尚未选择文件</span>
        <input type="file" accept=".json,application/json" hidden aria-label="选择本地 JSON 题包">
      </div>
      <div class="notice danger sp-custom-question-error" role="alert" hidden></div>
      <div class="sp-custom-question-submit"><button class="btn primary" type="submit">导入到本机题库</button></div>
    </form>`,
    actions: [{ label: "取消", value: null }],
    onMount(modal) {
      const form = modal.querySelector("#sp-question-pack-form");
      const textarea = form.querySelector('[name="json"]');
      const file = form.querySelector('input[type="file"]');
      const fileName = form.querySelector("[data-sp-file-name]");
      const error = form.querySelector(".sp-custom-question-error");
      const saveButton = form.querySelector('button[type="submit"]');
      form.querySelector("[data-sp-select-pack]").addEventListener("click", () => file.click());
      file.addEventListener("change", async () => {
        const selected = file.files?.[0];
        if (!selected) return;
        fileName.textContent = selected.name;
        if (selected.size > 2 * 1024 * 1024) {
          error.textContent = "题包不能超过 2 MiB。";
          error.hidden = false;
          return;
        }
        try {
          textarea.value = await selected.text();
          error.hidden = true;
        } catch {
          error.textContent = "无法读取该文件，请选择 UTF-8 编码的 JSON 题包。";
          error.hidden = false;
        }
      });
      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        if (!form.reportValidity()) return;
        let pack;
        try {
          pack = JSON.parse(textarea.value);
        } catch {
          error.textContent = "JSON 格式无法解析。请检查括号、逗号和双引号。";
          error.hidden = false;
          return;
        }
        error.hidden = true;
        saveButton.disabled = true;
        saveButton.textContent = "正在导入…";
        try {
          const result = await api.post("/api/speaking/import", pack);
          toast(`导入完成：新增 ${result.questionsCreated} 题，更新 ${result.questionsUpdated} 题`);
          modal.querySelector(".modal-actions button")?.click();
          await onImported();
        } catch (importError) {
          error.textContent = importError.message || "题包导入失败，请检查题包格式。";
          error.hidden = false;
          saveButton.disabled = false;
          saveButton.textContent = "导入到本机题库";
        }
      });
    },
  });
}

export async function speakingLibraryView(params, seq = state.routeSeq) {
  setDocumentTitle("口语题库");
  const values = {
    search: (params.get("search") || "").trim(),
    part: params.get("part") || "",
    topic: params.get("topic") || "",
    starred: params.get("starred") === "1",
    review: params.get("review") === "1",
  };
  const offset = Math.max(0, Number(params.get("offset") || 0));
  const [data, topics] = await Promise.all([
    api.get(`/api/speaking/questions?${new URLSearchParams({
      search: values.search,
      part: values.part,
      topic: values.topic,
      starred: values.starred ? "1" : "",
      review: values.review ? "1" : "",
      limit: String(PAGE_SIZE),
      offset: String(offset),
    }).toString()}`),
    api.get("/api/speaking/topics"),
    loadSpeakingSettings(),
  ]);
  if (!isRouteCurrent(seq)) return;

  const cards = data.items.map((question, index) => `
    <article class="sp-question-card">
      <div class="sp-question-meta">
        <span class="badge">Part ${question.part}</span>
        <span>${esc(question.topicTitle)}</span>
        ${question.isCustom ? '<span class="badge ok">自建题</span>' : ""}
      </div>
      <div class="sp-question-prompt">${esc(question.prompt).replaceAll("\n", "<br>")}</div>
      <div class="sp-question-tags">
        <span class="tiny muted">题目 ${data.offset + index + 1}</span>
        <span class="badge ${question.hasReference ? "ok" : ""}">${question.hasReference ? "有来源参考" : "暂无来源参考"}</span>
        ${question.starred ? '<span class="badge">已收藏</span>' : ""}
        ${question.reviewPending ? '<span class="badge warn">待复习</span>' : ""}
      </div>
      <div class="sp-question-actions">
        <button class="btn primary small" type="button" data-sp-action="practice" data-question-id="${esc(question.id)}">开始练习</button>
        <button class="btn small" type="button" data-sp-action="star" data-question-id="${esc(question.id)}" aria-pressed="${question.starred}">${question.starred ? "取消收藏" : "☆ 收藏"}</button>
        <button class="btn small" type="button" data-sp-action="review" data-question-id="${esc(question.id)}" aria-pressed="${question.reviewPending}">${question.reviewPending ? "移出待复习" : "标记待复习"}</button>
        ${question.isCustom ? `<button class="btn small" type="button" data-sp-action="edit-custom" data-question-id="${esc(question.id)}">编辑自建题</button><button class="btn small danger" type="button" data-sp-action="delete-custom" data-question-id="${esc(question.id)}">删除</button>` : ""}
      </div>
      <details class="sp-note-editor" ${question.personalNote ? "open" : ""}>
        <summary>${question.personalNote ? "编辑个人笔记" : "添加个人笔记"}</summary>
        <label class="field"><span>个人笔记（仅保存在本机）</span>
          <textarea data-sp-note="${esc(question.id)}" rows="3" maxlength="10000" placeholder="记录自己的思路、词汇或练习重点">${esc(question.personalNote || "")}</textarea>
        </label>
        <button class="btn small" type="button" data-sp-action="note" data-question-id="${esc(question.id)}">保存笔记</button>
      </details>
      ${question.hasReference
        ? `<details class="sp-reference-details" data-sp-reference-id="${esc(question.id)}">
            <summary>查看来源思路、范文与音频</summary>
            <div class="sp-reference-content"><div class="muted small">打开以加载来源材料。</div></div>
          </details>`
        : '<div class="sp-reference-empty">暂无来源参考，仍可直接练习。</div>'}
    </article>
  `).join("");
  const range = data.total
    ? `第 ${data.offset + 1}–${Math.min(data.offset + data.limit, data.total)} 题，共 ${data.total} 题`
    : "没有符合条件的题目";
  const topicOptions = topics.map((topic) =>
    `<option value="${esc(topic.id)}" ${values.topic === topic.id ? "selected" : ""}>${esc(topic.title)}</option>`
  ).join("");

  mount(shell("speaking", `
    <div class="page-head">
      <div>
        <div class="eyebrow">口语题库</div>
        <h1>口语题库</h1>
        <div class="sub">按 Part 和话题筛选题目；你的练习和标记保存在本机。</div>
      </div>
      <div class="row sp-library-head-actions">
        <div class="sp-library-count"><strong>${data.total}</strong><span>道符合条件</span></div>
        <button class="btn primary" id="sp-random-practice" type="button" ${data.total ? "" : "disabled"}>随机抽一题开练</button>
        <button class="btn" id="sp-import-question-pack" type="button">导入 JSON 题包</button>
        <a class="btn ghost" href="/static/speaking-question-pack-template.json" download>下载题包模板</a>
        <button class="btn" id="sp-add-custom-question" type="button">添加自建题</button>
        <a class="btn" href="#/speaking/sets">模考套题</a>
        <a class="btn" href="#/speaking/history">练习历史</a>
        <a class="btn ghost" href="#/speaking/settings">口语设置</a>
      </div>
    </div>
    <section class="card sp-library-panel" aria-label="口语题库筛选">
      <form class="sp-search-form" id="sp-search-form">
        <label class="field sp-search-field"><span>搜索题目或话题</span>
          <input id="sp-search" type="text" value="${esc(values.search)}" placeholder="例如: music, tall building" autocomplete="off">
        </label>
        <button class="btn primary" type="submit">搜索</button>
        <button class="btn ghost" id="sp-clear" type="button">清除筛选</button>
      </form>
      <div class="sp-library-controls">
        <label class="field"><span>考试部分</span>
          <select id="sp-part">
            <option value="" ${values.part === "" ? "selected" : ""}>全部 Part</option>
            <option value="1" ${values.part === "1" ? "selected" : ""}>Part 1</option>
            <option value="2" ${values.part === "2" ? "selected" : ""}>Part 2</option>
            <option value="3" ${values.part === "3" ? "selected" : ""}>Part 3</option>
          </select>
        </label>
        <label class="field"><span>话题</span>
          <select id="sp-topic"><option value="">全部话题</option>${topicOptions}</select>
        </label>
        <label class="sp-toggle"><input id="sp-starred" type="checkbox" ${values.starred ? "checked" : ""}><span>只看收藏</span></label>
        <label class="sp-toggle"><input id="sp-review" type="checkbox" ${values.review ? "checked" : ""}><span>只看待复习</span></label>
      </div>
    </section>
    <div class="row-between sp-library-results">
      <span class="small muted">${range}</span>
      <span class="small muted">每页 ${PAGE_SIZE} 题</span>
    </div>
    ${data.items.length
      ? `<div class="sp-question-grid">${cards}</div>`
      : `<div class="empty sp-library-empty">没有找到题目。可以更换关键词或清除筛选。</div>`}
    <div class="row-between sp-pagination">
      <span class="small muted">${range}</span>
      <div class="row">
        <button class="btn small" id="sp-prev" ${offset === 0 ? "disabled" : ""}>上一页</button>
        <button class="btn small" id="sp-next" ${offset + PAGE_SIZE >= data.total ? "disabled" : ""}>下一页</button>
      </div>
    </div>
  `));

  const readControls = () => ({
    search: document.getElementById("sp-search")?.value.trim() || "",
    part: document.getElementById("sp-part")?.value || "",
    topic: document.getElementById("sp-topic")?.value || "",
    starred: Boolean(document.getElementById("sp-starred")?.checked),
    review: Boolean(document.getElementById("sp-review")?.checked),
  });
  const go = (nextOffset = 0) => navigate(makeHash(readControls(), nextOffset));
  const refreshCurrent = () => {
    const query = makeHash(readControls(), offset).split("?")[1] || "";
    return speakingLibraryView(new URLSearchParams(query));
  };
  const loadedReferences = new Map();
  document.getElementById("sp-import-question-pack")?.addEventListener("click", () => {
    openQuestionPackImporter(async () => {
      if (location.hash === "#/speaking") {
        await speakingLibraryView(new URLSearchParams());
      } else {
        navigate("#/speaking");
      }
    });
  });
  document.getElementById("sp-random-practice")?.addEventListener("click", async (event) => {
    const btn = event.currentTarget;
    btn.disabled = true;
    try {
      const filters = readControls();
      const qs = new URLSearchParams({
        search: filters.search,
        part: filters.part,
        topic: filters.topic,
        starred: filters.starred ? "1" : "",
        review: filters.review ? "1" : "",
      });
      const question = await api.get(`/api/speaking/questions/random?${qs.toString()}`);
      const session = await api.post("/api/speaking/sessions", { mode: "practice", questionId: question.id });
      navigate(`#/speaking/practice/${encodeURIComponent(session.id)}`);
    } catch (error) {
      btn.disabled = false;
      toast(error.status === 404 ? "当前筛选条件下没有可抽取的题目。" : (error.message || "随机抽题失败，请重试"), "error");
    }
  });
  document.getElementById("sp-add-custom-question")?.addEventListener("click", () => {
    openQuestionEditor(null, topics, refreshCurrent);
  });
  document.querySelectorAll(".sp-reference-details").forEach((details) => {
    details.addEventListener("toggle", async () => {
      if (!details.open || details.dataset.loaded === "true" || details.dataset.loading === "true") return;
      const questionId = details.dataset.spReferenceId;
      const content = details.querySelector(".sp-reference-content");
      details.dataset.loading = "true";
      content.innerHTML = '<div class="muted small">正在加载来源参考…</div>';
      try {
        const question = await api.get(`/api/speaking/questions/${encodeURIComponent(questionId)}`);
        loadedReferences.set(questionId, question);
        details.dataset.language = "zh";
        details.dataset.loaded = "true";
        content.innerHTML = referenceMarkup(question, "zh");
        attachSpeedControls(content);
      } catch (error) {
        delete details.dataset.loading;
        content.innerHTML = `<div class="notice danger">${esc(error.message || "参考材料加载失败")}。关闭后可以重新打开重试。</div>`;
      }
      delete details.dataset.loading;
    });
  });
  document.getElementById("sp-search-form")?.addEventListener("submit", (event) => {
    event.preventDefault();
    go(0);
  });
  document.getElementById("sp-clear")?.addEventListener("click", () => navigate("#/speaking"));
  ["sp-part", "sp-topic", "sp-starred", "sp-review"].forEach((id) => {
    document.getElementById(id)?.addEventListener("change", () => go(0));
  });
  document.getElementById("sp-prev")?.addEventListener("click", () => go(Math.max(0, offset - PAGE_SIZE)));
  document.getElementById("sp-next")?.addEventListener("click", () => go(offset + PAGE_SIZE));
  document.querySelector(".sp-question-grid")?.addEventListener("click", async (event) => {
    const button = event.target.closest("button[data-sp-action]");
    if (!button) return;
    const questionId = button.dataset.questionId;
    if (button.dataset.spAction === "reference-language") {
      const details = button.closest(".sp-reference-details");
      const question = loadedReferences.get(questionId);
      if (!details || !question) return;
      const language = details.dataset.language === "zh" ? "en" : "zh";
      details.dataset.language = language;
      const content = details.querySelector(".sp-reference-content");
      content.innerHTML = referenceMarkup(question, language);
      attachSpeedControls(content);
      return;
    }
    const question = data.items.find((item) => item.id === questionId);
    if (!question) return;
    if (button.dataset.spAction === "edit-custom") {
      if (question.isCustom) openQuestionEditor(question, topics, refreshCurrent);
      return;
    }
    if (button.dataset.spAction === "delete-custom") {
      if (!question.isCustom) return;
      const ok = await confirmDialog("删除这道自建题？", "删除后题库中不再显示该题；已有的练习记录和回答快照仍保留。", { okLabel: "删除", danger: true });
      if (!ok) return;
      button.disabled = true;
      try {
        await api.delete(`/api/speaking/questions/${encodeURIComponent(questionId)}`);
        toast("自建题已删除", "ok");
        await refreshCurrent();
      } catch (error) {
        button.disabled = false;
        toast(error.message || "删除失败，请重试");
      }
      return;
    }
    button.disabled = true;
    try {
      if (button.dataset.spAction === "practice") {
        const session = await api.post("/api/speaking/sessions", {
          mode: "practice",
          questionId,
        });
        navigate(`#/speaking/practice/${encodeURIComponent(session.id)}`);
        return;
      } else if (button.dataset.spAction === "star") {
        await api.put(`/api/speaking/questions/${encodeURIComponent(questionId)}`, { starred: !question.starred });
        toast(question.starred ? "已取消收藏" : "已收藏");
      } else if (button.dataset.spAction === "review") {
        await api.put(`/api/speaking/questions/${encodeURIComponent(questionId)}`, { reviewPending: !question.reviewPending });
        toast(question.reviewPending ? "已移出待复习" : "已标记待复习");
      } else if (button.dataset.spAction === "note") {
        const note = document.querySelector(`[data-sp-note="${CSS.escape(questionId)}"]`)?.value || "";
        await api.put(`/api/speaking/questions/${encodeURIComponent(questionId)}`, { personalNote: note });
        toast("笔记已保存在本机");
      }
      await refreshCurrent();
    } catch (error) {
      button.disabled = false;
      toast(error.message || "保存失败，请重试");
    }
  });
}
