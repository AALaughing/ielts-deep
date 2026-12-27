# F12 — 转写校对与文本来源选择

状态：**PASS（实现与隔离验收）**。原始识别文本、人工校对文本、用户提交文本分别保存；反馈请求必须选择来源，选中的文本会原样送给反馈适配器并写入报告快照。

## 验收结果

- `PUT /api/speaking/answers/:id/transcript` 只更新 `transcript_corrected`；API 拒绝缺少原始转写和额外字段，支持清除校对版。
- 录音、`transcript_raw`、片段、提交原文和文字草稿在校对后仍保持原样。替换录音或重新转写时，旧校对稿会被清除。
- 反馈版本由 `answerTextSource` 明确选择：`submittedText`、`transcriptRaw` 或 `transcriptCorrected`。不存在隐式回退；选择空校对稿会在调用Codex前返回错误。
- `POST /api/speaking/sessions/:id/report` 将选中的来源标签和实际文本传给Codex适配器，并连同题目和目标分数保存为反馈输入快照。
- 浏览器校对界面可编辑和保存校对稿，显示“原始转写不会改变”；报告区要求选择版本，未选择时生成按钮保持禁用。
- 36项Speaking/ASR/Coach隔离测试通过；Python编译和Speaking JS语法检查通过。测试替身验证了 adapter 收到所选版本和文本；本次没有运行真实Codex。

## 相关实现

- `speaking/repository.py`：独立选择、保存校对稿、持久化报告和来源快照。
- `speaking/routes.py`：校对接口和单题报告接口。
- `speaking/coach.py`：只将选中的答案版本放进教练输入；对题目/答案按数据处理并验证反馈结构。
- `static/js/speaking/practice.js`：校对输入、保存、来源选择和报告视图。

F14 的真实模型生成验收仍受F13 Codex App Server本地运行阻塞；这不影响这里对“选择哪版、传了哪段文本、保存了什么”的隔离检查。
