# 参考网站研究与证据

研究日期：2026-11-15。截图去重后为 **6 个网站**，IELTS-Bank 出现两次。研究覆盖公开可访问的口语功能页、练习页、说明和报告示例，不涵盖无法进入的会员后台。页面陈述不等于评分效果已经验证。没有提交个人录音、登录或购买服务。

浏览器视觉预览两次超时，未完成原站截图比对。TryIELTS 直接读取返回 403；IELTSpeaking 部分页面返回 502，使用搜索索引中的该站公开内容核实。其会员体验、颜色字体和动态行为标为未实测。UI 稿借鉴公开的信息组织和交互结构，属于原创提案，不声称像素级复刻。

| 网站 | 公开可核实的口语功能 | 工作流程与评分 | 可借鉴的设计 |
|---|---|---|---|
| SpeakingIELTS | 全套/分 Part 模拟、随机题、每日题、朗读、本地录音回放、历史、笔记、离线入口、参考资源、自评 | 开始→听题→计时回答→回放自评；明确不预测 Band；练习可暂停、重复问题 | 免登录、一键开始、本地录音、每日练习 |
| IELTS-Bank | 话题标签、Part 分类、关联 Part 3、Cue Card、收尾问题、准备计时、录音、范文、AI 反馈、会员实时考官 | 普通录音转写评分覆盖三个维度，不评发音；实时考官页介绍动态追问 | 题库组织、P2/P3 关联、题目和录音放在同页 |
| TryIELTS | 分 Part/整套、话题选择/随机、麦克风试录、四项反馈、逐词发音、优缺点、范文、账号结果保存 | 选题→试麦→逐题录音→反馈；逐词发音为网站宣称，算法和误差未验证 | 试麦、原句定位、练完再看范文 |
| IELTSBeacon | 成套试卷、来源分类、三个 Part、视频考官布局、题目显隐、笔记、答案保存进度、AI 评价入口 | 听完提问才开始回答；公开样例包含 P2 准备一分钟/回答最多两分钟；P1/P3 单题时长为建议 | 套题卡片、阶段进度、考官与题卡布局 |
| ParrotTalk | 三段连练、逐题录音、重录、P2 倒计时、四项报告、逐题转写、历史仪表板 | 答完申请反馈；介绍音频评分；成绩和转写保存在浏览器，音频经服务器处理后丢弃 | 简短启动流程、反馈证据、逐题复盘、本地历史 |
| IELTSpeaking | 免费话题/范文/录音回放、报告示例、6到7表达对照、Pro实时模考、进步曲线、薄弱项练习 | 网页模考需 Apple 登录和 Pro；免费回放无 AI 分；网站明确未公布自身评分的人类对照验证研究 | 报告→选择问题→重练→趋势的循环 |

## 不能照搬为“官方规则”的功能

网站中的单题30秒目标、固定9题或11题、随时暂停、重录、跳过准备时间，都属于产品安排。严格模考按官方分段时长和提问机制运行，不把网站便利功能混进正式模拟。

官方口语是与考官交流，并不存在统一的“官方网页答题界面”。可以还原流程与计时、声音问答和题卡形式，不能宣称 AI 网站等同于正式考试或真人考官评定。

## 来源

- [SpeakingIELTS 首页](https://www.speakingielts.com/)
- [SpeakingIELTS 完整模拟](https://www.speakingielts.com/practice/full-mock)
- [IELTS-Bank 题库与评分说明](https://www.ielts-bank.com/speakingquestion)
- [IELTS-Bank Part 2 详情示例](https://www.ielts-bank.com/speakingquestion/ielts-speaking-cue-card-describe-a-book-that-influenced-you-x8ksyp)
- [IELTS-Bank 实时考官](https://www.ielts-bank.com/speaking-examiner)
- [TryIELTS 功能介绍（索引核实）](https://tryielts.com/landing/ielts-speaking.html)
- [IELTSBeacon 套题列表](https://ieltsbeacon.com/ielts-practice-tests/speaking/)
- [IELTSBeacon 练习页](https://ieltsbeacon.com/ielts-practice-tests/academic/cambridge-ielts-21-academic-practice-test-1/speaking/)
- [ParrotTalk 模考机制与保存说明](https://www.parrottalk.app/ielts-speaking-mock-test-ai-feedback.html)
- [IELTSpeaking 首页（索引核实）](https://www.ieltspeaking.org/)
- [IELTSpeaking 评分准确性说明（索引核实）](https://www.ieltspeaking.org/guides/ai-ielts-speaking-score-accuracy.html)
- [IELTS 官方口语流程](https://ielts.org/take-a-test/test-types/ielts-academic-test/ielts-academic-format-speaking)
- [IELTS 官方评分维度](https://ielts.org/cdn/ielts-guides/ielts-speaking-key-assessment-criteria.pdf)
- [Codex SDK](https://learn.chatgpt.com/docs/codex-sdk)
- [Codex App Server](https://learn.chatgpt.com/docs/app-server)
- [Codex 认证](https://learn.chatgpt.com/docs/auth)
- [OpenAI 音频能力概览](https://developers.openai.com/api/docs/guides/audio)

## 现有代码核实

后续检查确认：口语源数据在 `E:/雅思资料库/Aitingxie_QuestionBank/data/external/aitingxie/parsed/speaking.json` 及对应详情文件。92个话题，共642题（P1 241、P2 58、P3 343），625题带answer_ideas。现有转换器未导入Speaking，可直接从JSON新增转换，无需OCR。详情见 [本地方案v2](./local-plan-v2.md)。

本项目 app.py 使用 Flask/Waitress，Windows 数据目录为 user-data，数据库位于 user-data/db/app.sqlite3。前端为 templates/index.html 与 static/js。backup.py 当前备份数据库和 papers 目录，新增口语音频后必须扩展备份内容，否则仅保存数据库引用无法恢复录音。

本机找到 Codex CLI，版本为 0.167.0-alpha.4.1；未验证登录、额度和 SDK 实际调用。官方资料确认可编程接入；本机可用性需开发时做一次小规模调用验证，不能仅凭已安装作成功承诺。
