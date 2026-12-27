# IELTS Local Speaking Implementation Status

Implementation is tracked against `SPEAKING_IMPLEMENTATION_SPEC.md`.

用户需要亲自完成的浏览器/麦克风验收步骤见 `MANUAL_ACCEPTANCE_CHECKLIST.md`。

| ID | Status | Acceptance evidence |
|---|---|---|
| F01 | PASS | `evidence/F01-baseline.md` |
| F02 | PASS | `evidence/F02-ui-check.md` |
| F03 | PASS | `evidence/F03-database-check.md` |
| F04 | PASS | `evidence/F04-dry-run.md`, `evidence/F04-dry-run.json` |
| F05 | PASS | `evidence/F05-import.md`, `evidence/F05-import.json` |
| F06 | PASS | `evidence/F06-library-check.md` — 修复展开个人笔记导致同一行另一张题卡被拉高的问题，CSS网格行内卡片各自按内容定高。 |
| F07 | PASS | `evidence/F07-preferences-check.md` — 笔记/收藏/复习标记持久化通过；隔离浏览器中展开笔记后，右侧题卡高度和操作区位置保持不变。 |
| F08 | PASS | `evidence/F08-reference-check.md` |
| F09 | PASS | `evidence/F09-text-practice-check.md` |
| F10 | BLOCKED | `evidence/F10-recording.md` — 用户确认录音正常，截图显示10秒录音已保存；仍待重开后可听回放和离开页面后的麦克风释放验证。 |
| F11 | BLOCKED | `evidence/F11-local-asr.md` — 1.5.2服务ASR ready，Small和Medium均已安装；合成静音离线加载通过；用户反馈识别率偏低，仍待用同一段真实英语录音对比 Small/Medium。 |
| F12 | PASS | `evidence/F12-transcript-correction.md` — 校对稿独立保存；反馈API对选择的来源和原文进行了隔离验证，UI要求用户明确选择。 |
| F13 | PASS | `evidence/F13-codex-adapter.md` — 本机CLI生成的协议schema已核验，真实Codex App Server固定短请求返回成功；无题目/回答数据发送。 |
| F14 | PASS | `evidence/F14-single-answer-feedback.md` — 真实Codex单题结构化反馈返回201，报告与输入原文保存并在重开后恢复；只使用隔离语法测试句。 |
| F15 | PASS | `evidence/F15-coach-chat.md` — Codex真实中文追问成功返回，用户/助手消息均写入SQLite并在重开后恢复；使用隔离测试回答。 |
| F16 | PASS | `evidence/F16-retry-comparison.md` — 新建子会话、父子关联、原报告不变、重开后并排对比通过隔离测试与浏览器页面检查。 |
| F17 | PASS | `evidence/F17-mock-sets.md` |
| F18 | BLOCKED | `evidence/F18-preflight.md` — 隔离 API 与页面门控通过；当前内嵌浏览器未提供本机英语语音，麦克风短录/回放尚未由用户实际操作。 |
| F19 | BLOCKED | `evidence/F19-part-one-mock.md` — P1 状态机、计时和隔离音频提交通过；真实设备实录依赖 F18。 |
| F20 | PASS | `evidence/F20-part-two-mock.md` — 60 秒准备、120 秒独白上限、题卡本地笔记、1–2 个收尾问答与本地音频关联通过隔离验收。 |
| F21 | PASS | `evidence/F21-part-three-and-completion.md` — P3同话题提问、目标/硬截止、全答保存、completed与aborted区分及无自动造分均通过隔离验收。 |
| F22 | BLOCKED | `evidence/F22-post-exam-review.md` — 历史、逐题转写流程、文本快照和导出通过隔离测试；真实Codex整场报告已通过合成三Part转写验收；真实录音逐题转写与报告引用待补验。 |
| F23a | PASS | `evidence/F23a-custom-questions.md` |
| F23b | PASS | `evidence/F23b-json-import.md` |
| F23c | PASS | `evidence/F23c-speaking-settings.md` — Small/Medium设置在隔离SQLite中保存并重开后保留，Medium状态指向本地可用模型。 |
| F23d | PASS | `evidence/F23d-speaking-backup-restore.md` |
| F24 | BLOCKED | `evidence/F24-final-regression.md` — 97项回归、16个JS语法检查、Python compileall通过；1.5.2已启动且ASR ready；真实英语转写质量、完整麦克风流程和正常时长模考待人工验收。 |

Only one item may be `DOING`. A `PASS` requires recorded actual evidence, including real-device checks when the specification requires them. Blocked environment or integration work is reported as `BLOCKED` with the observed reason.
