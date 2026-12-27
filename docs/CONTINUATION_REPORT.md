# IELTS Local Practice：项目继续开发报告

**检查日期：** 2026-11-13  
**项目目录：** `C:\Users\zz\Desktop\ITLES_Deep`  
**用途：** 后续开发接手说明，记录项目结构、关键约定、本次改动和当前数据状态。

## 项目概况

这是一个 Windows/macOS 单机 IELTS Academic 练习应用。浏览器用原生 HTML/CSS/JavaScript，Python Flask 提供本地 API，Waitress 托管服务，SQLite 保存试卷索引、考试记录和答案。应用不使用前端构建步骤；前端通过 ES modules 直接加载。

主要使用路径是：选试卷 → 预检/选练习范围 → 做题并自动保存 → 逐科交卷 → 报告/复盘 → 历史、错题重练或导出标注。

## 本次请求与改动

将项目扩展为 Windows/macOS 可运行：新增 Mac 安装/启动 shell 脚本和 Finder `.command` 入口；`run.py` 在 macOS 上使用默认浏览器，默认用户数据放在 `~/Library/Application Support/IELTSLocal/`。README 加入安装、运行和 Windows 备份迁移说明。此交付是 Python+浏览器本地运行版，不是签名 `.app`。

根据 Windows 启动截图，启动器现在会先复用 8765/8787 常用端口上的健康实例；若首选端口被占用或被系统保留，会每次加 2 查找可用端口，并由 `open.cmd` 打开实际启动地址。此修复避免重复启动同一服务、以及固定尝试 8787 后打开错误地址。

用户希望从报告点击“回到考试界面”后，仍能在阅读文章和题目上标注高亮，便于复盘。实现范围如下：

- 复盘界面允许在阅读原文、阅读题目/题组说明和听力题目/题组说明上选中文字，新增高亮或高亮笔记；点已有标注可改笔记、改颜色或删除。
- 点已有高亮时，仅在当前没有文字选区时打开 Note；拖选已高亮短语中的一部分会保留选区用于复制，不再误开 Note。
- 前端支持范围重叠的标注：长句与其中的词可以分别高亮/写笔记；更短的标注渲染在较长标注内部，点击词级标记会编辑词级记录。
- 复盘里的答案和 Flag 保持只读。新标注写回原 attempt 的 `annotations`，原成绩和答案不变；复盘页有“Export highlights”按钮，直接导出当前最新标注，回报告后也可从报告页导出。
- 后端现在把浏览器传来的 UTF-16 偏移转换成 Python 字符索引再校验/切片，并拒绝落在代理对中间的范围。自动生成的阅读证据也输出 UTF-16 偏移。
- 标注文本提取覆盖阅读段落、表格、流程图节点和图片说明，使服务端原文校验与浏览器展示的文本保持一致。
- 单词高亮会裁掉所选文本两侧的空格与标点；句子高亮仍保留连续的视觉底色。重复标注匹配时将选区和原文规范化为大小写无关、忽略空格与标点的字母数字序列，因此相同词句能显示原注释。同一阅读文章中，尚未单独标注的重复词句显示为普通文本；悬停显示原笔记浮动框，光标移入注释框时保持打开，点击词条仍可编辑源标注。引用不另存数据库、不在导出中重复生成；用户仍可主动给后续内容添加独立高亮。
- 标注编辑弹窗新增“Remove highlight”：有笔记时改为仅注释状态，保留笔记与点击/悬停入口；无笔记时删除该空标注。选择颜色可重新高亮；“Delete annotation”才会同时删除注释和高亮。无高亮状态编码为颜色 `none`，未改数据库 schema。

相关代码在 `static/js/exam.js`、`exam.py`；功能说明已补入 `README.md`。数据库结构没有变化，无需迁移。

## 架构与模块地图

