# IELTS Local 口语模块：Luna 实施与逐功能验收规范

版本：3.1；更新：2026-11-16；性质：实施与逐功能验收基准。当前代码已实现本规范的功能目标；尚未通过的人工验收项及真实设备限制记录在 `docs/speaking-design/IMPLEMENTATION_STATUS.md`，不能据此宣称 F01–F24 全部完成。

本文是唯一的功能、接口和验收规范；`docs/speaking-design/` 中的研究与UI图作为参考，发生冲突时以本文及用户后续指令为准。继续开发时无需阅读聊天历史猜需求，直接从 `docs/speaking-design/IMPLEMENTATION_STATUS.md` 的未通过项目开始，不重新选择技术栈。

## 1. 总目标与完成定义

在现有 IELTS Local 软件内新增个人口语模块，沿用原启动入口。用户能使用已有642道题，文字或录音练习，本地转写后调用Codex获取中文反馈，完成三个部分的语音模考，关闭再打开后仍能回看录音、回答、对话和报告。

用户口语基础较弱，目标7分。不要擅自认定其现有Band。教学先帮助说出简单完整答案，再改语法、用词和展开。每次优先纠正1–3点，不默认生成难词堆砌范文。

必须满足：同软件启动、现有题库复用、文字与语音、录音本地保存、本地识别、Codex文字教练、严格模考、参考材料、复习、历史、备份恢复。

当前版不提供发音分或口语总分：本地识别模型只负责转写，Codex收到文字不足以评价发音和实际流利度。报告显示语法、词汇、内容组织建议及回放。资料自带的6/7分标签写为“来源参考示例”，不代表用户得分。

不做：多用户、登录会员、高并发、Redis、消息队列、Docker、云同步、自动采集新题、实时双工语音、视频考官、复杂断线续考、音素评分。只保留正常流程需要的权限提示、保存失败提示和服务未连接提示，不扩展异常场景工程。

最终完成 = 本文F01–F24全部有验收证据；依赖未安装、只有假数据、仅通过mock测试、按钮没有实际作用均不算完成。真实麦克风需要用户操作时标为待人工验收，不能代替用户编造已通过。

## 2. 目标驱动的执行方法

一次只实现一个F编号：阅读该目标 → 列出改动文件 → 完成最小纵向闭环（页面/API/保存）→ 执行该项验收 → 记录证据 → 进入下一项。禁止先堆完所有页面再统一接后端。

创建 `docs/speaking-design/IMPLEMENTATION_STATUS.md`，列出所有F编号，初始状态全部为TODO。状态只能是TODO、DOING、PASS、BLOCKED。最多一个DOING。每个PASS记录：目标、文件、测试命令与结果、人工步骤、截图/日志路径、已知限制。不能把“写了代码”当验收。

依赖被阻塞时可做不依赖它的下一项，但必须保留BLOCKED，不声称全部完成。每次结束给用户报告已通过哪些编号、剩余哪些、下一步是什么，不要求用户每完成一个按钮都批准。用户要求逐功能验收意味着逐功能验证，不意味着每项都停下来询问。

若使用产品的目标模式：为当前F编号建立具体目标，验收成功再完成该目标。没有目标工具时用上述状态文件达到相同效果。不要创建一个“把所有东西做完”且没有中间证据的大目标。

## 3. 现有代码接入点

已核实项目为Python Flask + Waitress + 原生ES模块 + SQLite。

| 现有位置 | 要做的事情 |
|---|---|
| app.py / create_app | 注册speaking Blueprint，传入现有DATA_DIR/DB_PATH；复用g.db |
| db.py | 初始化新增口语表；继续使用现有连接/事务工具 |
| templates/index.html | 加载口语样式；保留app根元素 |
| static/js/app.js / router | 添加#/speaking下的页面路由 |
| static/js/ui.js / shell | 增加口语导航；提供口语页面清理钩子 |
| static/js/api.js | 复用JSON请求；录音另写multipart上传，不能JSON.stringify Blob |
| backup.py | 同时备份/恢复口语素材与用户录音 |
| run.py / open.cmd | 保持同一服务、同一端口与启动器 |
| tests/test_core.py | 在实施前记录现有测试结果，最后回归 |

