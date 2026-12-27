import { api } from "../api.js";
import { confirmDialog, esc, isRouteCurrent, mount, navigate, setDocumentTitle, shell, state, toast } from "../ui.js";
import { loadSpeakingSettings } from "./settings.js";

const p1Topics = (plan) => [...new Set((plan.p1Questions || []).map((question) => question.topicTitle))];
const answerCount = (plan) => (plan.p1Questions || []).length + 1
  + (plan.p2Followups || []).length + (plan.p3Questions || []).length;

function planSummary(plan) {
  const topics = p1Topics(plan);
  return `<div class="sp-plan-summary">
    <div><span class="badge">Part 1</span><strong>${plan.p1Questions.length} 道题</strong><span class="small muted">${topics.map(esc).join("、")}</span></div>
    <div><span class="badge">Part 2</span><strong>1 张题卡</strong><span class="small muted">${esc(plan.p2Question.topicTitle)} · ${plan.p2Followups.length} 道同话题追问</span></div>
    <div><span class="badge">Part 3</span><strong>${plan.p3Questions.length} 道题</strong><span class="small muted">围绕 Part 2 话题</span></div>
  </div>`;
}

export async function speakingSetsView(seq = state.routeSeq) {
  setDocumentTitle("模考套题");
  let draftPlan = null;
  let savedSets = [];
  try {
    const [sets] = await Promise.all([api.get("/api/speaking/sets"), loadSpeakingSettings()]);
    if (!isRouteCurrent(seq)) return;
    savedSets = sets;
  } catch (error) {
    if (!isRouteCurrent(seq)) return;
    mount(shell("speaking", `<div class="notice danger">${esc(error.message || "套题加载失败")}</div>`));
    return;
  }

  const render = () => {
    const draft = draftPlan ? `
      <section class="card sp-generated-plan" aria-label="新生成的模考套题">
        <div class="row-between sp-plan-heading">
          <div><span class="eyebrow">RANDOM MOCK PLAN</span><h2>新套题已生成</h2></div>
          <button class="btn small" type="button" id="sp-regenerate-set">重新生成</button>
        </div>
        <p class="small muted">这里只显示话题和题量；开始考试后才会按顺序呈现题目，不显示范文答案。</p>
        ${planSummary(draftPlan)}
        <div class="sp-save-set-form">
          <label class="field" for="sp-set-title"><span>套题名称</span>
            <input id="sp-set-title" maxlength="100" value="${esc(draftPlan.title || "")}" placeholder="给这套题起个名字">
          </label>
          <button class="btn primary" id="sp-save-set" type="button">保存到本机</button>
        </div>
      </section>` : "";
    const cards = savedSets.map((savedSet) => `
      <article class="card sp-saved-set" data-set-id="${esc(savedSet.id)}">
        <div class="row-between">
          <div><h3>${esc(savedSet.title)}</h3><div class="small muted">保存于 ${esc(savedSet.createdAt)}</div></div>
          <span class="badge">${answerCount(savedSet.plan)} 个回答位</span>
        </div>
        ${planSummary(savedSet.plan)}
        <div class="sp-set-actions">
          <button class="btn danger small" type="button" data-sp-delete-set="${esc(savedSet.id)}">删除套题</button>
          <button class="btn primary small" type="button" data-sp-create-session="${esc(savedSet.id)}">用这套题创建模考</button>
        </div>
      </article>`).join("");
    mount(shell("speaking", `
      <div class="page-head">
        <div><h1>模考套题</h1>
          <div class="sub">随机选取 Part 1 话题、Part 2 题卡及同话题 Part 3 问题；套题保存在本机。</div></div>
        <div class="row"><a class="btn" href="#/speaking">返回题库</a><button class="btn primary" id="sp-generate-set" type="button">随机生成一套</button></div>
      </div>
      ${draft}
      <section class="sp-saved-sets-section">
        <div class="row-between"><h2>已保存套题</h2><span class="small muted">${savedSets.length} 套</span></div>
        ${cards || '<div class="empty">还没有保存的模考套题。点击“随机生成一套”开始创建。</div>'}
      </section>
    `));

    document.getElementById("sp-generate-set")?.addEventListener("click", async (event) => {
      const button = event.currentTarget;
      button.disabled = true;
      try {
        const result = await api.post("/api/speaking/sets/generate", {});
        draftPlan = result.plan;
        draftPlan.title = `口语模考 · ${new Date().toLocaleDateString()}`;
        render();
      } catch (error) {
        button.disabled = false;
        toast(error.message || "生成套题失败，请重试。", "error");
      }
    });

    document.getElementById("sp-regenerate-set")?.addEventListener("click", async (event) => {
      const button = event.currentTarget;
      button.disabled = true;
      try {
        const result = await api.post("/api/speaking/sets/generate", {});
        draftPlan = { ...result.plan, title: document.getElementById("sp-set-title")?.value || "" };
        render();
      } catch (error) {
        button.disabled = false;
        toast(error.message || "重新生成失败，请重试。", "error");
      }
    });

    document.getElementById("sp-save-set")?.addEventListener("click", async (event) => {
      const button = event.currentTarget;
      const title = document.getElementById("sp-set-title")?.value.trim() || "";
      if (!title) {
        toast("请先填写套题名称。", "error");
        return;
      }
      button.disabled = true;
      try {
        await api.post("/api/speaking/sets", { title, plan: draftPlan });
        draftPlan = null;
        savedSets = await api.get("/api/speaking/sets");
        toast("套题已保存在本机。");
        render();
      } catch (error) {
        button.disabled = false;
        toast(error.message || "保存套题失败，请重试。", "error");
      }
    });

    document.querySelectorAll("[data-sp-delete-set]").forEach((button) => {
      button.addEventListener("click", async () => {
        const setId = button.dataset.spDeleteSet;
        const ok = await confirmDialog("删除模考套题？", "删除后该套题组合将从列表中移除；已完成的模考记录不受影响。", { okLabel: "删除", danger: true });
        if (!ok) return;
        button.disabled = true;
        try {
          await api.delete(`/api/speaking/sets/${encodeURIComponent(setId)}`);
          savedSets = savedSets.filter((item) => item.id !== setId);
          toast("套题已删除", "ok");
          render();
        } catch (error) {
          button.disabled = false;
          toast(error.message || "删除套题失败，请重试。", "error");
        }
      });
    });

    document.querySelectorAll("[data-sp-create-session]").forEach((button) => {
      button.addEventListener("click", async () => {
        button.disabled = true;
        try {
          const session = await api.post("/api/speaking/sessions", {
            mode: "mock",
            setId: button.dataset.spCreateSession,
          });
          toast(`已创建模考会话，${session.answers.length} 个回答位置已按套题顺序保存。`);
          navigate(`#/speaking/preflight/${encodeURIComponent(session.id)}`);
        } catch (error) {
          button.disabled = false;
          toast(error.message || "创建模考会话失败，请重试。", "error");
        }
      });
    });
  };

  render();
}