| 文件/目录 | 职责与继续开发入口 |
|---|---|
| `run.py` | CLI 启动器；优先绑定 `127.0.0.1:8765`，端口占用时每次加 2 自动查找后续端口；发现同版本健康实例时复用。启动 Waitress（4 个线程），打开 Windows Edge 或 macOS 默认浏览器。支持 `--data-dir`、`--port`、`--no-browser`、`--init-only`。 |
| `start.cmd` / `open.cmd` / `setup.cmd` | Windows 启动、快捷入口与依赖安装。`open.cmd` 使用 8787；直接运行 `start.cmd` 默认 8765。 |
| `setup-mac.sh` / `start-mac.sh` / `open-mac.sh` / `*.command` | macOS 环境安装、终端启动、检查服务后打开默认浏览器和 Finder 双击入口。macOS 使用默认浏览器；Python venv 需在 Mac 上重建。 |
| `app.py` | Flask 应用工厂、每请求 SQLite 连接、错误响应和 `/api/*` 路由。API 返回 `{ok, data}` 或 `{ok:false, error:{message}}`。 |
| `db.py` | SQLite schema、连接设置、WAL、`synchronous=FULL`、进程级 `RLock` 与 `BEGIN IMMEDIATE` 写事务。 |
| `papers.py` | 题包加载、校验、登记、ZIP 导入、素材路径解析。题包 `schemaVersion=1`，相同 `paperId + version` 拒绝覆盖。 |
| `scoring.py` | 无数据库/HTTP 依赖的评分与词数纯函数。文本答案按 NFC、空白和大小写规则精确匹配显式 accepted 变体；多选支持按命中项给部分分。 |
| `exam.py` | 核心业务：attempt 状态机、考试范围、服务器计时、草稿、提交、成绩、报告、历史/统计、错题重练、标注、设置。新增复盘标注及 UTF-16 转换也在这里。 |
| `backup.py` | SQLite backup API 生成一致性备份；恢复先解压到 staging、检查数据库完整性和必需表、再生成恢复前安全副本。 |
| `templates/index.html` / `static/style.css` | 单页外壳与响应式样式，无模板化的后端业务。 |
| `static/js/app.js` | Hash 路由：首页、题库、预检、历史/错题、设置、导入。 |
| `static/js/exam.js` | 考试与只读复盘界面：导航、计时、听力段、阅读双栏、高亮交互、写作输入、交卷/中断。 |
| `static/js/questions.js` | 题包 block/group/item 的 DOM 渲染和输入事件绑定。 |
| `static/js/autosave.js` | 单在途保存队列；输入合并、300ms 防抖、最长 1 秒触发、flush 等待 ACK。 |
| `static/js/highlights.js` | 选区范围计算、单词选区裁切、标记与重复词句笔记引用渲染、笔记弹窗。浏览器字符串索引采用 UTF-16。 |
| `static/js/review.js` | 报告、答案证据/音频片段、作文修改稿、重做与删除记录。 |
| `static/js/api.js` / `audio.js` / `ui.js` | API 包装、HTMLAudio 封装、公共 DOM/弹窗/格式化辅助。 |
| `resources/demo-paper/` | 空题库初始化时使用的原创合成演示题，也是题包结构参考。内容由 `tools/demo_listening.py` 和 `tools/demo_reading.py` 提供，再由构建脚本写成 JSON。 |
| `tools/convert_aitingxie.py` | 把本地 Aitingxie 语料转换成应用题包，校验全对/全空计分并生成 ZIP；默认语料位置写在脚本中，当前代码树未包含该源语料。 |
| `tools/build_demo.py` / `build_audio.py` | 生成演示题 JSON 与 flite 音频/时间线。生成音频需要带 flite 的 ffmpeg；运行应用本身不需要。 |
| `tests/test_core.py` | unittest 后端/评分/题包/备份用例；不覆盖真实浏览器交互。 |
| `README.md` / `ACCEPTANCE.md` / `KNOWN_ISSUES.md` | 启动和题包文档、历史验收记录、当前限制。继续开发前建议对照这三份，避免重复实现已有功能。 |

## 核心数据与流程

### 题包格式

ZIP 根目录含 `manifest.json`、`content.json`、`keys.json`、`review.json` 和 `assets/`。题目按 `listening.parts` / `reading.passages` 引用 `groups`；每个 item 有唯一 ID、一个或多个题号和输入类型。答案键独立存于 `keys.json`，公开题包接口会移除 `keys`、解析、听力原文和内部素材路径。

完成版本应作为新版本导入，不要就地改写已登记的题包目录：历史考试指向 `paper_versions.id`，并依赖当时的答案键与内容。

### 考试状态