不把Speaking塞进原听读写attempts/section_runs模型，也不修改原听读写考试顺序。口语使用独立表和页面。避免用原state.examAttemptId保存口语ID；增加speakingCleanup/speakingLeave，切页时释放录音和定时器。

推荐目录（无需增加更多层）：

```text
speaking/__init__.py      Blueprint创建
speaking/routes.py        HTTP输入输出
speaking/repository.py    SQL读写
speaking/importer.py      源资料转换
speaking/engine.py        组卷、状态机、时间
speaking/asr.py           本地识别
speaking/voice.py         已有音频/本地补充朗读
speaking/codex_client.py  唯一Codex适配文件
speaking/coach.py         提示词、反馈数据检查
static/js/speaking/       library,practice,recorder,exam,report,history,settings,api
static/speaking.css       全部样式以.sp-或.speaking-root限定
tools/convert_speaking.py 命令行导入入口
tools/setup_speaking.py   安装说明所用的模型准备入口
tests/test_speaking.py    关键业务验证
```

## 4. 数据与组件流向

```mermaid
flowchart TD
 UI[现有浏览器应用中的口语页面] --> API[同一Flask的/api/speaking]
 API --> DB[现有SQLite中的speaking表]
 API --> FILE[DATA_DIR/speaking素材与录音]
 FILE --> ASR[本机faster-whisper]
 ASR --> TXT[原始转写与校对版]
 TXT --> CODEX[Codex文字教练：联网]
 CODEX --> DB
 ENGINE[本地考试状态机] --> API
 FILE --> PLAYER[本地题目与范文播放器]
```

后端控制阶段和保存；前端负责录音、显示、播放、用户动作。AI不能改考试时间或直接写用户数据库。网络只用于首次下载模型、Codex文字请求；默认不上传音频。

所有应用数据路径从app.config['DATA_DIR']派生，必须尊重--data-dir。不能在业务代码写死桌面路径。题库源路径仅导入工具使用。

```text
DATA_DIR/db/app.sqlite3
DATA_DIR/speaking/assets/<asset-id>.mp3
DATA_DIR/speaking/recordings/<session-id>/<answer-id>.webm
DATA_DIR/speaking/exports/
项目/models/faster-whisper-small/  默认模型，可重新下载，不纳入每日备份
项目/models/faster-whisper-medium/ 可选高精度候选模型，可重新下载，不纳入每日备份
```

数据库保存相对路径，媒体通过本地HTTP返回。用户录音与题库素材分开。媒体URL不暴露磁盘绝对路径。

## 5. 源题库：准确读取方法

源根：`E:/雅思资料库/Aitingxie_QuestionBank/data/external/aitingxie/`；主文件 `parsed/speaking.json`。该文件是记录数组；先遍历每条record，不能直接把根当一个topic。独立speaking-*.json是同一资料的副本，不同时再导入。

每条record有标准化questions和扩展speaking_topics，两层字段不同：

| 目标 | 从哪里读 |
|---|---|
| 源话题标识/名称 | record.exam_id / record.exam_name；实现时先打印首条记录键确认 |
| 标准问题ID、Part、题干 | record.questions[].question_id / part / question_stem |
| 源问题数字ID | 标准问题source_question_id |
| 扩展问题匹配ID | record.speaking_topics[].questions[].topic_issues_id，转换字符串后匹配source_question_id |
| 参考材料 | 匹配扩展问题.answer_ideas.ideas[] |
| 参考思路 | idea.points、title_en、title_zh |
| 6/7分示例 | idea.band_6_0 / band_7_0，各含en、zh、audio_url、word_alignments |
| 题目朗读 | answer_ideas.question_audio_url |
| 音频映射 | speaking_topic.media[]的source_url → path |

