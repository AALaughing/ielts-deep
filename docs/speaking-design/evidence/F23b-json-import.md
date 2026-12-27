### F23b JSON 题包导入
- 状态：PASS
- 实际改动：新增 `speaking/question_pack.py` 校验与事务导入；新增 POST `/api/speaking/import`，支持 JSON 请求体和 multipart `.json` 文件，限制 2 MiB；题库页增加“导入 JSON 题包”和模板下载入口，支持粘贴 JSON 或选择本地文件；新增 `static/speaking-question-pack-template.json`；在 `SPEAKING_IMPLEMENTATION_SPEC.md` 写明题包格式与重复导入行为。
- 导入规则：版本化格式 `ielts-speaking-question-pack`/version 1；最多 100 个话题和 1,000 道题；Part 2最多8个提示点，每项不超过200字符；题干最多5,000字符。重复导入同一packId+内部ID会更新同一条自建题，并保留收藏、个人笔记和待复习标记；题包移除的题目不会自动删除。
- 自动验证：`.venv\Scripts\python.exe -m py_compile speaking\question_pack.py speaking\routes.py tests\test_speaking.py`通过；`node --check static\js\speaking\library.js`通过；Speaking测试14/14通过；模板JSON解析成功。
- API验证：JSON请求体与multipart文件均返回201；重导入计为更新且不重复；列表能显示自建题；导入题可创建单题练习；无效JSON返回400；无效引用在任何写入前被拒绝。
- 人工验证：在本机隔离页面粘贴一个含Part 1/Part 2的周末题包，界面显示“新增2题，更新0题”，列表显示两道自建题及新话题；打开Part 2练习，题干和四个提示点均正确显示。隔离测试库和应用已关闭、删除；正式用户数据库未参与写入。
- 保存验证：导入单元测试关闭并重开SQLite后仍能读取题目；重复导入更新原题并保留个人标记。
- 未验证部分：本次UI验收通过粘贴JSON完成；本机系统文件选择器在当前浏览器自动化环境未完成实测，接口的multipart上传路径已通过API验证。PDF/网页抓取和题包删除不在范围内。
- 下一目标：F23c 口语设置。
