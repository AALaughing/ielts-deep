# F14 — 单题反馈

状态：**PASS（真实Codex单题反馈已通过隔离端到端验收）**。

## 已实现

- 提交单题回答后，练习页显示明确的文本来源下拉框；没有选择时“生成单题反馈”按钮禁用。
- API 要求 `answerId` 和 `answerTextSource`；校验答案属于该会话并且已提交。选择版本不存在或为空时，不启动Codex。
- Codex提示包含Part、题目、选定文本来源、用户目标分7和讲解语言；题目与回答被包装为JSON数据。提示要求先肯定具体表达、最多三个优先改进、解释原句、简单自然改写、目标分表达和一项可执行重练任务。
- 返回内容必须符合JSON契约；报告不生成分数或发音判断。结构不符合要求时不保存报告。
- 报告连同来源标签、所选原文、题目、目标分、讲解语言和模型名保存到SQLite；重开会话能读取最新报告。
- App Server `thread/start` 支持选择模型，设置中的Codex模型名作为该字段传递；留空时沿用Codex默认模型。[官方App Server文档](https://learn.chatgpt.com/docs/app-server)给出`thread/start.params.model`并说明可用`model/list`确认模型。

## 验收

- 最终口语测试集69项全部通过（见F24）；其中覆盖来源选择、空版本拒绝、来源和文本传入adapter、错误JSON拒绝、分数/发音值拒绝、报告保存和重开。
- 页面检查确认选择“ASR人工校对稿”后反馈按钮启用。随后按下方记录在隔离数据库中实际生成反馈；没有向Codex发送录音或个人回答。
- 真实运行验收：在隔离数据库中提交带明确语法错误的测试回答`I like play football because it make me happy.`，调用单题报告API得到`201`；Codex返回2条具体改进建议，结构校验接受，`estimatedBand`和`pronunciation`均为`null`。重开会话后报告及报告输入快照中的原文保持一致。只发送该合成测试句，没有发送用户录音或个人回答。
- 真实验收环境：调用本机Codex App Server默认模型；当前会话设置保存的模型标签为`Codex App Server default`。
- 限制：这证明当前账号、本地适配器、单题提示/结构校验与SQLite保存闭环可运行，不等同于评价用户真实口语；ASR真实英语录音仍由F11验收。
