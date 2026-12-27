# IELTS Local Practice

Windows / macOS 单机运行的 IELTS Academic 模拟练习软件。Python（Flask + Waitress）提供本地 HTTP 服务，默认浏览器打开原生 HTML/CSS/JavaScript 页面；不需要 Node.js、Electron、React、Docker、云服务或独立数据库。依赖安装完成后，考试和题库数据均在本机使用。

> 这是个人练习工具，不是 IELTS 官方软件。内置演示题为原创功能演示内容，难度未校准；听力为本地合成的 flite 语音。首页不宣称官方产品。

## Windows 快速开始

双击桌面 **IELTS Academic** 可直接打开练习网页。快捷方式使用 `pythonw.exe` 运行 `windows\desktop.pyw --port 8787`，不会打开终端。重复打开会复用同一后台服务。端口占用时会自动选择下一个可用端口。

- 关掉网页后，本地服务继续运行。保存练习和录音后，双击桌面 **停止 IELTS Academic** 并确认即可退出。它只停止当前项目和数据目录对应的后台服务。
- 如果旧版黑色窗口还开着，先保存练习，在旧窗口按一次 `Ctrl+C`。以后用桌面图标打开。运行日志保存在 `user-data\logs\app.log`。
- 如需重建两个桌面快捷方式，请将目标设为可用 Python 环境的 `pythonw.exe`，起始位置设为项目根目录。分别使用参数 `-B "项目完整路径\windows\desktop.pyw" --port 8787` 和 `-B "项目完整路径\windows\desktop.pyw" --stop`，把“项目完整路径”替换成本机实际路径。

需要查看终端输出时，先停止后台服务，再从项目根目录运行调试入口。

```bat
windows\start.cmd --port 8787
```

调试入口未指定端口时优先使用 `8765`。在调试窗口按 `Ctrl+C` 可以停止其启动的服务。

首次在其他机器/目录使用，或 `.venv` 被删除时：

```bat
windows\setup.cmd
```

如果系统找不到 Python，请先指定实际解释器路径：

```bat
set IELTS_PYTHON=C:\Path\to\python.exe
windows\setup.cmd
```

当前这个工作区的 `.venv` Python 3.13 不能加载 `_ctypes`；已验证可用的解释器是 `E:\anaconda3\envs\car\python.exe`。`start.cmd` 会在本机未设置 `IELTS_PYTHON` 时自动优先选择这套可用环境；也可以在 PowerShell 显式指定后启动：

```powershell
$env:IELTS_PYTHON = 'E:\anaconda3\envs\car\python.exe'
.\windows\start.cmd --port 8787
```

命令行入口 `windows\open.cmd` 会按 `IELTS_PYTHON`、本机 car 环境、项目 `.venv` 的顺序选择对应的 `pythonw.exe`。直接双击批处理文件可能短暂闪过命令行窗口。桌面快捷方式直接指向已验证的解释器，更换环境时请同时更新两个快捷方式的目标。

也可以手动运行：

```bat
python run.py
python run.py --data-dir .\mydata --port 8765 --no-browser
python run.py --init-only
```

端口默认从 `8765` 开始；如果端口被占用或被 Windows 保留，启动器会尝试 `8767`、`8769` 等后续端口并打印实际地址。若已有 IELTS Local 服务，则复用该实例。Edge 路径可用 `IELTS_EDGE` 指定；找不到时使用系统默认浏览器。

## macOS 快速开始

需要 macOS 和 Python 3.11 或更新版本。把项目源码放到 Mac 上后，在终端进入项目目录：

```bash
bash setup-mac.sh
bash start-mac.sh
```

`setup-mac.sh` 会建立 Mac 专用的 `.venv`、安装 Flask/Waitress 并初始化题库。启动时使用 macOS 默认浏览器（如 Safari）打开本地页面；保持终端窗口运行，按 `Ctrl+C` 停止服务。也可以双击启动：先在终端运行一次 `chmod +x setup-mac.command start-mac.command`，然后双击 `setup-mac.command` 安装、双击 `start-mac.command` 打开系统（已运行就只打开页面，未运行则启动服务）。