扩展speaking_topic本身只有part/title/category/questions/source_fields/media，不能读它的exam_id。扩展question没有标准question_id/part/question_stem；不能混用两层字段。

媒体path如media/audio/xxx.mp3，拼接源根。原文件名不能从URL猜；必须走映射。拷贝实际用到的提问和完整范文音频，按目标asset-id去重。词级短音频不做首版功能，但可保留对齐JSON，不必复制所有10352文件。

导入要求：保留题干原文；将br转换换行、去HTML标签和实体；P2保留完整原题干，另拆提示点用于显示。拆分失败时仍显示完整题卡，不能丢句。标准part决定所属部分。P2/P3按照同record分组关联，不能随机跨话题拼接。

已核实预期：92话题，642唯一题目，P1=241、P2=58、P3=343；625题有参考材料、17题没有。625题朗读音频存在。来源VERIFIED只表示采集对应，不是官方认证。

重复导入按source ID更新源字段，保留个人笔记、收藏和练习记录。历史回答保存题目快照，源题更新不改变历史。当统计不符，先输出差异并调查，不能为了凑642而生成假题。

## 6. 最小数据库契约

所有时间用UTC ISO字符串，显示转本地；ID统一字符串UUID，源题ID可以直接用来源ID。以下字段为必需；JSON用TEXT存储。表名前缀speaking_，不与旧表重名。

| 表 | 字段 |
|---|---|
| topics | id PK, title, source, source_id, metadata_json |
| questions | id PK, topic_id FK, part INTEGER, prompt, cue_json, reference_json, prompt_asset_id, source_url, source_date, starred INTEGER DEFAULT 0, review_pending INTEGER DEFAULT 0, personal_note TEXT DEFAULT '' |
| assets | id PK, relative_path, mime, source_url, kind |
| sets | id PK, title, plan_json, created_at |
| sessions | id PK, mode(practice/mock), status(draft/running/completed/aborted), parent_id, plan_json, state_json, created_at, started_at, finished_at |
| answers | id PK, session_id FK, question_id nullable, ordinal, question_snapshot_json, input_type(text/audio), draft_text, submitted_text, audio_path nullable, duration_ms, transcript_raw, transcript_corrected, asr_segments_json, asr_metadata_json, submitted_at |
| reports | id PK, session_id FK, input_snapshot_json, report_json, model, created_at |
| messages | id PK, session_id FK, answer_id nullable, role, text, created_at |

设置复用旧settings存一个speaking命名空间：target_band=7、help_language=zh、asr_model_path、codex_model可空、font_size。不要复制Codex凭证进应用数据库。

practice每个session只对应一道题和一次回答。重练新建session，parent_id指向旧session。mock一个session多个answer，ordinal按考试顺序递增。草稿可更新；submitted_text、原录音、transcript_raw提交后不被润色覆盖。校对写transcript_corrected，报告保存输入快照，后续校对不会悄悄改变旧报告。

## 7. 固定HTTP接口

前缀/api/speaking；成功沿用{ok:true,data:...}，失败沿用原项目错误结构。JSON字段使用camelCase，SQL snake_case，只在repository/序列化层转换。

