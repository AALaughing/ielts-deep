### F23a 自建题新增与编辑
- 状态：PASS
- 实际改动：`speaking/schema.sql` 新增 `is_custom`；`db.py` 为已有数据库补列并将原题默认标为来源题；`speaking/repository.py` 新增自建题创建/更新，题库列表和详情返回 `isCustom`；`speaking/routes.py` 新增 POST `/api/speaking/questions`，并限制只有自建题可编辑题干；`static/js/speaking/library.js` 增加新增/编辑表单及卡片标记。
- 规则：Part 1/3 不接受提示点；Part 2 每题最多 8 项提示点，每项不超过 200 字；题干最多 5,000 字。题目绑定已有话题。来源题的资料/题干只读，个人收藏、笔记和复习标记仍可维护。
- 自动验证：`.venv\Scripts\python.exe -m py_compile db.py speaking\repository.py speaking\routes.py tests\test_speaking.py` 通过；`node --check static\js\speaking\library.js` 通过；隔离 Speaking 测试 12/12 通过，其中覆盖旧表迁移、自建题新增/编辑/重开/开始练习快照。
- API验证：隔离 Flask 应用中新增题返回 201；列表含自建标记；非法 Part 返回 400；来源题内容编辑返回 409；自建题更新后创建练习成功；重启应用后详情仍保留。
- 人工验证：浏览器在独立临时库中新增 Part 2 题，编辑题干和提示点，刷新页面后内容仍可见，点击“开始文字练习”进入单题页面并看到更新后的提示点。临时应用和测试库已关闭并删除；正式用户数据库未参与写入。
- 保存验证：关闭并重新打开隔离数据库后，题目内容、Part、话题和提示点均保留。
- 未验证部分：本目标不包含新建话题；题目选择已有题库话题。自建题没有来源范文/音频。
- 下一目标：F23b JSON 题包导入。
