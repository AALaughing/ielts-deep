# F11 — 本地语音识别

状态：**BLOCKED（本地运行链路通过；真实英语录音和断网验收待人工完成）**。

## 已实现

- `GET /api/speaking/asr/status` 检查 faster-whisper 依赖、原生运行时和本地模型文件；未就绪时返回明确原因，练习页禁用转写操作。
- `POST /api/speaking/answers/:id/transcribe` 只处理已保存的本地录音和本地模型目录；固定 CPU / INT8、英语识别、`local_files_only=True`，关闭在线回退。
- 完整遍历转写片段，并将原始识别文字、片段时间戳、模型、设备、计算方式、语言概率、录音时长和耗时保存到 SQLite。原回答草稿不被覆盖；替换录音会清除旧转写；已提交回答按练习/模考规则锁定。
- `tools/setup-speaking-asr.cmd [small|medium]` 显式安装可选依赖和所选多语言模型。设置可选Small或Medium；Medium为更高准确度候选，代价是更多内存和更长推理时间，需由用户用自己的录音比较。启动和识别请求不会触发模型下载；模型目录不进入版本控制或普通备份。
- 练习页提供转写原文查看和复制到独立草稿的操作，不自动润色。

## 实际运行验收（2026-11-16）

- 使用可用的 `E:\anaconda3\envs\car\python.exe` 环境安装 faster-whisper `1.2.1`、CTranslate2 `4.9.0`、PyAV `17.1.0`；small 模型位于 `models/faster-whisper-small`。恢复 Torch 要求的 `sympy==1.13.1` 后，`pip check` 无依赖冲突，Torch `2.5.1` 和 faster-whisper 均可导入。
- 模型状态 API 返回 `ready=true`、`device=cpu`、`computeType=int8`。直接离线加载模型并处理 1.5 秒静音 WAV 成功。
- 使用单独 `.testdata/speaking/asr-live-route-*` 数据库和 2 秒静音 WAV 实际调用转写 API：HTTP `200`，模型 `faster-whisper-small`，CPU/INT8，耗时约 `0.923s`；原始文本为空、片段为空符合静音输入。重新打开 SQLite 后模型、语言、设备、时长和耗时元数据一致。测试数据请求结束后清理，没有读取或改动正式用户录音。
- 用户截图对应的活动 `1.5.0` 服务虽能保存10秒录音，但 `/api/speaking/asr/status` 返回 `dependency_missing`，因为服务进程使用的Python没有加载ASR包。启动脚本已修正；清除 `IELTS_PYTHON` 后用 `start.cmd` 启动 `1.5.1` 隔离服务，状态API实际返回 `ready=true`、faster-whisper `1.2.1`、CPU/INT8。用户已保存录音尚未在新版服务上转写。
- 用户于2026-11-16反馈录音正常，但本地转写识别率还差一点。为了继续在本机处理，设置新增Small/Medium模型选择与Medium安装命令；没有自动读取或转写正式录音，也没有声称准确率已改善。Medium是否对该用户的麦克风和口音更合适，仍需同一段真实录音对比确认。
- 随后通过修复后的 `open.cmd` 启动当前应用于 `http://127.0.0.1:8787`；真实服务健康版本为 `1.5.1`，ASR状态返回 `ready=true`。没有读取用户录音或转写内容。
- 2026-11-16新增 `1.5.2`：设置支持Small/Medium，本地安装脚本可选择下载档位。Medium已下载到 `models/faster-whisper-medium`；用2秒合成静音WAV调用本地 `transcribe_local`，CPU/INT8加载与推理成功，返回空文本且耗时约3.009秒。此合成输入只验模型可加载，不代表英语识别准确率；调用通过本地模型路径和 `local_files_only=True`，识别过程不请求云服务。
- 确认旧 `1.5.1` 服务后已重启同一端口 `8787` 为 `1.5.2`；健康接口返回 `1.5.2`，ASR状态返回 `ready=true`、当前Small、CPU/INT8。未改动用户的模型档位设置。
- `python -m unittest discover -s tests -p "test_speaking*.py" -q`、全部 JavaScript 语法检查及 Python 编译检查均通过；最终数量记录于 F24。

## 未完成验收

- 静音输入只证明模型加载、离线推理、API、持久化和重开链路；它不证明英语语音识别质量。规范要求用用户真实英语录音获得可核对文字和片段，并对照断网运行日志确认没有云请求。用户已指出识别率仍稍低；Medium现已安装，但还没有用同一段真实英语录音比较Small/Medium，故 F11 保持 BLOCKED。
- 本工作区自带 `.venv` 的 Python 3.13 环境无法导入 `_ctypes`；启动与安装脚本现在会优先使用本机已验证的解释器，也允许用 `IELTS_PYTHON` 覆盖。现有运行环境路径为 `E:\anaconda3\envs\car\python.exe`。

## 参考

- [faster-whisper 官方仓库](https://github.com/SYSTRAN/faster-whisper)：CPU INT8、Python 支持范围和转写片段生成器说明。
- [WhisperModel 官方源码](https://raw.githubusercontent.com/SYSTRAN/faster-whisper/master/faster_whisper/transcribe.py)：本地模型路径及 `local_files_only` 参数。
- [官方模型下载实现](https://raw.githubusercontent.com/SYSTRAN/faster-whisper/master/faster_whisper/utils.py)：模型仅由显式安装步骤下载。
