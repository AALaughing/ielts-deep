# IELTS Local 架构升级实施方案与模型执行手册

适用项目为 `C:\Users\zz\Desktop\ITLES_Deep`。设计基线为源码 `db.APP_VERSION = "1.5.3"`。接手时以新读取的代码为准。本文只定义工作，所有任务初始状态均为「未执行」。文中的命令、期望输出和示例数据均供实施时使用。

## 0. 先给接手模型的指令

### 第一次对话，复制这一段

> 你在维护一套个人使用的 IELTS Local 单机软件。先读根目录 AGENTS.md，再读 docs/IELTS_LOCAL_V2_ARCHITECTURE_SPEC.md 的第 0～4 节和 A01。你本轮只负责 A01 基线。只读检查目录、版本、测试入口、现有修改和依赖关系。说明问题原因、解决方案、拟创建或修改的文件、准备执行的具体命令、测试数据目录、验收条件和回退方式。按 AGENTS.md 等我明确批准后再进行文件修改、测试、启动服务或构建。没有批准时只给出计划。不要提前写 A02，也不要修改正式数据。每次只做一个编号，带字母的编号也单独验收。完成后按第 8 节格式报告结果，等我验收。

### 批准当前步骤时，复制这一段并替换编号

> 同意执行刚才列出的【A01】计划，仅限该步骤的文件和命令。使用独立测试数据，保留我的现有修改。完成后给出实际证据、未验证项和我的验收操作，停在本步骤。不要改下一项，不要发布或覆盖正式数据。

### 交给下一轮或换模型时

> 先读 AGENTS.md、本方案的执行规则、进度表和上一个验收记录。只处理【填入下一个编号】。核对实际源码和前置条件，发现不一致要说清楚。先提具体方案，等待批准。不得把相邻功能一起重写，不得删除旧测试来获得通过。每次报告清楚哪些是实测、哪些只是推断。

### 修复未通过项时

> 【编号】验收未通过。复现步骤为【填写】，预期为【填写】，实际为【填写】。先确认根因和最小改动范围，给出能复现问题的测试与修复方案。经批准后只修该问题，重新执行该项验收和受影响的回归。通过前不进入下一项。

**使用方法**　每轮只发一个编号。人工验收完成后，回复「验收通过，下一项只读准备【编号】」。这句话只确认上一项。授权实施用上面的第二段。若接手模型无法访问项目目录，先提供源码和本文件，排除真实个人数据、录音、模型、虚拟环境和凭据。

## 1. 目标与范围

保留双击启动、浏览器界面、本地数据库、现有题库格式、听读写连考、口语独立模考、笔记、错题、导出、本地转写及手动触发的 Codex 反馈。用户希望持续备考和迭代，优先确保升级后仍能打开原记录、继续考试并解释成绩来源。

| 阶段 | 顺序 | 交付判定 |
|---|---|---|
| 1.6 数据与日常使用 | A01 → A02a → A02b → A03 → A04 → A06 → A05 → A18 对应回归 | 启动目录正确、统计可解释、历史评分可追溯、备份能恢复 |
| 2.0 模块化 | A07a～c → A08a～b → A09a～c → A10a～b → A11 → A12a～c → A13 → A14 → A18 | 外部行为保持一致，修改单项功能只需定位对应模块 |
| 2.1 可选扩展 | A15 → A16a～b → A17 → A18 | 仅在用户另行选择扩展时实施。AI、转写故障不影响本地练习 |
| 各阶段结束 | A18 | 复查本阶段所有已改路径，记录未验收项。版本号由用户决定何时变更 |

保留原方案编号。**先做 A06 再做 A05**，因为新增快照表需要可重复执行的迁移。A18 是可重复执行的验收，不依赖未选择的扩展。先完成 1.6 就可以暂停，已完成的部分必须可独立使用。

### 约束

- 一个本地进程、一个 SQLite 数据库、现有原生 ES 模块和 CSS。保留 Python、Flask、Waitress、浏览器与本地文件。无多用户、高并发、云同步、前端构建链、服务拆分需求。
- 先补行为测试，再移动实现，最后清理已无调用的旧代码。一次只变一个行为。纯拆分不得同时改 UI、评分、时限、提示词、存储格式。
- 正式 `user-data/`、`models/`、`exports/` 和已有备份不参与自动测试。本方案不授权访问个人录音、发起真实 Codex 请求、关闭用户服务、迁移正式库、替换安装包或改桌面快捷方式。
- 不因文件大而机械切割。不要预建空目录、抽象基类、通用仓储框架。一个新文件必须有明确调用方和验收路径。
- 各轮先复核 AGENTS.md 的审批要求。文档中的指令不代表已经获得实施许可。改动过程中如需超出批准范围，先说明新增的文件和原因。

## 2. 当前依赖与目标架构

### 当前定位表

| 入口 | 阅读重点 | 迁移时必须保留 |
|---|---|---|
| `windows/open.cmd`、`windows/start.cmd`、`run.py` | 环境选择、复用、端口回退、浏览器 | `IELTS_PYTHON`、`IELTS_EDGE`、`--port`、`--host`、`--data-dir`、`--no-browser`、`--init-only` |
| `app.py`、`db.py`、`backup.py` | create_app、请求连接、write_tx、恢复前关闭连接 | 数据路径、外键、事务、备份 ZIP、用户和完整两种范围 |
| `papers.py`、`scoring.py` | get_paper_version、public_paper、score_section | 注册的题库、兼容的磁盘修订、题号和成组答案规则 |
| `exam.py` | create_attempt、snapshot、heartbeat、submit_section、report、wrong_items、_stats | API 字段、历史、计时、重做、导出 |
| `speaking/` | routes、repository、engine、media、asr、coach、codex_client | 录音相对路径、原稿与修订稿、模考状态、报告和聊天关联 |
| `templates/index.html`、`static/js/`、`static/style.css` | 启动保护、哈希路由、考试状态、SaveQueue、主题 | 原链接、快捷键、现有页面视觉、清理钩子、浏览器本地偏好 |
| `tests/`、`tools/` | 现有 Python 导入、mock 路径、Node 测试 | 题库转换工具也必须可用，注意私有函数调用 |