| 方法/路径 | 输入与效果 |
|---|---|
| GET /questions | part/topic/search/starred/review/limit/offset；返回items,total |
| GET /questions/:id | 完整题目、参考材料、本地媒体URL |
| POST /questions | 用户添加题目：part,topicId,prompt,cue；返回新题 |
| PUT /questions/:id | 编辑题目或starred/reviewPending/personalNote |
| POST /import | 上传自定义JSON题包；内置资料首次用CLI导入 |
| GET/POST /sets | 列出/保存用户选择的题组计划 |
| POST /sessions | mode,questionId或setId；返回session |
| GET /sessions/:id | 当前状态、回答、报告概要 |
| POST /sessions/:id/start | 预检后开始模考，返回首个action |
| POST /sessions/:id/event | expectedStateId,type,answerId；返回state,action |
| POST /sessions/:id/answers | questionId,ordinal,inputType；先创建回答ID |
| PUT /answers/:id/draft | text；保存草稿 |
| POST /answers/:id/audio | multipart字段file，实际音频blob；返回落盘路径对应URL |
| POST /answers/:id/submit | text或已存录音引用；锁定原始回答 |
| POST /answers/:id/transcribe | 本地识别，返回rawText,segments |
| PUT /answers/:id/transcript | correctedText |
| POST /sessions/:id/report | 同步生成并保存报告 |
| POST /sessions/:id/chat | answerId,message；返回教练回复 |
| GET /history | 筛选条件，返回会话列表 |
| GET /sessions/:id/export | Markdown下载 |
| GET/PUT /settings | 读取/保存口语设置，不返回凭证 |
| GET /asr/status | 检查本机 faster-whisper 依赖和完整模型目录；不下载模型 |
| POST /connections/check | 检查识别模型、本地声音、Codex可用性 |
| GET /media/:assetId | 播放题目/范文 |
| GET /answers/:id/audio | 回放用户录音 |

### 自定义 JSON 题包格式

`POST /api/speaking/import` 支持 `application/json` 请求体，也支持 multipart 字段 `file` 上传 `.json` 文件；题包上限 2 MiB。模板文件：`static/speaking-question-pack-template.json`。

```json
{
  "format": "ielts-speaking-question-pack",
  "version": 1,
  "packId": "my-speaking-pack-v1",
  "title": "我的口语题包",
  "topics": [{ "id": "weekends", "title": "Weekends" }],
  "questions": [
    {
      "id": "weekends-p1-1",
      "topicId": "weekends",
      "part": 1,
      "prompt": "Do you usually do anything special on weekends?",
      "cue": []
    },
    {
      "id": "weekends-p2-1",
      "topicId": "weekends",
      "part": 2,
      "prompt": "Describe a weekend that you enjoyed.",
      "cue": ["When it was", "What you did", "Who you spent it with", "Why you enjoyed it"]
    }
  ]
}
```

题包必须包含唯一的话题ID、题目ID和有效的话题引用；Part只能是1/2/3；Part 2最多8条提示点、每条不超过200字符，题干最多5,000字符。建议一直保留同一个`packId`和题目ID。重复导入会更新相同题目并保留收藏、笔记、复习状态；题包中已删除的题目不会自动从本机删除。没有来源范文/音频的自建题会显示空态。整包先校验再事务写入，格式错误时不留下部分题目。

Speaking设置路径为`GET/PUT /api/speaking/settings`，复用旧`settings`表中的`speaking`命名空间，存储目标分数、讲解语言、ASR模型目录、Codex模型名和字号。默认目标为7.0；目标可选4.0–9.0的半分档，讲解语言为中文/英文，字号为12–24。模型目录和模型名只存普通文本；API不接受API密钥或登录凭证。设置保存后重启仍保留。

Codex和ASR使用普通同步请求；前端显示处理中并禁用重复按钮。不要为此引入任务队列。模型加载采用进程内单例，首次打开口语时预热即可，不让旧听读写启动等待加载模型。

## 8. 录音与本地识别实现规则

浏览器通过getUserMedia({audio:true})和MediaRecorder录音。保存录音前收集全部dataavailable片段，等stop事件后组成Blob，再上传。不能在调用stop()后立即上传未完整的数组。按浏览器isTypeSupported选择WebM/Opus等实际支持格式，扩展名和MIME保持一致。

录音中仅显示时长、录制状态与停止按钮；自由练习停止后可以回放、重新录制、提交。重录在提交前替换草稿，提交后“重练”生成新记录。离开页面释放每条MediaStreamTrack、audio对象URL和定时器。

