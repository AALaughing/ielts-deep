import { api } from "../api.js";
import { esc, isRouteCurrent, mount, setDocumentTitle, shell, state, toast } from "../ui.js";

const DEFAULTS = {
  targetBand: 7,
  helpLanguage: "zh",
  asrModel: "small",
  asrModelPath: "",
  codexModel: "",
  fontSize: 16,
};

export function applySpeakingFont(settings) {
  const size = Number(settings?.fontSize || DEFAULTS.fontSize);
  document.documentElement.style.setProperty("--speaking-font-size", `${size}px`);
}

export async function loadSpeakingSettings() {
  try {
    const settings = await api.get("/api/speaking/settings");
    applySpeakingFont(settings);
    return settings;
  } catch {
    applySpeakingFont(DEFAULTS);
    return DEFAULTS;
  }
}

export async function speakingSettingsView(seq = state.routeSeq) {
  setDocumentTitle("口语设置");
  let settings;
  let asrStatus;
  try {
    [settings, asrStatus] = await Promise.all([
      api.get("/api/speaking/settings"),
      api.get("/api/speaking/asr/status"),
    ]);
    if (!isRouteCurrent(seq)) return;
  } catch (error) {
    if (!isRouteCurrent(seq)) return;
    mount(shell("speaking", `<div class="notice danger">${esc(error.message || "口语设置加载失败")}</div>`));
    return;
  }
  applySpeakingFont(settings);
  const bandOptions = Array.from({ length: 11 }, (_, index) => 4 + index * 0.5).map((band) =>
    `<option value="${band}" ${Number(settings.targetBand) === band ? "selected" : ""}>${band.toFixed(1)}</option>`
  ).join("");

  mount(shell("speaking", `
    <div class="page-head">
      <div><h1>口语设置</h1>
        <div class="sub">偏好只保存在本机。目标分数用于练习方向，不代表当前成绩或AI估分。</div></div>
      <a class="btn" href="#/speaking">返回题库</a>
    </div>
    <form class="settings-grid sp-speaking-settings" id="sp-settings-form">
      <section class="card">
        <h2>学习目标</h2>
        <label class="field"><span>目标口语分数</span>
          <select name="targetBand">${bandOptions}</select>
        </label>
        <label class="field"><span>AI讲解语言</span>
          <select name="helpLanguage">
            <option value="zh" ${settings.helpLanguage === "zh" ? "selected" : ""}>中文</option>
            <option value="en" ${settings.helpLanguage === "en" ? "selected" : ""}>English</option>
          </select>
        </label>
        <div class="setting-row sp-font-setting">
          <label for="sp-font-size">题目字号</label>
          <input id="sp-font-size" name="fontSize" type="range" min="12" max="24" step="1" value="${settings.fontSize}">
          <span class="mono" id="sp-font-size-value">${settings.fontSize}px</span>
        </div>
      </section>
      <section class="card">
        <h2>本地语音识别</h2>
        <label class="field"><span>识别模型</span>
          <select name="asrModel">
            <option value="small" ${settings.asrModel !== "medium" ? "selected" : ""}>Small：速度较快，默认推荐</option>
            <option value="medium" ${settings.asrModel === "medium" ? "selected" : ""}>Medium：优先识别效果，运行较慢且更占内存</option>
          </select>
        </label>
        <label class="field"><span>ASR模型文件夹（可留空使用默认位置）</span>
          <input name="asrModelPath" type="text" maxlength="1000" value="${esc(settings.asrModelPath)}" placeholder="例如：E:/models/faster-whisper-small">
        </label>
        <div id="sp-asr-settings-status" class="notice ${asrStatus.ready ? "ok" : ""}">${esc(asrStatus.message)}<br><span class="mono">${esc(asrStatus.modelPath)}</span></div>
        <p class="small muted">首次安装默认 Small：运行 <code>tools/setup-speaking-asr.cmd</code>。若想试更高识别效果，运行 <code>tools/setup-speaking-asr.cmd medium</code> 下载 Medium，再选择 Medium。首次下载需要网络；识别在本机 CPU/INT8 运行，Medium 会更慢、更占内存，实际效果请用自己的录音对比。填写自定义模型文件夹后会优先使用该目录。日常识别不连接云端。</p>
      </section>
      <section class="card">
        <h2>Codex反馈</h2>
        <label class="field"><span>Codex模型名（可留空使用默认模型）</span>
          <input name="codexModel" type="text" maxlength="120" value="${esc(settings.codexModel)}" placeholder="留空使用Codex默认模型">
        </label>
        <p class="small muted">本页不保存API密钥或登录凭证；Codex认证由本机Codex管理。</p>
      </section>
      <div class="sp-settings-save-row">
        <span class="small muted">设置写入当前软件的本地SQLite。</span>
        <button class="btn primary" type="submit">保存口语设置</button>
      </div>
    </form>
  `));

  const form = document.getElementById("sp-settings-form");
  const font = document.getElementById("sp-font-size");
  font?.addEventListener("input", () => {
    const size = Number(font.value);
    document.getElementById("sp-font-size-value").textContent = `${size}px`;
    applySpeakingFont({ fontSize: size });
  });
  form?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = new FormData(form);
    const button = form.querySelector('button[type="submit"]');
    button.disabled = true;
    try {
      settings = await api.put("/api/speaking/settings", {
        targetBand: Number(values.get("targetBand")),
        helpLanguage: String(values.get("helpLanguage") || "zh"),
        asrModel: String(values.get("asrModel") || "small"),
        asrModelPath: String(values.get("asrModelPath") || "").trim(),
        codexModel: String(values.get("codexModel") || "").trim(),
        fontSize: Number(values.get("fontSize")),
      });
      asrStatus = await api.get("/api/speaking/asr/status");
      const statusBox = document.getElementById("sp-asr-settings-status");
      statusBox.classList.toggle("ok", Boolean(asrStatus.ready));
      statusBox.innerHTML = `${esc(asrStatus.message)}<br><span class="mono">${esc(asrStatus.modelPath)}</span>`;
      applySpeakingFont(settings);
      toast("口语设置已保存在本机");
    } catch (error) {
      toast(error.message || "保存设置失败，请检查填写内容。", "error");
    } finally {
      button.disabled = false;
    }
  });
}
