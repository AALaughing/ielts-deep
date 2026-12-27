# F10 验收记录：录音、上传、回放

- 状态：BLOCKED（用户确认录音操作正常；仍缺规范要求的完整回放/释放验证）
- 更新：2026-11-16
- 实际改动：
  - `static/js/speaking/practice.js`：使用 `getUserMedia` 与 `MediaRecorder`；停止事件收齐音频片段后生成 Blob；支持试听、重录、上传和已保存录音回放；切页清理录音流、对象 URL 和计时器。
  - `static/js/api.js`：增加 multipart 文件上传方法。
  - `speaking/routes.py`、`speaking/repository.py`：本机落盘、数据库保存相对路径和时长、媒体回放及 Range 请求；提交后禁止替换；会话 API 只返回本机 URL，不暴露绝对路径。
  - `static/js/app.js`、`static/js/ui.js`、`static/style.css`：切页清理钩子、练习页面语音控件样式。
- 自动验证：
  - 在独立 `.testdata/speaking/f10-api-*` Flask 测试目录执行上传/回放流程：上传 `201`、音频回放 `200 audio/webm`、Range 请求 `206`；时长和 `inputType=audio` 落库；会话详情没有 `audioPath`；替换旧录音、空文件/不支持类型/非法时长校验、提交后锁定均通过。
  - `.venv\\Scripts\\python.exe -m unittest discover -s tests -p test_speaking.py -v`：8项通过。
  - `node --check` 检查 `practice.js`、`library.js`、`app.js`、`api.js`：通过。
  - `.venv\\Scripts\\python.exe -m py_compile speaking/routes.py speaking/repository.py`：通过。
- 页面检查：隔离服务 `127.0.0.1:8789` 打开单题练习，切换到“语音录音”后可见“开始录音、停止录音、重新录制、上传并保存录音”控件。没有点击“开始录音”，没有请求麦克风权限。测试服务已停止，测试数据位于独立 `.testdata` 目录，不涉及正式用户数据。
- 用户现场截图补充（附件 `codex-clipboard-489f7c6e-8a7d-458d-8c99-9350848f7efd.png`）：练习页显示“录音已保存到本机 · 00:10”，并出现已载入的录音播放器。这证明用户已在页面完成并保存一段约10秒录音；截图本身不能证明声音实际可听。
- 用户于2026-11-16确认当前录音正常；尚未确认刷新/重开后是否可听到该录音，以及离开页面后麦克风是否释放。
- 未验证部分：规范要求约20秒真实英语录音、刷新/重开页面后实际听见录音，并离开页面确认麦克风释放。当前截图显示约10秒，且没有重开播放及流释放证据，因此F10仍为BLOCKED。
- 已知限制：若 Windows 上浏览器仍占用旧录音文件，替换操作保留新录音成功，并跳过旧文件删除；旧文件会成为未引用文件，不影响当前录音。
- 下一目标：F17 随机组卷与保存套题（依赖 F05，独立于麦克风验收）。
