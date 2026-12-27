# F24 验收记录：最终回归与端到端条件

- 状态：**BLOCKED（代码回归和服务连接通过；真实麦克风流程、英语口语录音及正常时长模考待人工完成）**
- 日期：2026-11-16

## 自动回归

- 全量命令：`E:\anaconda3\envs\car\python.exe -m unittest discover -s tests -q`。
- 结果：97项通过，其中口语71项、既有听读写和核心功能26项。测试数据位于 `.testdata`，不使用正式用户题库、录音或考试记录。
- JavaScript：`static/js` 下16个文件全部通过 `node --check`。
- Python：`app.py`、`run.py`、`db.py`、`backup.py`、`exam.py`、`speaking`、`tools`、`tests` 下文件通过 `compileall`。
- ASR环境：faster-whisper `1.2.1`、CPU/INT8 Small与Medium模型均已就绪；`pip check` 无依赖冲突。Small已有静音模型推理、实际转写API `200` 及SQLite重开记录；Medium本轮以2秒合成静音WAV完成本地加载/推理（约3.009秒）。合成静音不能证明英语识别质量；用户反馈的真实口语识别率仍待比较。Torch版本要求的 `sympy==1.13.1` 已恢复。
- Codex：当前CLI真实固定短请求、单题反馈、教练追问和整场报告都已完成实际请求；内容限于固定健康检查文本和隔离的合成练习材料。报告、对话均经本地SQLite重开核对。
- 回归修复：`backup.py` 为当前Python 3.10 Flask上传流增加可seek适配，不将完整备份读入内存；Windows高亮Markdown导出格式统一为已有测试预期。
- 启动修复：截图中的 `8787` 旧进程曾返回健康状态 `1.4.0`，但 `/api/speaking/topics` 返回404；之后启动的 `1.5.0` 虽有该接口，却因运行在未安装ASR的Python环境而返回 `dependency_missing`。`1.5.1` 修复运行环境选择；本轮版本升至 `1.5.2`，`open.cmd` 检查版本和口语题库接口，`run.py` 不复用旧实例；`start.cmd`、`setup.cmd`、ASR安装脚本在本机未显式指定解释器时优先选择已验证的 `E:\anaconda3\envs\car\python.exe`。
- 1.5.2 实际启动：确认 `8787` 运行的是本项目的旧 `1.5.1` 服务后，停止该服务并以隐藏窗口启动 `1.5.2`；`/api/health` 返回 `1.5.2`，`/api/speaking/asr/status` 返回 `ready=true`、faster-whisper `1.2.1`、Small、CPU/INT8。Medium已本地安装，但没有修改用户设置，Small仍为默认。未读取用户录音内容。
- 静态资源缓存：HTML返回的CSS/JS URL带 `?v=1.5.2`；重启后的首页检查已确认本次样式和设置改动会取得新资源。
- 隔离UI验收：打开空白测试笔记后，左侧卡片高度增加，右侧卡片高度和按钮相对位置不变；在隔离设置页选择Medium、保存、刷新后仍显示Medium和本地 `ready` 状态。测试数据库与正式用户数据分离。
- 已知非阻断输出：两项既有核心测试仍有未关闭文件的 `ResourceWarning`，97项测试全部成功。

## 尚待人工验收

- F10/F18：用户在本机浏览器授权麦克风，录制约20秒英语回答，重开练习并实际听回放，离开页面后确认麦克风释放；之后完成考前题音、英语试音与短录回放。
- F11/F22：使用同一真实英语录音在Small和Medium下离线转写，核对识别文字、片段和时间戳，再用真实模考回答生成整场报告并检查原文引用、历史回放和导出。
- F19/F24：在设备预检通过后完成正常时长的三部分语音模考，检查中途保存、收尾、历史、回放和截图/日志。状态机与计时已有隔离验收，但不能以隔离录音替代本项。

## 当前启动环境

- 本工作区的 `.venv` Python 3.13 运行时无法导入 `_ctypes`。可用的 Python 3.10 环境是 `E:\anaconda3\envs\car\python.exe`，已安装项目依赖和本地ASR。`start.cmd`、`setup.cmd`、`tools/setup-speaking-asr.cmd` 会优先选用它，同时支持 `IELTS_PYTHON` 显式覆盖。
- 启动示例（PowerShell）：`$env:IELTS_PYTHON='E:\anaconda3\envs\car\python.exe'; .\start.cmd --port 8787`。