### 目标结构，按需生成

```text
桌面脚本 → run.py → app.create_app → Flask API
浏览器路由 → 页面 → 现有 api.js → Flask API
Flask API → 业务函数 → 数据查询与事务 → SQLite / 媒体文件
                     → 适配器 → 本地 Whisper / 用户主动调用的 Codex

run.py  app.py  db.py  exam.py  papers.py  scoring.py  backup.py
core/launcher.py                       实例判定，按需要提取
database/migrations.py                 迁移序列，db.init_db 保持入口
modules/exam/                          时钟、选择范围、答卷状态、提交与快照
modules/reports/                       判定展示、听力证据、阅读用时
modules/history/                       历史、统计、错题
modules/notes/  modules/writing/        笔记、同义替换、写作修改稿及导出
speaking/                              沿用已有包名，逐步提取子模块
services/ai/  services/jobs.py          可选，等到 A15、A16 再创建
static/js/router.js  static/js/pages/  路由及普通页面
static/js/exam/  static/js/speaking/    考试及口语页面
static/css/                            分区样式，style.css 留作兼容入口
tests/  docs/architecture/              验收测试与实施证据
```

**接口约定**　请求处理层只做取参、调用和响应。业务函数显式接收 `conn`、必要的目录和参数。数据库代码不导入 Flask 页面或路由。前端保留 `api.get/post/put/delete/upload`，后端保留 `{ok, data}` 或 `{ok, error}` 及现有 HTTP 状态。新字段只增加，不静默改变旧字段类型。对旧字段语义调整要在本轮明确记录。

**兼容入口**　保留 `import exam`、`from app import create_app`、`db.init_db`、`speaking.routes.create_blueprint`、`speaking.repository`。下层模块不得反向导入旧入口形成循环。先用薄包装显式传入依赖。仅把函数重新导出并不能保证旧 mock 生效，见 A09、A10。保留 `db.APP_VERSION` 的可读取性，独立管理数据库结构版本。

## 3. 每一项的执行与验收协议

1. 核对本项依赖、源文件、相关工具和测试。若工作区没有 Git 元数据，不假设可以回退提交。经批准后在独立目录保存本项将改文件的原始副本及相对路径清单。不要覆盖用户已有修改。
2. 在 `docs/architecture/PROGRESS.md` 只登记实际状态。每次写 `docs/architecture/evidence/<编号>.md`，记录测试命令、环境、实际结果、可复现操作。文件由接手模型在 A01 获准后建立。不得把用户原文、录音或本机密钥写进证据。
3. 缺陷修复先写最小失败用例，先看见失败，再修，再用同一用例确认成功。纯拆分先冻结已有输出，移前移后同一输入比较状态码、关键字段、写入记录。时间及随机 ID 可归一化，保留分数、关联关系、状态和内容。
4. 运行本项定向测试和两类前端测试，执行完整 Python 回归。浏览器相关项另做实际页面检查。测试存在基线失败时，单独记录；若影响当前项，不标为通过。
5. 每次验收只给当前项结论。状态使用「未开始 / 计划待批准 / 实施中 / 自动测试通过待人工验收 / 已验收 / 阻塞」。缺设备或权限的项列出具体未验证动作，不用静态检查代替真人验收。
6. 失败时保留复现证据，回退只针对本轮负责的改动。不得使用全局 reset、clean、覆盖整个目录或直接恢复真实数据库。若数据库已升级，旧程序只在匹配的隔离数据副本中验证。

## 4. 测试命令和隔离环境

以下为 Windows PowerShell 示例，在项目根目录运行。先检查已配置解释器、`windows/start.cmd` 中的可用回退和项目虚拟环境。不要直接假设机器上存在某个固定盘符。下面的命令均需实施阶段获批后执行。

```powershell
$python = $env:IELTS_PYTHON
if (-not $python) {
    $python = @('E:\anaconda3\envs\car\python.exe', '.\.venv\Scripts\python.exe') |
        Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } |
        Select-Object -First 1
}
if (-not $python) { throw '先确认当前项目可用的 Python 解释器' }
& $python -c "import sys, flask, waitress, pytest; print(sys.executable, sys.version)"
if ($LASTEXITCODE -ne 0) { throw '先确认解释器及测试依赖，禁止误用其他环境' }

& $python -m pytest -q tests
node --experimental-vm-modules tests/test_summary_gaps.mjs
node --experimental-default-type=module tests/test_note_editor.mjs
```

每个命令单独核对退出码。`pytest` 能收集 unittest 类和 `tests/test_content_punctuation.py` 中的函数。只跑 `unittest discover` 会漏检函数用例。Node 需要支持相应模块参数。环境缺少依赖时说明缺什么，按授权处理，不把开发依赖加入软件启动依赖。优先复用现有工具。

```powershell
# 示例定向测试。新测试文件在相应步骤创建之后再运行
& $python -m pytest -q tests/test_core.py tests/test_regressions.py -k "backup or restore"
& $python -m pytest -q tests -k speaking
```