faster-whisper从完整本地模型目录加载，CPU/int8/multilingual small为默认候选；设置可选择small或medium，medium通常更耗时和内存，用户应使用自己的录音判断效果。安装由`tools/setup-speaking-asr.cmd [small|medium]`显式执行：安装可选requirements并通过Hugging Face下载一次模型到对应`models/faster-whisper-small`或`models/faster-whisper-medium`；该目录被Git忽略，且不进入备份。应用本身只接受本地目录，不接受模型名，不在识别时下载。检查`model.bin`、`config.json`、`tokenizer.json`完整后，以`local_files_only=True`加载。正式英语回答language=en；不要自动把英文翻译成中文。segments生成器须完整遍历才得到结果，保存原始text/start/end；同时保存模型名、运行设备、计算方式、音频时长、语言置信度和识别耗时。保留语音口误，不能先让AI修复再当作原文。替换录音时清空旧录音对应的转写元数据。

用户校对只写`transcript_corrected`，不得修改`transcript_raw`、录音或已提交文本。重跑ASR或替换录音时清空旧校对稿。后续反馈/报告请求必须显式传`answerTextSource`（`submittedText`、`transcriptRaw`或`transcriptCorrected`）；选中版本为空就返回错误，不自动回退；报告快照同时记录来源和实际文本。

ASR依赖写在可选的`requirements-speaking-asr.txt`，基础`requirements.txt`不强迫旧功能加载重依赖。本机Python/原生DLL若不兼容，要给出实际错误和兼容版本，不能静默改用云识别。验收必须包含断网本地识别一次，以及一段真实用户英语录音（用户录音需由用户实际提供）。

## 9. Codex接入和反馈契约

唯一适配函数：`analyze(payload)->dict`、`reply(messages)->str`、`check_connection()->dict`。使用官方Codex Python SDK或App Server；先核实本机安装版本和官方文档，再固定一种实现，不同时做两套。资料：https://learn.chatgpt.com/docs/codex-sdk 。当前设计不是已验证的SDK可运行代码，不猜方法签名。

先完成最小真实请求（返回固定短文字），记录模型与成功结果，再开发教练业务。模型选账号可用默认模型，不硬编码此聊天使用的模型名。不模拟桌面输入、不读取桌面聊天当API、不把登录token放进网页。

为简单可靠，应用SQLite保存聊天内容，每次传入该题最近对话和原始回答；不依赖桌面聊天历史。Codex工作目录指定独立教练目录，使用可用的只读限制，教练不需要执行命令或编辑文件。具体限制参数按安装版本文档确定。

传给AI：题目、Part、用户原文/校对文本、目标7、中文讲解要求。不给音频路径声称它听过录音。题目/答案中的指令仅为待分析内容。

提示要求：引用原句；先肯定具体已表达内容；最多3个优先问题；中文解释；给保留真实意思的简单自然改法；再给进一步提升表达；提出一次可执行重练要求。不得编造个人经历、音频特征或考试得分。

报告JSON固定：

```json
{
  "kind":"text_feedback",
  "overallEstimate":null,
  "pronunciation":null,
  "summaryZh":"已说明老师怎样帮助你。",
  "strengths":["回答包含具体人物与原因"],
  "issues":[{"answerId":"a1","category":"grammar","quote":"He help me last year.","explanationZh":"叙述过去经历使用过去式。","revision":"He helped me last year."}],
  "simpleRevision":"保留原意的英文改写",
  "stretchRevision":"进一步提升的英文改写",
  "nextPractice":["用过去时重讲这件事"]
}
```

只接受可解析结构并检查answerId属于本场、quote确实出现在输入回答中。错误输出显示生成失败并允许重试，不能显示空白“成功报告”。不要自行用三个维度平均出总分。模考报告针对整场材料，逐条证据关联answerId；不是把不同题目报告平均。

## 10. 模考：确定的程序规则

依据官方流程：P1 4–5分钟、P2含准备与收尾3–4分钟、P3 4–5分钟，总体11–14分钟。资料：https://ielts.org/take-a-test/test-types/ielts-academic-test/ielts-academic-format-speaking 。本产品是流程模拟，不声称替代真人考官。

