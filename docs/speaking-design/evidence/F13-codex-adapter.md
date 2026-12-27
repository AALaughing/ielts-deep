# F13 验收记录：Codex 适配器

- 状态：PASS（当前安装的Codex CLI App Server真实短请求成功）
- 日期：2026-11-16
- 实际改动：
  - `speaking/codex_client.py`：调用本机 `codex app-server --stdio`；JSON-RPC 完成 `initialize`、`thread/start`、`turn/start`，读取最终 agent message；使用默认模型，不硬编码模型名。
  - 每轮指定独立 `DATA_DIR/speaking/coach` 工作目录、`approvalPolicy=never` 和 `readOnly` sandbox，仅读该教练目录。
  - `speaking/routes.py`：新增 `POST /api/speaking/connections/check`，返回连接实际状态；检查提示只含固定校验字符串，不含练习答案。
- 官方接口依据：按OpenAI Developers的Codex App Server说明使用stdio JSON-RPC、`initialize`、`thread/start`、`turn/start`并等待`turn/completed`；其文档指出应用需使用获授权的ChatGPT OAuth访问方式。[官方App Server说明](https://developers.openai.com/siwc/token-sharing-open-source/codex-app-server)。
- 本机协议核验：本机CLI为`codex-cli 0.167.0-alpha.4.1`。用已安装CLI生成的v2 JSON Schema核实`InitializeCapabilities.experimentalApi`、`thread/start.environments`、`turn/start.sandboxPolicy`等字段；发现这些环境限制字段需要在initialize中声明experimentalApi后已按本机协议调整。协议形状隔离测试通过。
- 实际请求：通过本机账号运行一次`check_connection`，只发送固定短文本`Reply with exactly this text and nothing else: IELTS_LOCAL_CODEX_OK. Do not inspect files or use tools.`；返回`connected=True`、`Codex连接成功`。没有发送练习题、录音或用户回答。
- 安全配置：每次使用临时Codex线程；不持久化第二份Codex会话历史；关闭环境访问、设为只读并将工作目录限制到应用独立教练目录。项目只保存应用内的报告和对话，不读取Codex凭证。
- 未验证部分：F13仅证明真实短请求和本机认证可用；单题完整报告、连续对话和整场报告的真实业务请求分别由F14、F15、F22验收。