不要用固定的历史测试数量作为验收条件。

**启动隔离**　A03 验收之前，`run.py --data-dir` 可能复用别的实例。A01～A02 使用 `create_app(data_dir=临时目录, seed_demo=True)` 和 Flask `test_client()`。需要浏览器时用单独的测试入口直接构造该 app，让本地服务绑定 `127.0.0.1` 上的空闲端口，显式显示测试标识。原服务保持不动。A03 之后先核对健康检查中的数据目录标识再操作网页。

**固定样本**　使用项目演示题、现有测试夹具和合成短音频，建立测试目录 A、B。A 有完成的听读写、错题、中文笔记、写作修改稿、口语文字与录音、转写与修订、模拟反馈；B 有不同的标识记录。用另一组数据测试进行中考试和恢复拦截。用 `TemporaryDirectory` 或 `.testdata/architecture/<本轮唯一ID>`，每次使用新目录。导出桌面路径替换为测试目录。Codex、Whisper 默认替身测试，避免向外发送内容或下载模型。

## 5. 第一阶段 · 先让数据和结果可信

### A01　建立可复现基线

**目标**　让另一位模型能判断改动有没有破坏旧功能。本项不动运行代码。

**执行**

1. 读取 `AGENTS.md`、`README.md`、`docs/KNOWN_ISSUES.md`、`docs/speaking-design/IMPLEMENTATION_STATUS.md`，再对照真实入口。文档中「无口语」等旧结论以代码为准。
2. 建立进度表、`docs/architecture/BASELINE.md` 和 A01 证据。在临时 app 中遍历 `app.url_map.iter_rules()`，按 URL 和方法排序。记录前端 `static/js/app.js` 的哈希路由、入口函数与本地存储键。记录 SQLite 表、关键外键和 `PRAGMA user_version`。
3. 搜索 `tests/`、`tools/`、`speaking/` 的 `import exam`、`exam.`、`patch(`、`from db import`。标记函数移动风险。运行第 4 节基线，分别记录通过、失败、跳过与退出码。
4. 用隔离样本记录一套请求和响应摘要，至少有开考、草稿、提交、报告、历史、错题、口语练习和恢复。记录同一测试窗口尺寸、缩放、四种主题的页面检查方法。可复用现有测试，缺口写入清单。

**通过**　基线可复跑，可确定哪些接口和字段需要兼容。没有软件运行代码改动，没有使用默认数据目录。已有失败列清复现与影响范围。用户可查看基线表和测试结果。

### A02a　验证两种备份的恢复能力

**问题原因**　现有 `backup.py` 已有 SQLite 在线备份、ZIP 校验和恢复前安全副本。需要用独立目录证明恢复出来的记录和文件确实对应。

**解决方案与文件**　先只增加 `tests/test_backup_roundtrip.py`，复用 `tests/test_core.py`、`tests/test_regressions.py` 和 `tests/test_speaking.py` 中的测试夹具。用 A 生成备份，恢复到 B 副本，关闭连接后重新打开。

| 范围 | ZIP 应当包含 | 恢复后的断言 |
|---|---|---|
| full | backup.json、app.sqlite3、papers、speaking/assets、speaking/recordings 中存在的文件 | 可加载题目、播放样本、复习报告；空来源目录按完整替换处理 |
| user | backup.json、整个数据库、个人口语录音 | 目标已有题包和参考素材保留；数据库及录音按备份切换，资源缺失时给出说明 |

个人备份包含整库，恢复会覆盖目标数据库，不能描述为合并记录。比较主键集合、答案、成绩、笔记、修订稿、消息关联和音频 SHA-256，不能只比较行数。运行 `PRAGMA integrity_check` 与 `PRAGMA foreign_key_check`。覆盖无口语表的旧备份、损坏 ZIP、尚未完成的考试、运行中的口语模考。

**通过**　已有保护全部通过。若发现缺陷，保留失败用例，明确列入 A02b，先由用户确认基线发现，不能声称恢复能力全部通过。

### A02b　恢复失败时保住原数据

**问题原因**　`backup.restore_backup` 先覆盖数据库，再删除并复制素材与录音。后续复制失败时可能留下不匹配的数据。已有安全副本不等于自动恢复。

**解决方案**　改 `backup.py`，必要时改 `app.py` 的恢复入口和 `static/js/app.js` 的恢复提示。先完整解压到数据目录下唯一的 staging 目录，校验范围、数据库、相对路径和可恢复的文件。兼容旧备份无口语表。个人备份缺少外部题包时明确列出缺少的资源。备份引用的个人录音缺失须在替换前报出，避免无声丢失。

1. 沿用未完成考试拦截、请求连接关闭、安全备份和现有锁。确保没有本程序仍在使用的活动写连接，必要时在重启后的独立恢复入口执行替换。SQLite 文件及相关 WAL/SHM 必须按同一数据库处理，不能将旧 WAL 留给新库。
2. 先在同一磁盘准备好新数据，保留旧目录以便回退。只切换本次范围涉及的数据库和目录。每成功切换一项记录对应的回退动作。不要替换整个 `user-data`，保留 backups、logs 和其他无关文件。
3. 重新打开数据库并验证主要查询及样本媒体。捕获到切换或校验失败时按逆序恢复原文件，保留安全备份。接口保留 `scope`、`safetyBackup` 和重启提示。明确覆盖普通文件操作失败，不承诺断电时实现跨目录原子切换。

**通过**　在测试目录分别模拟数据库切换后失败、录音切换失败、最终校验失败。每次 B 的原记录与音频哈希不变，仍能启动，能找到安全备份。A02a 全部通过。正常恢复后 A 数据可用。禁止在正式目录做故障演练。

