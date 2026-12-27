# F16 验收记录：重练及版本对比

- 状态：**PASS（隔离数据与页面验收）**。
- 实际改动：`speaking/repository.py`、`speaking/routes.py`、`static/js/speaking/practice.js`、`static/style.css`。
- 已提交单题可创建新的 practice session；新会话 `parent_id` 指向上次会话，`retryOfAnswerId` 指向原答案，题目快照复制到新答案。
- 原答案与报告没有被改写。新回答草稿和提交原稿保存在子会话；两次文本在练习页面并排显示，上次报告摘要仍与旧答案一起显示。

## 验收

- 自动测试：`test_retry_creates_child_attempt_and_displays_original_vs_new_answer`、`test_retry_rejects_unsubmitted_or_wrong_session_answer` 通过。完整Speaking隔离测试组44项通过。
- 数据验证：新会话ID不同、父会话ID正确、子答案未提交时为空；提交并重开后左侧为旧回答、右侧为新回答；旧报告ID与内容保持不变。
- 页面检查：在隔离测试目录启动应用，练习页正确显示“两次回答对比”、原答文本及反馈摘要，并显示新的空白回答区。
- 临时数据只写入`.testdata/speaking/f16-ui-smoke`；检查后已删除隔离目录和临时脚本，8796端口监听已停止。
- 未验证部分：完整Codex生成依赖F13；F16本身不需要重新生成报告即可使用。

- 下一目标：F18 考前检查与声音准备。