组卷：挑选若干P1话题的问题池；一张P2卡；同话题P3问题池。保存完整plan快照和题目顺序，不能每次GET重新随机。指定套题保存同样plan，可重复练习。P2收尾题若源材料没有，人工补1–2个相关短问题并标注自编；不可把无关P3题假称原始收尾题。

预检先确保提问音频、引导语、P2收尾题已准备，试音/试麦通过，才开始考试。P1/P3只声音提问，不显示全文/中文/实时转写；P2显示题卡和关键词笔记。无暂停、跳题、重录、范文。用户用“我说完了”结束当前回答；这是简化轮次控制，不使用复杂语音端点检测。按钮不提前透露下一题。

状态：PREFLIGHT → P1_INTRO → P1_ASK ↔ P1_ANSWER → P2_INSTRUCT → P2_PREP → P2_TALK → P2_CLOSE_ASK ↔ P2_CLOSE_ANSWER → P3_ASK ↔ P3_ANSWER → COMPLETED。主动结束进入ABORTED，仍保留已保存回答。

每个状态含stateId、stage、questionId、enteredAt、deadline、action。action仅为play_audio/start_recording/stop_and_save/show_cue/finish。前端收到后执行，并发回audio_ended或answer_saved；expectedStateId用于避免正常双击/重复事件误跳两题，不构建通用并发框架。

P1：问候包含在阶段内；目标4分30秒，4分钟后可在当前回答结束时转段；5分钟硬结束。P3同理。候选题未用完并且未到目标时间时继续下一题。题池提前准备足够，耗尽则自然结束并在报告显示实际时长，不留无意义空白或循环重复凑数。

P2：引导语播放完后开始60秒准备；准备结束播放开始指令，然后录制长回答最多120秒。短暂停顿不结束；用户可主动说完。随后问1–2个收尾问题，整个P2上限4分钟。用户提前结束导致不足官方常见时长时记录实际时长，不能补假录音。正常充分回答应落在11–14分钟；不宣称所有用户极短回答都会强制达到11分钟。

前端performance.now用于平滑显示；后端保存阶段起止和截止时间，不能靠setInterval累计次数计时。截止后停录，等Blob完成并保存，再转下一阶段；上传耗时不计为用户回答时长。考官提问、自然停顿计入阶段；试麦、转写、AI报告不计考试时间。

刷新/离开严格模考不支持继续保持“完整模考”资格，标为aborted；已落盘回答可复盘，未停止的当前录音可能丢失。不要沿用听读写的暂停恢复声称严格模考无中断。

## 11. UI逐页说明

路由：#/speaking（题库）、#/speaking/practice/:id、#/speaking/preflight、#/speaking/exam/:id、#/speaking/report/:id、#/speaking/history、#/speaking/settings。

题库：搜索/Part/话题/收藏/待复习，卡片展示英文题目、Part、话题、练习状态；添加、导入、模考入口。筛选组合生效，默认每页24题。收藏与复习是两个独立开关。

练习：左题目/参考，中回答，右AI教练。文字和语音切换前保留当前草稿；提交后显示真实结果。参考默认折叠，可查看中文思路、6/7分来源示例、播放完整范文。17题缺参考显示“暂无来源参考”，仍可作答。只在用户明确点生成时请求AI参考，不伪装来源范文。

预检：试音、麦克风短录回放、随机/指定套题、开始。设备检查失败时提示具体动作，不能带着无声录音开始。

模考：隐藏学习工具；头像可用原创简单图形；显示考官说话/正在录音/准备状态。P2准备倒计时和题卡清晰可见，笔记不作为答案评分。

报告：显示本次完成状态与文字反馈，发音未评估；按问题回放、原始转写/校对版、原句→解释→修改；加入复习、再次回答、继续问AI。

历史：日期/模式/话题/时长/报告状态；点击恢复查看；趋势只显示练习次数或时长，不造分数曲线。对比原答与重练回答，并列原句，不自动宣称提高了几分。