### A03　统一实例复用和启动

**问题原因**　`windows/open.cmd` 用健康状态和口语接口判断，`run.py` 检查版本却在解析数据目录前查找实例。不同目录可能被错误复用。曾出现的 404 根因尚未实测，不能归为本项已复现缺陷。

**解决方案**　修改 `run.py`、`app.py` 的 health、`windows/open.cmd`，按需调整 `windows/start.cmd`，新增 `tests/test_launcher_identity.py`。检查 `mac/scripts/open-mac.sh` 的分发路径和版本判断，仅在明确运行位置后调整。

- 统一先解析项目根路径、实际选择的数据目录和软件版本。对文件路径执行 resolve 与平台大小写标准化。健康响应保留 `status/version/instanceId`，增加 `projectId/dataId`，使用标准化路径的独立 SHA-256 标识，不返回路径原文。每次启动随机生成的 instanceId 只用于区分进程。
- 复用条件为服务健康且版本、项目和数据标识均相同。把同一个判断用于 `find_healthy_instance`、`create_available_server` 各重试分支和 `open_browser_when_ready`。同一数据目录已有不兼容实例时提示关闭旧版本，不自动杀进程或另起第二个写入者。不同数据目录可选空闲端口。缺标识的旧版 IELTS 实例无法确认归属时，明确告知先退出旧版。普通无关端口被占用时继续尝试后续端口。
- Windows 快捷入口继续使用 8787 为首选。CMD 负责定位和启动，复用判定交给 Python。保留现有解释器回退顺序和 Edge 设置，不擅自重建环境。Mac 路径单独验证，未在 Mac 运行就写「未实测」。
- `--init-only` 不打开浏览器，不复用其他目录，`--no-browser` 不触发任何浏览器调用。数据目录不可用时提示实际选择，显式指定的目录失败不应悄悄写入个人库。

**通过**　同项目同目录同版本双击复用，同名不同路径 A/B 分别读到自己的标识记录，等价路径正确复用，旧版不被误开，端口冲突能回退，带空格和中文路径可启动。用替身验证打开浏览器次数，再用两个隔离目录做真实启动验证。保留实际端口和健康标识证据。

### A04　修复首页和历史页统计

**问题原因**　`exam._stats` 将分母不同的原始分相加求平均，以样本中的最大满分显示。`static/js/app.js` 首页和历史页都使用这组数据。

**解决方案**　新建 `modules/history/statistics.py`，纯函数按听力、阅读分别汇总。`exam._stats` 调用它，保持 `/api/history` 的分页、includeStats、byType、trend 和旧调用可用。改两处渲染，新增 `tests/test_history_statistics.py`。不修改存储的成绩。

建议在 `stats` 下新增 `scoreSummary.reading` 和 `scoreSummary.listening`，两科同形。示例输入是 `12/13、13/13、34/40`。

```json
{
  "full": {"attempts": 1, "avgRaw": 34.0, "maxScore": 40, "bestRaw": 34, "recent5Avg": 34.0},
  "partial": {"attempts": 2, "earned": 25, "possible": 26, "accuracyPct": 96.2},
  "all": {"attempts": 3, "earned": 59, "possible": 66, "accuracyPct": 89.4}
}
```

- 只计 completed、已评分、满分大于 0 的记录。完整科目使用 40 分且覆盖全部该科题目的记录，整科单项练习同样纳入。若存在非标准满分，明确列在「其他练习」，不折算成 40 分。最近五次按完成时间降序，ID 破同分。去掉缺失分数，零分有效。
- 全科显示平均原始分，其他练习和综合正确率均使用 `100 × sum(raw) / sum(max)`，最后保留一位小数。空组显示「暂无记录」或「—」，不用零分替代。前端同一格式化函数服务首页和历史。整科与单篇均显示样本量。
- 保留旧结构给兼容调用，新页面禁止继续读取混合的 `avgRaw/maxScore`。前端调用点搜索 `avgRaw`，确认没有遗漏。趋势图的百分比口径不变。统计覆盖全部有效完成记录，不受首页 limit=40 影响。

**通过**　示例显示 34/40、96.2%、89.4%，不再出现 19.7/40。增加空库、仅单篇、零分、写作不评分、六次完整记录、两科混合、分页等用例。首页与历史页同一指标一致，最近五次只取最近五次完整记录。

### A06　先建立数据库结构版本

**问题原因**　`db.init_db` 目前创建基础表、执行 `speaking/schema.sql` 并逐列检查四个口语字段。后续增加快照需确定升级顺序。

**解决方案**　在 `database/migrations.py` 实现有序迁移，入口保留 `db.init_db(db_path)`。使用 `PRAGMA user_version`，先检查当前值是否被使用。下面以未使用的 0 为起点。如发现已有其他版本规则，先说明兼容方案。

1. 版本 1 建立现有基线。空库与已有 1.5.3 库都要支持。沿用原有表和索引定义，仅补缺少的 `is_custom`、`asr_metadata_json`、`prep_notes`、`report_id`。已有列不重复添加，历史字段值不得重置。
2. 每版更新与该版版本号写入同一事务，失败回滚。不要在外层 `BEGIN` 中混用可能隐式提交的 `executescript`。一次迁移可使用一组固定的 `execute` 语句，或在完整脚本中显式管理事务。检查恢复旧备份后走相同初始化流程。高于当前支持的结构版本应停止并解释。
3. 保留 WAL、外键、`db.connect`、`write_tx` 和软件版本号的用途。只要会修改已有用户库，正式发布前应先生成且验证可恢复的备份。开发期间一律用测试库。