可选启动参数与 Windows 相同：

```bash
bash start-mac.sh --port 8787
bash start-mac.sh --data-dir "$HOME/IELTSLocal-Test" --port 8788 --no-browser
```

Mac 上的数据默认保存在 `~/Library/Application Support/IELTSLocal/`。Windows 的 `.venv` 不能复制到 Mac；在 Mac 上重新运行安装脚本即可。若 Windows 版已有题库和考试记录，可从 Windows 设置页下载完整备份，再在 Mac 的“设置与数据”页选择备份并恢复；这会替换 Mac 当前数据库和题库，恢复前会自动保留一份副本，恢复后重启应用。

本项目的 macOS 版本通过 Python 本地服务和浏览器运行，包含终端启动脚本，不是已签名/公证的独立 `.app` 安装包。

当前开发环境是 Windows，Mac 启动脚本尚未在 macOS 实机验收；首次使用时请确认服务能在 Mac 上启动，并检查 Safari 的听力播放、自动保存与备份恢复。

## 已实现范围

### 阶段一：完整考试闭环

- 首页、题库、考前准备、听力/阅读/写作考试页、报告、历史。
- 全真顺序 Listening → Reading → Writing；模块内自由跳题；交卷后锁定。
- 单项练习：整科、阅读单篇、写作单 Task、听力单 Part；可计时或不限时。
- 听力：4 个 Part 的真实可播放合成音频 + 2 分钟检查段；全真不提供暂停/拖动，练习提供暂停/拖动。
- 阅读：左文章/右题目独立滚动、可拖动分隔线、每篇保存滚动位置。
- 写作：Task 1/2 独立 textarea、共用计时、词数统计；`spellcheck=false`。
- 答案自动保存到 SQLite；成功 COMMIT 后才显示“已保存”。
- 服务端权威计时、每 2 秒心跳、超过 10 秒间隔标记中断；恢复后从最后保存点继续。
- “保存并退出”中断考试；首页未完成记录可继续。
- 客观题纯函数评分、原始分报告、逐题解析、历史记录。
- Windows/macOS 本地启动入口、Waitress 服务和默认浏览器自动打开。

### 阶段二：约定功能

- 阅读文章、题目与题组说明支持高亮/笔记；“回到考试界面”复盘时答案与旗标只读，标注仍可新增/编辑/删除；JS UTF-16 偏移保存，原文证据定位。单词高亮会裁掉选区两侧的空格与标点；句子保持连续底色，但重复注释匹配时忽略大小写、空格和标点。同一篇文章内，尚未单独标注的重复词句保持普通显示，但悬停可看原注释；注释框可移入查看，点击词条可编辑或取消高亮并保留注释。
- 阅读位置、当前题号保存；作文修改副本（不覆盖原稿）与人工备注。
- ZIP 题包导入：`manifest.json / content.json / keys.json / review.json / assets`；同步导入，同 `paperId + version` 拒绝覆盖。
- 错题列表与“重做所选”：按完整 item 重练，旧成绩只读，新建 `parentAttemptId` 练习。
- 历史统计：完成次数、听力/阅读平均原始分、题型正确率、样本数。
- 备份下载、备份恢复（恢复前自动保留当前副本，完成后提示重启）。
- 设置页：字号、音量、备份/恢复、导入入口。
- 听力片段复盘与听力原文；阅读证据“查看原文”高亮。
- 报告只读回顾（保留答案、Flag、阅读高亮和滚动位置；可在原文与题目上补充复盘标注，并可在复盘界面直接导出最新标注）与“只看错题 / 重做错题 / 重做本套”。
- 报告页和历史列表可删除单场考试记录（不删除试卷）；运行中的考试不可删除。
- 报告页可导出全部高亮为 Markdown。Windows 导出为连续编号的“选中文本 + 注释”清单，按文章原文位置排序，题目标注接在文章标注后，不显示题号、颜色或 Passage 分组；Mac 保留原有分组格式。
- 题目、题目说明也可以选中后高亮并写标注；Windows 导出会保留选中文本和注释，不输出题号。