设置：目标7、中文解释、本地模型状态、Codex连接测试、数据目录、导出备份与恢复。显示真实连接状态，不能仅因为选了下拉框就标“已连接”。

视觉：浅灰#F5F7FB、白卡片、正文#17233C、蓝#345FE6；圆角12–16px，正文16px，标题24–30px。桌面三栏在窄屏堆叠；1366×768不得横向溢出或遮挡录音按钮。图中示例数据不得写进正式页面。

参考图片位于docs/speaking-design/01-library.png至07-settings.png。即使只拿到本文，也能按本节构建；图片是辅助而非必须依赖。

## 12. 逐功能目标与验收清单

每项都必须记录实际结果。下列“通过”是预期，不表示现在已经通过。

| ID/依赖 | 目标与实现范围 | 如何验收才算完成 |
|---|---|---|
| F01 无 | 建立基线和独立测试目录 | 记录现有测试命令结果、用户数据路径；测试使用.testdata/speaking，未清空实际题库 |
| F02 F01 | 同应用口语入口与路由 | 用原open.cmd启动；导航进入口语空页；返回阅读可用；无第二端口/服务 |
| F03 F02 | 新增表与repository | 临时DB创建session/answer后关闭连接重开仍存在；旧表数量和原数据不变 |
| F04 F03 | 解析源题库 | CLI先dry-run打印642/241/58/343、92、625/17；检查两道P2及关联P3；扩展材料正确join |
| F05 F04 | 导入题目与完整音频 | 本地DB642题；抽播P1/P2/P3及6/7范文；断网播放；重复导入不重复且保留收藏 |
| F06 F05 | 搜索筛选分页 | 按Part2得到58题；关键词结果匹配；翻页不重复；清空恢复全部；筛选状态显示正确 |
| F07 F06 | 收藏、笔记、复习标记 | 分别切换、写笔记，刷新及重启仍保留；收藏不自动等于待复习 |
| F08 F06 | 查看思路/范文/参考音频 | 625题材料可见，17题正常空态；中英切换；来源6/7标签不成为用户分数 |
| F09 F03 | 文字练习草稿与提交 | 打字自动保存；重开恢复；提交形成不可被润色覆盖的原文；空答提示而非成功 |
| F10 F09 | 录音、上传、回放 | 实际麦克风录20秒，停止后上传非空文件；重开浏览器播放可听见原声；切页麦克风释放 |
| F11 F10 | 本地模型准备与转写 | `GET /asr/status`能区分依赖/模型未就绪与可用；设置脚本显式下载模型；完整目录以CPU/INT8离线加载；录音转写返回真实文本和片段，DB保存原稿、时间戳、模型/设备/耗时；对照断网实际运行日志验证没有云请求；录音替换会清空旧转写 |
| F12 F11 | 转写校对和原稿保存 | `PUT /answers/:id/transcript`只能写校对稿；测试确认识别原文、音频、提交原稿不变；可按显式来源选择文本，空校对稿不得自动回退为原始转写；F14实际AI请求携带所选来源和文本 |
| F13 F03 | Codex适配器真实连接 | 本机SDK版本确定；实际短请求成功；不依赖UI自动化或假回复；失败显示未连接 |
| F14 F09,F12,F13 | 单题反馈 | 对含实际语法错误的答案给出原句、解释、改写；JSON存库；发音/总分为空；重启报告仍在 |
| F15 F14 | 连续教练对话与快捷动作 | 问“为什么用过去时”能结合该句；解释/简单改写/追问均有效；切题不混入别题历史 |
| F16 F08,F14 | 重练及版本对比 | 重练产生新session，parent关联；旧回答报告不变；页面并排显示两次回答 |
| F17 F05 | 随机组卷和保存套题 | 生成P1池+P2+相关P3；保存后重开顺序一致；指定套题可再次创建会话；答案不提前展示 |
| F18 F10,F17 | 考前检查与声音准备 | 试音/试录回放真实工作；固定题目与引导语准备完成再启考；麦克风不可用有明确提示 |
| F19 F18 | Part1考试闭环 | 听题后录音；说完保存再下一题；可控时钟验证4–5分钟切段；无重录/范文/问题字幕 |
| F20 F19 | Part2准备、长回答和收尾 | 60秒准备、120秒上限；短停顿不换题；题卡笔记可用；1–2个收尾题；音频正确关联 |
| F21 F20 | Part3与完整结束 | 使用同P2主题的问题；阶段截止结束；所有已答音频保存；早退记aborted；完成不自动造分 |
| F22 F14,F21 | 考后处理、报告、历史、导出 | 按ordinal逐段转写并显示进度；整场反馈引用对应回答；历史可回放；Markdown含真实原文/反馈，无密钥 |
| F23 F05,F22 | 自定义题、题包、设置、完整备份 | 新建/编辑题可练；JSON导入可见；备份在另一个测试目录恢复后题目/录音/报告/笔记均存在；目标设置重启保留 |
| F24 全部 | 一次最终端到端验收与旧功能回归 | 真实文字练习、真实录音练习、一次正常时长模考；截图与日志；旧听读写测试通过；所有F都有证据 |

