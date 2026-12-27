# F20 验收记录：Part 2 准备、独白和收尾

- 状态：PASS（状态/API/持久化隔离验收通过；整场真实设备验收留到 F24）
- 日期：2026-11-16
- 实际改动：`speaking/engine.py` 接入 60 秒准备、考官开始提示、最长 120 秒独白、1–2 个同话题简短收尾问题；`speaking/routes.py` 拒绝提前结束准备，并拒绝超过两分钟上限的长回答录音；`speaking/schema.sql` 与 `db.py` 为回答增加本地 `prep_notes` 字段及旧数据库迁移；`speaking/repository.py` 和 `speaking/routes.py` 只允许在对应 Part 2 准备状态保存笔记；`static/js/speaking/exam.js` 展示题卡和要点、倒计时、自动保存笔记、录音和结束问题；`static/style.css` 补充题卡与笔记布局。
- 自动验证：注入时钟验证准备不足 60 秒时无法进入独白、独白时间为 120 秒、两个收尾问题逐题推进且回答归属正确；隔离 API 验证准备笔记在本机数据库中保存、独白页进入前保存完毕、过了准备阶段后笔记不可修改、超过录音上限不提交、完成收尾后进入 Part 3 边界状态。
- 验证命令：`E:\anaconda3\envs\car\python.exe -m unittest discover -s tests -p "test_speaking*.py" -v`（当前共 60 项通过）；`py_compile` 检查本目标 Python 模块通过；`node --check` 检查 `static/js/speaking/exam.js`、`static/js/app.js` 和 `static/js/speaking/*.js` 通过。
- 保存验证：笔记写入本地 SQLite，读取会话时与对应 P2 独白 answer 一并返回；录音仍独立保存并关联该 answer。
- 未验证部分：本目标的时钟和 API 使用隔离数据；尚未在 F18 设备门槛未满足的真实模考中录制 Part 2。完整麦克风和考官语音设备验收在 F24 汇总。
- 下一目标：F21 Part 3 与整场结束。