**通过**　`tests/test_db_migrations.py` 覆盖空库、无口语表、部分字段缺失、有完整数据的旧库、重复初始化、注入失败后旧版本仍可用、恢复后升级。升级前后业务主键及内容相同，外键检查无结果。A06 本身不要先建快照表。

### A05　冻结本次试卷与评分依据

**问题原因**　`papers.get_paper_version` 会合并磁盘修订。`exam._submit_current` 存储当时判定，`report` 与 `wrong_items` 可能从更新后的题库取正确答案，造成同一条记录判定和答案不一致。

**解决方案**　A06 后增加结构版本 2。在 `modules/exam/snapshots.py` 管理快照；最小改动涉及 `exam.py`、`papers.py`、迁移与报告展示。现有 `exam.snapshot` 是前端考试状态接口，与这里的服务端评分快照分开命名。

```sql
CREATE TABLE attempt_paper_snapshots (
    attempt_id INTEGER PRIMARY KEY REFERENCES attempts(id) ON DELETE CASCADE,
    paper_json TEXT NOT NULL,
    scorer_version TEXT NOT NULL,
    created_at TEXT NOT NULL
);
```

1. `create_attempt` 在完成校验、插入 attempts 拿到 ID 后，在同一个 `write_tx` 中保存本次解析好的试卷 JSON、`SCORER_VERSION` 和时间。直接复用本次读到的 paper，不再从磁盘读一遍。包含题干、选项、题组顺序、评分规则、听力时间线和素材元数据。音频文件不入库，去掉机器绝对路径。个人版先用每场一份 JSON，验收记录示例体积。
2. `paper_for_attempt` 有快照时使用冻结内容，素材根目录按注册版本解析。考试状态、自动保存校验、交卷、报告和复习全部使用同一份内容。保留现有 `public_paper` 过滤，开考 API 不得包含 keys、review、transcript 或原始快照字符串。版本号用于追溯，不能据此宣称能执行任意旧评分算法。
3. 允许兼容的解析更新，不能用更新后的 keys 覆盖快照。建议仅在题目与答案未改变时合并新解析，发生改变时保留原解析。`wrong_items` 当前按 version_id 缓存，需改为区分 attempt_id 的评分内容。检查跨场错题、去重、重做、报告和听力证据。重做新建记录，以当前有效题库开新快照，原记录不变。
4. 无快照的旧记录保留原始得分与判定，明确提示「历史记录未保存当时的完整答案，当前题库答案仅供参考」。不要用新答案伪造旧快照。旧的未完成考试首次升级后的规则来源也要标注；可以保留兼容读取，不在普通 GET 中写库。
5. 重新评分按钮列为独立可选需求，实施前另行确认。本次禁止重新计算并覆盖历史成绩。

**通过**　在 `tests/test_attempt_snapshots.py` 内创建含 review.json 的测试题包，确保 keys.json 热更新确实生效。场次 1 正解 A，开考后改为 B，仍按 A 提交；再改题干，旧报告仍显示原题与 A。场次 2 正解 B，同试卷版本的两次错题各显示各自正解。配对题允许互换，重复选项按旧规则处理。检查旧记录提示、新答卷不泄题、重做隔离、删除级联、备份还原、现有磁盘修订测试均通过。

## 6. 第二阶段 · 保持现有使用体验，逐项拆分

**共同问题原因**　`exam.py`、`static/js/exam.js`、`static/js/app.js` 同时管理多种功能，页面和数据之间存在隐式依赖。一次搬迁全部函数很难定位回归。

**共同解决方案**　下面每一行都是独立任务。先检索函数名和调用者，再移动实现。未列出的模块只允许做必要的导入和调用调整。每项在 `docs/architecture/evidence/` 附「旧入口 → 新位置 → 兼容方式 → 测试名称」表。中途不要删除旧入口。若某行仍过大，按表内顺序一块一验，不合并验收。

### A07a～c　考试核心

| 编号 | 改动指令 | 必须通过的验收 |
|---|---|---|
| A07a | 从 `exam.py` 提取 `attempt_selection / effective_selection / timeline_for_selection / _validate_selection` 到 `modules/exam/selection.py`，时长、`_remaining / _settle` 到 `clock.py`。时间参数显式传入，保留毫秒单位和现有中断规则 | 阅读单篇只出现对应题目，听力单 Part 时间线只含所选范围，写作只显示所选 Task。定时和不计时正确，暂停期间剩余时间不变，恢复不重复扣时 |
| A07b | 把 `_merge_draft / save_draft` 与草稿读写集中到 `drafts.py`。`create_attempt/start_attempt/heartbeat/pause_attempt/resume_attempt/interrupt_attempt` 逐步移入 `session.py`。保留原事务边界及 revision，状态响应由一个函数组装 | 输入中文笔记、答案、标记和作文，等待已保存，刷新后相同。保存中断再继续，媒体位置、分段用时与题目选择一致。模拟保存失败能重试，不能误报已保存 |
| A07c | 抽取 `_submit_current / _upsert_result / _submitted_result / submit_section` 到 `submission.py`。听力推进 `audio_next` 通过显式调用共享提交流程。`scoring.py` 保持独立 | 定时到期与手动提交都只写一条该科成绩，重复提交保持幂等。听力→阅读→写作→报告完整，写作维持未评分，A05 旧答案测试继续通过 |