状态常量在 `exam.py`：`pending → running → completed`；运行中可变为 `paused` 或 `interrupted`，暂停/中断后恢复为 `running`。全真模块固定 Listening → Reading → Writing。练习可以限定科目、听力 Part、阅读 Passage、写作 Task 或 item 集合。

服务器按 `section_runs.elapsed_ms + checkpoint_at` 结算经过时间；心跳约每 2 秒一次，超过 10 秒无心跳会中断并暂停计时。答案经 `/draft` 持久化，前端只有拿到保存 ACK 才显示已保存。听力的音频段和检查段也存于 `section_runs`，段推进有 `segmentId` 校验。

### SQLite 主要表

- `papers` / `paper_versions`：试卷身份和不可覆盖的版本快照。
- `attempts` / `section_runs`：考试范围、状态、时钟、当前科目和父子重练关系。
- `answers` / `essays` / `marks`：客观答案、作文、Flag。
- `results`：每科原始分、最大分、明细和评分器版本；写作标为未批改。
- `annotations` / `view_positions`：选区引用、笔记/颜色、阅读滚动位置。
- `essay_revisions`：报告中另存的作文修改稿。
- `events`：服务端状态事件；当前无专门 UI 展示。
- `settings`：字号和音量。

## 当前目录和本机数据状态

- 工作区没有 Git 仓库元数据，因此本次无法通过 `git status/diff` 判断原有未提交修改；请按文件内容继续，不要假设文件全是本轮新改。
- macOS 默认用户数据位置是 `~/Library/Application Support/IELTSLocal/`；Windows 默认使用项目目录下的 `user-data/`。两端可以通过软件的 ZIP 备份/恢复迁移数据库与题库；`.venv` 不能跨操作系统复制。
- `user-data/db/app.sqlite3` 只读计数显示有 24 个题包版本、2 条考试记录（1 条已完成、1 条状态为 `running`）。检查没有读取作文或答案内容；该进行中的记录是现存用户数据，后续不要用它做功能试验、清库或恢复备份。
- 这 24 个题包是本机 Cambridge Academic 导入版本；内置 Demo 已不在当前题库。`app.js` 首页仍有“内置题库包含 4 个听力部分……”的固定文案，与当前本机题库实际内容不符。后续可改成动态文案或删除，避免误导。
- `ACCEPTANCE.md` 记录了 2026-11-04 在独立 `.testdata/accept` 上的 26 项自动测试通过和 Edge 1366×768 检查。本次测试文件中仍有 26 个 `test_*` 方法；本轮没有重跑测试或浏览器验收。

## 已知边界

详见 `KNOWN_ISSUES.md`。当前设计面向单机、可信题包、单个浏览器标签页。重要约束包括：听力是 flite 合成音、无口语和 AI 写作评分、不生成 overall band 或默认 band 换算；计时依赖服务器墙钟；不支持多标签并发；题包导入不面向恶意 ZIP；没有浏览器自动化回归套件；统计会混合部分题与全真成绩；旧备份没有跨 schema 迁移。

## 建议的接续步骤

1. 重启 Waitress 进程以加载 Python 后端修改；单刷新页面不会重载已导入的 Python 模块。再用隔离数据目录启动应用，在已完成的阅读考试中进入“回到考试界面”，分别试选文章文字、题目提示、题组说明，检查新增标注、点标注编辑/删除、复盘页直接导出。
2. 用含 emoji 的临时文章文本检查选区起止与证据定位；本轮已按 JS UTF-16 语义修正转换，但没有执行这些验收。
3. 视需要修正 `static/js/app.js` 首页“内置题库”固定文案。
4. 若继续改动核心逻辑，再运行 README 中的 unittest 命令；浏览器交互需要单独按 `ACCEPTANCE.md` / `tools/cdp.py` 流程检查。

一个隔离启动示例（不会连接系统默认用户数据目录）：

```powershell
.\.venv\Scripts\python.exe run.py --data-dir .\.tmp\handoff-smoke --port 8788 --no-browser
```

## 本轮检查范围

静态阅读了运行时 Python 模块、前端 JS 模块、模板、测试、题包样例、构建/转换工具和项目说明；对默认用户数据库只做只读汇总。此次未运行 unittest、浏览器脚本或改变用户数据库。新增复盘标注功能尚待按上方步骤做运行验收。
