# F15 验收记录：连续教练对话与快捷动作

- 状态：**PASS（真实Codex追问、回复及本地重开验收通过）**。
- 实际改动：`speaking/coach.py`、`speaking/codex_client.py`、`speaking/routes.py`、`speaking/repository.py`、`speaking/schema.sql`、`db.py`、`static/js/speaking/practice.js`、`static/style.css`。
- 用户可以在单题反馈下继续输入问题，或使用“解释这条建议”“简单改写”“像考官一样追问”三个快捷动作。对话写入本地SQLite，并按当前反馈报告隔离。
- 每轮只向教练传入报告快照指定的题目、已选答案版本、已保存反馈和该报告下最近12条消息。自由问题最多2,000字符；Codex答复为空或超过限制时不会写入半轮消息。
- 重新生成反馈会替换当前报告并清除旧报告专属对话，避免不同答案来源的历史串用。旧报告中的用户录音不会发送给Codex。

## 自动验收

- 命令：隔离执行 `test_speaking.py`、`test_speaking_asr.py`、`test_speaking_coach.py`；语法检查 `py_compile` 与 `node --check`。
- 结果：最终口语测试集69项全部通过（见F24）；覆盖来源快照、快捷动作映射、连续消息历史、重新打开后恢复、跨报告隔离、无报告/错误答案/过长消息拒绝及Codex失败不落半条消息。
- UI：在已提交答案的单题反馈区加入了历史气泡、自由提问框和三个快捷动作。

## 真实服务验收

- 复用F14隔离数据库中保存的单题报告，向真实Codex发送“Why is 'it make me happy' incorrect? Please explain simply in Chinese.”，聊天API返回`201`。回复用中文解释第三人称单数，并给出`It makes me happy.`改法；数据库保存用户问题和Codex回复，重新读取会话后两条消息仍存在且回复一致。消息仅关于隔离合成句，不包含个人回答。
- 当前真实Codex App Server使用临时线程；会话内容只保存在应用SQLite。

- 真实Codex连接和消息往返已通过；本项没有评价真实用户录音或发音。F16 重练及版本对比已通过，后续验收见F22。