**实现细节**　`ApiError`、常量和共享查询若阻止拆分，先移动到无反向依赖的小模块并从 `exam.py` 重新导出，避免捕获到不同的异常类。每次只保留一处核心实现。不要复制出两套计时器。定向回归用 `tests/test_core.py` 和 `tests/test_regressions.py`。

### A08a～b　报告、证据和历史

**A08a**　提取听力的 `_align_listening_segment / _listening_auto_audio_map / _listening_snippet` 等到 `modules/reports/listening.py`。阅读证据与 `_reading_pacing` 到 `reading.py`。`_correct_answer / _user_display / _format_review_explanation` 和 `report` 逐步移入报告模块。保留手工解析优先、自动证据回退和原题号。`tools/convert_aitingxie.py` 会直接调用 `exam._listening_auto_audio_map / _listening_item_segment_map / _listening_block_evidence / _answer_display / _listening_snippet`，必须兼容。

**通过**　同一测试卷报告逐题比较判定、正确答案、选项、证据和时段。听力点击对应片段能播放，阅读定位不跨文章，单篇报告不串题，写作稿件关联正确。让题库转换工具在合成样本上调用上述函数，避免直接运行真实转换任务。

**A08b**　`history / _stats / wrong_items / retry_items` 按列表、统计、错题拆入 `modules/history/`。汇总沿用 A04。错题重做只向考试模块请求新建练习。保留 `limit/offset/section/dedup/paper_id/qtype`、已归档卷历史和最近复习位置。首页只需要汇总时可分离重型题型分析，但先以测试数据计时，未测量就不宣称速度提升。

**通过**　同一道错题错两次时，普通列表两条，去重模式一条并且次数正确。按试卷、题型、分页筛选返回一致；同版本跨场重练不会混入其他版本。检查全局统计不随翻页变化，A04/A05 回归通过。

### A09　笔记、词汇与写作

按下列顺序一项一验。若当前只批准笔记，完成笔记即停。

1. **A09a 笔记**　将 annotations、复习位置、`all_highlights`、CSV 与桌面导出拆至 `modules/notes/`。保留 UTF-16 offset 转换、文段 ID 与选区回显。旧测试通过 `patch("exam._highlights_desktop_dir")` 指向临时目录，包装层必须在调用时解析这个函数，并将目录或函数传给新实现。直接复制函数引用可能导致 mock 失效并写入真实桌面。
2. **A09b 词汇**　提取 `_extract_synonym_pairs / synonym_cards / export_synonyms_csv`。保持原格式解析、检索、分页和导出列。用包含中英文、逗号、引号、箭头、换行的夹具测试。
3. **A09c 写作**　提取 `essay_revisions / add_essay_revision / update_essay_revision / delete_essay_revision / export_writing_markdown`。保留原稿、修改稿、时间、任务过滤与未批改状态。

**逐项通过**　A09a 选择带 emoji 的文字，刷新后选区与笔记准确，桌面导出只落到临时位置，模拟磁盘错误时不写其他目录。A09b 搜索、去重和 CSV 内容一致。A09c 修改稿增改删不改变原稿，Task 1 导出不出现 Task 2。运行 `tests/test_summary_restoration.py`、`tests/test_regressions.py` 与笔记 Node 测试。

### A10a～b　口语后端

**A10a 数据访问**　保持 `speaking/repository.py` 对外入口，按需拆出 `speaking/repos/questions.py`、`sessions.py`、`answers.py`、`reports.py`。分别处理题目与偏好、套题与场次、草稿录音及转写、反馈和对话。`generate_mock_plan` 与套题校验留在单独的计划函数。保留 `speaking/engine.py` 的状态转换与时钟，保留原表结构、路径和 ID。不要改动试题语料。

**通过**　创建自定义题→收藏→保存笔记→筛选→练习→重练比较。导入同一测试包两次符合原复用规则。单题文字稿与音频稿均可提交，修订稿不覆盖原始识别。删除测试记录不影响其他会话或公共素材。

**A10b 路由**　保留 `speaking.routes.create_blueprint`，在同一个 Blueprint 上分组注册题目、会话、模考、录音和反馈路由。保留 `/api/speaking` 前缀，不能重复拼接。先处理题目，再处理录音，最后处理模考和反馈，每组比较 A01 URL 表。把反馈输入选择、归属检查、结果保存移到业务函数，路由保留请求校验和错误响应。

**通过**　对照 `tests/test_speaking_asr.py`、`test_speaking_review.py` 中对 `speaking.routes.transcribe_local / resolve_model_path / analyze_with_codex / analyze_mock_with_codex / reply_with_codex` 的替换。用延迟解析或显式传参确保替身生效。模拟离线时仍能保存录音和文本，错误码不变。模考设备检查、开始、Part 1、Part 2 准备与发言、Part 3、结束、复习、报告关联闭环。禁用外部请求时测试仍能通过。

### A11　路由与常规页面

**执行**　从 `static/js/app.js` 提取 `routePath/router` 到 `router.js`。保留 `boot`、`hashchange`、`window.__IELTS_BOOTED__` 和启动错误提示。路由表接收页面函数，页面通过公共工具导航，禁止相互循环导入。按首页与题库、考前页、历史与设置、笔记与同义词、导入页分批移动到 `static/js/pages/`。各批次先验证对应链接再继续。保留 `ui.js` 的 `nextRouteSeq/isRouteCurrent`，保留口语和考试已有离开确认。

**通过**　A01 中每条哈希地址直接打开、刷新、前进后退均命中正确页面。已保存旧链接可用。两次快速跳转后旧请求不能覆盖当前页面。取消离开停在考试原页，确认离开成功保存中断。模拟 API 失败有错误提示，重试可重新加载。对应页面无意外 404、空白或控制台模块错误。