### 个人口语模块

- 从同一首页进入 Speaking，复用本机导入的642道题及来源中已有的参考思路、范文和音频；支持文字/语音单题练习、练习历史、反馈对话、重练对比和完整三部分模拟考试。
- 录音保存在当前数据目录。安装 faster-whisper Small 或 Medium 模型后，转写在本机 CPU/INT8 运行；首次安装需要下载模型，之后可本地识别。Small速度较快，Medium更偏向识别效果、耗时和内存占用更高。模型文件放在项目 `models/faster-whisper-{small,medium}`，不进入用户数据备份。
- Codex教练使用本机 Codex App Server 登录态。生成反馈时发送题目和用户明确选择的文字答案；录音文件不发送。报告和聊天记录保存在本机SQLite。
- 当前工作区已安装本地ASR依赖和Small/Medium模型。新环境运行 `tools\setup-speaking-asr.cmd` 安装依赖和默认Small；可运行 `tools\setup-speaking-asr.cmd medium` 安装Medium。脚本优先选择已验证的本机Python，也可通过 `IELTS_PYTHON` 指定解释器。启动程序不会自动下载模型。
- 报告用于语言学习建议；当前版本不生成口语总分或发音分。目标设置为7分不代表预测用户成绩。

## 界面截图

![首页](docs/screenshots/home.png)

![40/40 报告](docs/screenshots/report-40.png)

## 演示题

`resources/demo-paper/` 是空库启动时自动生成的完整演示题：

- `Academic Demo 01`，版本 `1`，Academic。
- 听力：4 个 Part、40 题、4 个 MP3；另有 `audio-check.mp3` 用于考前音频检查。
- 阅读：3 篇原创文章、40 题。
- 写作：Task 1 表格题、Task 2 观点讨论题，各 1 项。
- 听力原文、答案键、逐题解析和阅读证据偏移在 `review.json` / `keys.json`。
- 音频由 `tools/build_audio.py` 使用 ffmpeg 内置 flite 离线合成，语速与音色仅用于功能演示，不代表官方考试音频。
- 总听力约 8 分钟，加 2 分钟检查段；比真实 IELTS 听力短，属于演示取舍。
- 当前用户题库已有 24 套正式 Academic 试卷，Demo 01 已从当前题库删除；只有题库完全为空时才会自动生成演示题。

重新生成题包 JSON（不重新生成音频）：

```bat
.venv\Scripts\python.exe tools\build_demo.py
```

重新生成音频（需要 ffmpeg，且包含 flite 滤镜）：

```bat
.venv\Scripts\python.exe tools\build_audio.py
.venv\Scripts\python.exe tools\build_demo.py
```

## 数据目录

默认位置按系统区分：

```text
Windows: <项目目录>\user-data\
macOS:   ~/Library/Application Support/IELTSLocal/
  db/app.sqlite3
  papers/<paperId>/<version>/
  backups/
  staging/
  logs/app.log
  runtime/
```

Windows 默认把数据保存在项目目录内，便于桌面版本使用并避免写入系统数据目录权限问题：

```text
<项目目录>\user-data\
```

考试记录、题包、备份和日志都会保存在该目录，功能不变。