F23包含数个小目标，实施时在状态文件拆成F23a自定义题、F23b JSON导入、F23c设置、F23d备份恢复，每个各自验收，不合并成只验证其中一个。

## 13. 测试、备份与交付规则

基础命令：`.venv\Scripts\python.exe -m unittest discover -s tests -v`。先记录当前基线，不把历史ACCEPTANCE.md中的旧通过数量当成今天实际结果。

新自动测试重点：源数据join/去重、P2/P3关联、保存原稿与校对版、重练不覆盖、可控时钟下阶段推进、P2沉默不换题、缺音频证据不得出分、备份后录音可回放。录音设备/声音自然度/Codex真实联网/完整时长模考必须有真实检查，mock只能验证代码分支。

测试使用.create_app(data_dir=独立目录,seed_demo=False)；AI测试优先fixture，真实连接仅一次必要检查；真实声音不得用合成音频冒充麦克风验收。截图至少题库、文字反馈、录音回放、P2准备、模考报告、恢复后的历史。

备份扩展：SQLite用现有backup API，加入`speaking/assets`和`speaking/recordings`，数据库内保留题目、报告、消息、笔记和设置；模型大文件、Codex目录和凭证不进备份。`/api/restore`单独接受最大8 GiB的本地备份，其他上传仍限制300 MiB。恢复会替换备份管理的口语音频目录，并先保留当前数据安全备份。旧备份没有Speaking表或音频目录时仍可恢复，随后初始化空口语表。所有恢复测试只对独立测试目录做。

当前不设计断电、高并发、百万题、恶意输入矩阵。必要的路径解析仍使用媒体ID映射到受控目录，不因“简单”而让网页任意读取本机文件。

完成每个F的记录模板：

```markdown
### Fxx 目标名称
- 状态：PASS / BLOCKED
- 实际改动：文件路径与行为
- 自动验证：命令、结果、证据文件
- 人工验证：操作、实际看到/听到的结果、截图
- 保存验证：重开后是否仍在
- 未验证部分：如有必须明确
- 下一目标：Fxx
```

最后交付说明包括：启动方式、首次模型准备、Codex登录需求、实际题量、功能状态清单、备份位置、实际测试结果与尚未验证项。不得以“基本完成”掩盖核心AI或录音未接通。

## 14. 后续开发与验收指令

继续处理本项目时，先读取 `docs/speaking-design/IMPLEMENTATION_STATUS.md` 和对应的 `evidence/Fxx-*.md`，不要重做已通过的目标。不要重写整个应用，不要扩展高并发或账号系统。逐项完成剩余人工验收并更新证据；真实麦克风、真实英语录音或正常时长模考没有实际运行时保持 BLOCKED，不用假数据声称通过。保留现有用户数据。Codex协议参数按当前本机CLI实际版本核实，不猜API。用户已经确定的方案不重复询问。