### A12a～c　考试页面拆分

保留 `static/js/exam.js` 导出的 `examView/reviewExamView`。由一次页面挂载创建上下文，传入需要的渲染、保存和导航函数。不允许各模块单独启动心跳或保存队列。

| 编号 | 文件与职责 | 页面验收 |
|---|---|---|
| A12a | `static/js/exam/listening.js` 负责 renderListeningBody、音频条、片段推进、核对倒计时、复习播放器；复用 AudioController 和 EvidenceMiniPlayer | 听力完成后进入下一阶段一次；切换复习片段无双声；保存退出后续播位置符合原行为 |
| A12b | `static/js/exam/reading.js` 负责 renderReadingBody、分栏、定位与阅读事件；复用 questions.js、highlights.js、note_format.js | 分栏拖拽、选区高亮、填空和下拉、笔记刷新、翻题定位、回看上次位置；运行两个 Node 用例 |
| A12c | `static/js/exam/writing.js` 负责 renderWritingBody、输入和词数；由上层统一 buildDraft、flush 和提交 | Task 1 与 2 切换不丢稿，最后一行输入后立即保存退出，重开文字一致；提交后可看原文和修改稿 |

### A13　样式分区与卡片回归

**执行**　检查 `templates/index.html` 的主题预加载和样式入口。先按原有级联顺序拆 `static/style.css` 中独立的页面规则，再处理公共按钮、变量、布局和主题。可使用有序 link 或放在入口最前的 @import，保持加载顺序。页面新增规则限定在页面根节点内。维持 `light/paper/dark/contrast`、阅读字体和字号 14～22。不要重新设计整体外观。

**通过**　同一演示数据、100% 缩放，至少比较 1366×768、较宽桌面和窄屏。重点复测口语题库两列卡片。记录右卡展开前后的高度及按钮相对卡顶偏移，左侧展开个人笔记或参考内容后差值不超过 1 CSS px，右侧折叠状态不变；再左右互换。允许同一网格的下一行正常下移。检查阅读滚动、固定导航、主题对比和模态框没有遮挡。

### A14　统一页面退出和清理顺序

**问题原因**　路由维护 speakingLeave、speakingCleanup、viewCleanup、examLeave 等钩子，`destroyExam` 已释放多类资源。重构时要保留已有行为，避免退出确认前清掉仍在使用的资源。

**解决方案**　约定每个页面只注册一个当前页面控制器。复用已有清理函数，按页面逐步适配。

```javascript
// 顺序示意，按当前路由状态实现
const allowed = await activePage.beforeLeave?.()
if (allowed === false) return restorePreviousHash()
await activePage.destroy?.()
const seq = nextRouteSeq()
await mountNextPage(seq)
```

考试确认后先 flush 并提交 interrupt，再销毁。保存失败留在原页并恢复时钟。取消离开不得停止录音或失去输入。旧 leave 如已清理，不能再重复清理。destroy 要可重复调用，释放当前页面持有的定时器、音频、麦克风轨道、对象 URL、事件和轮询。过期异步结果检查序号，不取消已经提交的保存。

**通过**　进入退出 3 次后按键一次只触发一次，旧页音频和麦克风释放，倒计时不加速。模拟保存失败输入保留，点击取消继续原考试，快速转页无旧内容闪回。真实麦克风未测试时明确标为待人工验收。

## 7. 可选扩展与最终验收

### A15　抽取共享 AI 调用

**问题原因**　Codex 协议、口语提示词和口语结果格式关联在现有客户端中，后续增加写作或阅读时容易复制协议代码。

**解决方案**　将通用的进程通信、临时会话、超时及协议错误封装到 `services/ai/`。`speaking/codex_client.py` 保留 `analyze/analyze_mock/reply/check_connection` 兼容入口。口语规则、提示词、引用校验与结果解析继续由 `speaking/coach.py` 管理。保持现有只读、临时会话与无执行环境的限制。转写走本地 `speaking/asr.py`，用户确认的文本来源与目标分设置继续生效。

**通过**　执行 `tests/test_speaking_codex_protocol.py`、`test_speaking_coach.py`、`test_speaking_mock_coach.py` 和口语路由测试。单题、整场、追问都只用用户选择的文本。模拟请求断言无原始录音、绝对路径或无关记录。验证模型参数、错误提示、引用真实性及禁止虚构发音结论或分数的规则。离线时仍能录音、保存、本地转写。新增阅读和写作 AI 按钮不在本项内。

### A16a　可选的后台任务基础

**触发条件**　先记录一次模拟长转写及报告等待时的操作体验。若用户不需要跳转后继续处理，允许直接跳过 A16a 和 A16b。

**执行**　新增 `services/jobs.py`。使用进程内 `ThreadPoolExecutor(max_workers=1)`，同一任务一次执行。只给转写和报告创建任务。用内存记录 `jobId / kind / targetId / status / error / resultId`，结果沿用现有 SQLite 字段。后台函数显式接收 db_path 和必要 ID，独立建立并关闭连接，禁止跨线程复用 `g.db`。模型运行时不持有写事务。执行前后比对回答版本或音频标识，避免旧结果覆盖新录音。

**接口建议**　保留原同步接口和 HTTP 返回。新增 `POST /api/speaking/jobs` 接收任务类型和目标 ID，返回 HTTP 202 和 jobId；`GET /api/speaking/jobs/<jobId>` 返回 queued、running、succeeded 或 failed。根据任务类型复用原有输入校验和归属检查。重复点击同一有效任务返回原 ID。进程重启只保证已落库的数据，任务找不到时重新读取录音及报告状态，提示用户手动重试。不得自动再次发起外部请求。