旧版本如果已在 `%LOCALAPPDATA%\IELTSLocal\` 保存过数据，该目录不会被删除或自动合并；可从软件设置页导出备份，再恢复到当前数据目录。

代码目录升级不会覆盖用户数据。`--data-dir` 可用于测试/便携目录；不要放在网络盘或同步盘。题库素材由服务端 `send_from_directory` 返回，支持标准 Range。

## 目录结构

```text
app.py                 Flask 应用与 HTTP API
run.py                 Waitress 启动器 / 默认浏览器打开
setup-mac.sh           macOS Python 环境与依赖安装
start-mac.sh           macOS 终端启动器
open-mac.sh            检查运行状态并打开默认浏览器
setup-mac.command      macOS Finder 双击安装入口
start-mac.command      macOS Finder 双击运行入口
db.py                  SQLite schema、连接、写事务
papers.py              题包加载/校验/登记/ZIP 导入
scoring.py             评分与词数纯函数
exam.py                考试状态机、时钟、草稿、提交、报告、统计
backup.py              SQLite + 题库备份/恢复
templates/index.html
static/style.css
static/js/app.js       路由、首页、题库、准备页、历史、设置、导入
static/js/exam.js      考试壳、听力/阅读/写作交互、计时、中断
static/js/questions.js 题型渲染
static/js/autosave.js  单在途保存队列
static/js/audio.js     HTMLAudio 封装
static/js/highlights.js 高亮/笔记
static/js/review.js    报告与作文修改稿
resources/demo-paper/  内置完整演示题与 MP3
tests/test_core.py     评分/题包/考试/备份测试
KNOWN_ISSUES.md        已知限制
```

## 测试

```bat
python -m unittest discover -s tests -v
```

测试使用 `.testdata/` 下的独立数据目录，不碰默认用户数据；覆盖评分规则、题包结构、完整三科流程、口语流程、中断恢复、标注、备份恢复。当前工作区可先在 PowerShell 设置 `$env:IELTS_PYTHON='E:\anaconda3\envs\car\python.exe'`，再以 `& $env:IELTS_PYTHON -m unittest discover -s tests -v` 运行。

## 从爱听写题库转换

如果本地有 `Aitingxie_QuestionBank` 的 `public/external/aitingxie` 数据，可先把指定 Academic 套题转成标准 ZIP：

```bat
.venv\Scripts\python.exe tools\convert_aitingxie.py --tests 10/1,11/1,20/1
```

转换全部 24 套完整 Academic 三科试卷：

```bat
.venv\Scripts\python.exe tools\convert_aitingxie.py --all-full
```

在 macOS 上运行时，先把 `Aitingxie_QuestionBank` 文件夹复制到 Mac 或连接的磁盘，再传入 Mac 上的实际路径；转换需要 `ffprobe` 可执行文件：

```bash
./.venv/bin/python tools/convert_aitingxie.py \
  --source "/Volumes/雅思资料库/Aitingxie_QuestionBank" \
  --out build/aitingxie --all-full
