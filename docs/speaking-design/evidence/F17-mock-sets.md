# F17 验收记录：随机组卷与保存套题

- 状态：PASS
- 日期：2026-11-16（组卷题量按正式考试节奏更新）
- 实际改动：
  - `speaking/repository.py`：随机组题、套题保存/读取、从套题创建模考会话。
  - `speaking/routes.py`：`GET /sets`、`GET /sets/:id`、`POST /sets/generate`、`POST /sets`，并支持 `POST /sessions` 的 `mode=mock`。
  - `static/js/speaking/sets.js`、`static/js/speaking/library.js`、`static/js/app.js`、`static/style.css`：套题生成、保存、刷新后恢复和创建模考入口。
  - `tests/test_speaking.py`：组卷关联、去重、保存重开、同一套题重复创建会话等测试。
- 组卷规则：Part 1 随机抽两个至少各含四题的话题，各取四题，共八题；Part 2 随机一张题卡；同话题 Part 3 至少六题的话题才可作为候选。从该话题选两道来源 Part 3 题，用作 P2 后的追问并明确保留 `sourcePart=3` 来源标记；剩余四题组成 P3 题池。保存完整题序快照，页面只展示话题和数量，不显示范文答案。
- 自动验证：
  - `.venv\\Scripts\\python.exe -m unittest discover -s tests -p test_speaking.py -v`：10项通过。
  - 使用正式题库 SQLite 的隔离副本执行生成、保存、重开、创建模考：642题数据中34个Part 1话题各至少有四题；组卷使用八道跨两个话题的P1题、同话题P2/追问/P3池；保存计划逐字段一致；模考生成15个有序回答位置。正式用户数据库未修改。
  - Flask API 隔离目录验证：生成200、保存201、应用重建后题序一致、模考会话201且回答顺序为0–14；回答快照不含参考答案。
  - `node --check` 检查 `sets.js`、`library.js`、`app.js`：通过。
- 页面验证：隔离浏览器里生成后显示 P1/P2/P3 题量与话题；现行组卷规则对应15个回答位；刷新后套题仍在；再次创建时提示已按保存顺序建立15个回答位置。
- 保存验证：API 与应用实例重建后 `plan` 完全一致；从同一套题创建两场会话，题目顺序完全相同、会话ID不同。
- 未验证部分：本目标不启动正式考试；考前检查和考试过程由 F18–F21 处理。
- 后续模考执行由 F18–F21 验收；此项只负责固定题序和会话快照。