**通过**　用假模型暂停执行期间能获取题库和保存草稿。重复点击不生成两份结果。失败后保留录音和原文，可重试。录音被替换后旧任务不落库。服务重启后已成功的结果可查。

### A16b　口语页面接入

**执行**　先在 `static/js/speaking/practice.js` 接转写，再接单题及模考报告。检查 `history.js` 的整场复习入口。UI 按「录音已保存 → 本地识别中 → 核对原文 → 手动请求反馈 → 查看报告」展示。轮询间隔约 1 秒，切页停止轮询，回页先读已保存结果；同一浏览会话可按目标 ID 找回任务 ID。保留文字练习和原始录音按钮。AI 失败不触发重新录音。

**通过**　提交后跳转再回来能看到状态和最终结果。快速双击只产生一次转写或一次反馈。断开 AI 能继续本地练习。考中不显示答案、反馈或后台教练。真人识别准确率需同一段授权样本、人工原文和同一归一化方式比较，不能用假模型结果证明。

### A17　面向目标 7 分的学习档案

**执行**　优先复用现有历史、错题、口语会话和报告。新增只读汇总函数与页面分区，不重复存储原答案。听读显示 A04 的完整均分、练习正确率、题型表现；写作显示完成篇数、修改次数；口语显示完成的单题与模考次数、已有录音时长、重练对比和最近建议。没有语音活动检测时标签写「录音时长」。目标 7 分只读取用户设置，不能自动生成预测成绩。

**通过**　预置一场完成模考、一次中断模考、两次单题练习及一次重练，事先列出预期统计。草稿、中断和完成分开，重复进入页面不重复计数，删除测试记录后结果同步变化。空库有明确引导和练习入口。每个指标能回到对应记录。无 AI 时本地统计照常。

### A18　阶段回归与发布前检查

每个阶段独立执行。将下表逐行复制到本阶段证据，未涉及项可标记「本阶段未改，已跑基线回归」。遇到缺少设备、平台或授权，注明「未验证」，不写通过。验收通过不自动授权安装、发布或迁移正式数据。

| 人工或自动验收路径 | 必须观察到的结果 |
|---|---|
| 新建空白测试目录、打开已有测试库、启动两次 | 环境和数据目录正确，无误复用或重复初始化 |
| 首页 → 题库 → 导入、归档、恢复、打开试卷 | 能按版本打开，重复导入遵循原规则，历史保留 |
| 听力 → 阅读 → 写作 → 交卷 | 时限、音频、自动保存、提交顺序、报告符合基线 |
| 单篇练习 → 中断 → 刷新继续 → 重做 | 范围、剩余时间、回答、标记和媒体位置一致 |
| 复习 → 证据定位 → 添加笔记 → 同义替换 → 导出 | 选区、复习位置与 CSV、Markdown 结果可核对 |
| 修改隔离题库答案后重开旧报告 | 新旧场次按各自依据显示，统计示例通过 |
| 口语 → 展开卡片 → 单题文字或录音 → 保存回放 | 相邻卡片稳定，草稿刷新可见，录音保存与回放正常 |
| 本地转写 → 手动校对 → 反馈 → 追问 → 重练 | 原文与修订分离，选取文本正确，报告和对话不串场 |
| 模考 → 设备预检 → Part 1 → Part 2 → Part 3 → 复习 | 模拟时钟覆盖转换；另行记录真人完整一场、麦克风释放和正常计时是否实测 |
| 备份 full、user → 还原到独立目录 → 重启 | 数据量、关联、录音哈希、资源范围和失败回退一致 |
| 四种主题、常用桌面尺寸、缩放和快捷键 | 无新增遮挡、重叠、重复监听或控制台异常 |
| 第 4 节全量命令、A01 URL 差异表、工具导入检查 | 无新增失败、无意外少收集的用例、无未说明的接口变化 |

**发布边界**　只列建议的文件清单、升级前备份与恢复演练结果、尚未验证的平台和风险。不要打包 `user-data`、个人录音、模型、日志、测试数据、凭据或虚拟环境。若系统使用现有打包脚本，检查新增的 Python 包、CSS 和迁移文件被包含。正式部署另行确认。

## 8. 每轮模型必须交付的格式

### 开工前

```text
当前编号和唯一目标
现有行为与问题原因（写明文件和函数，区分已复现与推测）
解决方案及保持不变的行为
本轮准备修改或新增的文件
准备运行的命令和独立测试目录
通过条件、人工验收动作和回退方法
等待当前步骤批准
```

### 完成后

```text
编号 / 状态 / 本轮实际变更
修改文件及函数 / 为什么需要改
失败复现或迁移前基线 / 修改后实际值
执行命令 / 退出码 / 通过、失败、跳过数量
接口差异 / 数据差异 / 证据相对路径
用户如何验收（点击路径、输入样例、预期结果，最多五步）
未验证项目与原因 / 回退方法
建议下一编号（只列出，暂不执行）
```

### 进度表示例

| 编号 | 目标 | 前置 | 状态 | 证据 | 人工验收 |
|---|---|---|---|---|---|
| A01 | 基线 | 已确认目录 | 未开始 | 待生成 | 未验收 |
| A02a | 备份往返验证 | A01 | 未开始 | 待生成 | 未验收 |

实际进度表按第 1 节顺序逐项展开，A09 分为 a、b、c，A18 按阶段分别记录。证据以实际操作为准。第一轮只处理 A01。