```

原始 `Aitingxie_QuestionBank` 文件夹不能直接在“导入题包”页选择。转换后会得到多个独立题包 ZIP，在 Mac 的“导入题包”页逐个选择；不要把整个 `build/aitingxie` 再压成一个 RAR/ZIP 上传。单次上传上限为 300 MiB。如果题目已在 Windows 版导入，优先使用上面的完整备份恢复方式。

生成目录：`build/aitingxie/`。脚本会：

- 读取 `catalog.json` 与三科 `exam.json`；
- 合并 4 个听力 Part、3 篇阅读、2 个写作 Task；
- 转换表格、地图/示意图、matching、多选等题型；
- 复制音频和图片，写入 `manifest/content/keys/review/assets`；
- 用应用自身的 `papers.validate_paper` 校验，并做全对 40/40、全空 0/40 评分检查；
- 给题包补一个独立的合成 `audio-check`，并输出可直接在“导入题包”中导入的 ZIP。

只建议转换你有权个人使用的资料；不要公开分发官方题目或录音。该来源中 General Training、Speaking 和机经不会自动进入 Academic 转换。

## 题库格式（简版）

ZIP 根目录包含：

```text
manifest.json
content.json
keys.json
review.json
assets/
```

`manifest.json`：`schemaVersion=1`、`paperId`、`version`、`title`、`examType=academic`、`license`、`assets`。
`content.json`：`listening`、`reading`、`writing`、`groups`。
`keys.json`：`itemId -> {kind:"text"|"single"|"unordered", ...}`。
`review.json`：`{items: {itemId: {explanation, evidence, audioEvidence}}, transcript: [...]}`。

完整字段与示例直接参考 `resources/demo-paper/`。只支持用户自己按模板准备的可信题包；不提供通用恶意题包防护或压缩炸弹检测。导入前请先在副本上检查。

## 设计参照与边界

- UI 参照 IELTS 官方机考示例的布局语言：白底、深色文字、浅灰分区、细边框、少圆角、无装饰卡片/渐变/动画；不复制官方标志，不冒充官方产品。
- 参考入口：<https://ielts.org/take-a-test/preparation-resources/sample-test-questions/academic-test>
- 计时、保存、恢复、词数算法是个人练习软件的明确选择，不声称等于官方考试软件内部实现。
- 不含口语，因此不计算 overall band；写作不自动评分，只显示“未批改”。
- 默认不做分数换算；只有题库配置来源与版本的换算表时才可能显示预估 band。

## 常见问题

| 现象 | 处理 |
|---|---|
| Windows 双击 start.cmd 闪退 | 在命令行运行 `start.cmd` 看错误；检查 `.venv\Scripts\python.exe` 是否存在 |
| macOS 找不到 Python | 安装 Python 3.11+，或设置 `IELTS_PYTHON` 后运行 `bash setup-mac.sh` |
| macOS 双击 `.command` 被阻止 | 在终端运行 `chmod +x setup-mac.command start-mac.command`；首次打开时按系统提示允许本地脚本 |
| Windows 找不到 Python | 设置 `IELTS_PYTHON` 指向实际 `python.exe`，再运行 `setup.cmd` |
| Edge 提示现有实例正以管理员权限运行 | 点“否”，完全退出 Edge 后从开始菜单正常打开；检查 Edge 快捷方式的“兼容性/高级”设置，取消“以管理员身份运行”。IELTS Local 不需要管理员权限 |
| Windows 数据目录无法写入 | 默认目录为项目内 `user-data`；确认当前 Windows 用户有权写入项目目录 |
| 端口被占用或 Windows 报 WinError 10013 | 启动器会自动尝试后续端口并打开实际地址；若仍失败，关闭重复启动窗口后再运行 |
| 浏览器没有自动打开 | 按启动窗口打印的实际地址打开；Windows 优先启动 Edge，可检查 Edge 路径或设置 `IELTS_EDGE` |
| 音频没有声音 | 准备页先播放“音频检查”；检查系统音量/输出设备；全真模式不提供暂停 |
| 全真听力不能暂停/跳模块 | 全真模式按顺序进行，听力播放期间不能暂停或提前交卷；需要暂停、跳模块请用“单项练习” |
| 保存失败 | 页面保留文本，点击右上角“保存失败，点此重试”；不要直接关闭页面 |
| 页面关闭后如何继续 | 重新启动，首页“未完成考试”点击继续；会显示恢复说明 |
| 恢复/备份失败 | 查看数据目录下 `logs/app.log`（Windows 为项目内 `user-data`；Mac 为 `~/Library/Application Support/IELTSLocal`）；确认没有未完成考试 |
| 导入失败 | 检查 ZIP 根目录结构、`schemaVersion`、`paperId+version` 是否重复 |

## 验收说明

本项目已按设计的“有限验收”原则完成：

- 自动测试 26 项通过（评分规则、完整流程、范围、中断、标注、备份恢复）。
- 在 1366×768 的 Edge 无头浏览器中检查了首页、题库、准备页、听力、阅读、写作、检查段、报告、历史、设置、导入页。
- 用完整答案键验证了听力 40/40、阅读 40/40 的计分；用短计时验证了到时自动交卷。
- 没有做物理断电测试；没有做多浏览器/多标签并发测试；没有做恶意题包测试。

更多已知限制见 [KNOWN_ISSUES.md](KNOWN_ISSUES.md)。
