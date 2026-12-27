# content 标点与间隔审计报告

日期：2026-12-06（Asia/Shanghai）。范围：本项目全部 28 套 `user-data/papers/*/*/content.json` 及生成这些文件的转换入口。

最终修复 **1422 次规则替换**，涉及 **26/28 份文件**；另外 2 份无需修改。28/28 Schema、数据库身份比对、实际热加载全部通过；最终幂等改动数为 0。

## 问题原因与解决方案

- `tools/convert_aitingxie.py:57` 原 `clean_html()` 只去 HTML/转换换行，不清理内部连续空格和标点。现在调用统一的 `normalize_text()`。
- `tools/convert_aitingxie.py:69` 原 `text_runs()` 按 `$id$` 原样切片，不修复 gap 边界。现在保留 run 数量和 gap 引用，只调整相邻 text 字符串。
- `tools/convert_aitingxie.py:477` 和 `build/prepare_21_test2.py` 原本主动用两个空格拼接段落标签；改为一个空格。
- prompt、选项、正文和写作文本绕过 HTML 清理；在答案映射和 `_key` 提取完成后，对最终 content 调用 `normalize_content()`。`build/prepare_21_test2.py:45` 与 `tools/build_demo.py:213` 同样接入。口语转换器不生成本次 28 套的 content.json，未修改。
- 初扫发现 70 个选项/写作字段受旧身份函数的显示文本比较限制。经用户追加批准，`papers.py:320` 仅忽略选项 `text` 和 writing 显示字符串的值；保留字段存在性、容器顺序、全部 ID、gap.itemId、输入类型、题号、minWords 和非显示元数据。原有其他身份比较保持。
- 统一规则在 `tools/content_punctuation.py`：保护小数/金额/时间/缩写/URL/邮箱/年份/连字符/省略号/占位符；含汉字的字符串保留中文标点；不合并换行；已标注文本完整跳过。

## 执行次数与耗时

- 全库只读扫描 **1 次，1.22 秒**；完整原始输出保留在 `tools/_content_punct_audit/scan.json`，含每类前 10 条真实候选样本。初扫含闭引号误报，已在首次写回前修正规则；初扫证据未覆盖。
- 首轮备份/清洗 **1 次，1.937 秒**；从未覆写 `tools/_content_punct_backup/` 中的 28 份原文件。
- 最终 diff 抽检发现化学名 `2,4,6-trichloroanisole` 被误加空格，使用明确允许的 **唯一一次修正规则重跑**，从原备份重算，耗时 **1.395 秒**。最终规则保护化学位次，独立核验也加入该类。
- 修正规则后全量核验 **1.545 秒**；按该一次纠正重新运行 pytest 和打包，使证据对应最终文件。没有多轮优化或逐题重写。
- 修正前曾有一次预检因数据库物理哈希变化而中止，在任何试卷写回前停止；见 `correction_preflight_stopped.log`。这次未产生额外清洗写入。

## 28 套逐套修复数量

数字为实际规则替换次数；同一字段可命中多类。gap 边界的多余连续空格归入第 1 类，缺失边界空格归入第 5 类。

| 试卷 | 1 连续空格/Tab | 2 标点前 | 3 标点后 | 4 Unicode | 5 gap间隔 | 6 括号/引号 | 高亮跳过候选 |
|---|---:|---:|---:|---:|---:|---:|---:|
| cambridge-academic-10-1 | 57 | 20 | 1 | 0 | 8 | 0 | 9 |
| cambridge-academic-10-4 | 16 | 4 | 3 | 2 | 18 | 2 | 0 |
| cambridge-academic-11-1 | 60 | 0 | 1 | 1 | 16 | 3 | 0 |
| cambridge-academic-11-4 | 10 | 0 | 0 | 0 | 13 | 0 | 0 |
| cambridge-academic-12-5 | 63 | 11 | 0 | 0 | 19 | 0 | 0 |
| cambridge-academic-13-2 | 47 | 5 | 1 | 1 | 18 | 0 | 0 |
| cambridge-academic-13-3 | 69 | 0 | 3 | 4 | 8 | 0 | 0 |
| cambridge-academic-13-4 | 41 | 24 | 2 | 1 | 18 | 0 | 0 |
| cambridge-academic-14-2 | 86 | 17 | 2 | 0 | 15 | 0 | 0 |
| cambridge-academic-14-3 | 59 | 4 | 1 | 0 | 6 | 2 | 0 |
| cambridge-academic-14-4 | 37 | 2 | 0 | 0 | 11 | 0 | 0 |
| cambridge-academic-15-1 | 31 | 0 | 0 | 0 | 15 | 0 | 0 |
| cambridge-academic-17-2 | 6 | 1 | 0 | 0 | 4 | 0 | 0 |
| cambridge-academic-17-3 | 8 | 8 | 0 | 2 | 5 | 0 | 0 |
| cambridge-academic-18-2 | 1 | 2 | 0 | 0 | 14 | 0 | 0 |
| cambridge-academic-18-3 | 23 | 4 | 0 | 6 | 10 | 0 | 0 |
| cambridge-academic-18-4 | 25 | 4 | 1 | 0 | 2 | 0 | 0 |
| cambridge-academic-20-1 | 7 | 0 | 0 | 21 | 1 | 0 | 0 |
| cambridge-academic-20-2 | 14 | 0 | 0 | 9 | 10 | 0 | 0 |
| cambridge-academic-20-3 | 7 | 0 | 0 | 13 | 14 | 0 | 0 |
| cambridge-academic-20-4 | 1 | 0 | 0 | 3 | 1 | 0 | 24 |
| cambridge-academic-21-1 | 7 | 0 | 0 | 0 | 0 | 0 | 0 |
| cambridge-academic-21-2 | 7 | 0 | 0 | 0 | 2 | 0 | 0 |
| cambridge-academic-21-3 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| cambridge-academic-21-4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| cambridge-academic-5-1 | 82 | 30 | 6 | 0 | 14 | 0 | 0 |
| cambridge-academic-6-4 | 56 | 0 | 0 | 0 | 32 | 0 | 0 |
| cambridge-academic-8-2 | 78 | 14 | 0 | 0 | 9 | 0 | 0 |
| **合计** | 898 | 150 | 21 | 63 | 283 | 7 | 33 |

## 典型真实修复对比

每类 3 个不同样本；长段落展示首个变化点附近的原文窗口。JSON 字符串表示法保留首尾空格和换行，完整路径和全文 diff 见 `apply.json`。

| 类别 | 试卷 / JSON 路径 | 修复前 | 修复后 |
|---|---|---|---|
| 1 连续空格/Tab | cambridge-academic-18-3 / `["groups", 0, "blocks", 0, "runs", 0, "text"]` | `"Name:                                                                  Dan Green"` | `"Name: Dan Green"` |
| 1 连续空格/Tab | cambridge-academic-18-3 / `["groups", 0, "blocks", 1, "runs", 0, "text"]` | `"Email address:                                                     dan1068@market.com"` | `"Email address: dan1068@market.com"` |
| 1 连续空格/Tab | cambridge-academic-18-3 / `["groups", 0, "blocks", 2, "runs", 0, "text"]` | `"Home address:                                                    52 "` | `"Home address: 52 "` |
| 2 标点前 | cambridge-academic-10-1 / `["groups", 3, "blocks", 1, "runs", 2, "text"]` | `" ."` | `"."` |
| 2 标点前 | cambridge-academic-8-2 / `["groups", 0, "blocks", 2, "runs", 2, "text"]` | `" , Sydney"` | `", Sydney"` |
| 2 标点前 | cambridge-academic-14-4 / `["groups", 7, "blocks", 18, "runs", 2, "text"]` | `" , for example"` | `", for example"` |
| 3 标点后 | cambridge-academic-18-4 / `["groups", 6, "blocks", 0, "runs", 0, "text"]` | `"His novel,Les Misérables"` | `"His novel, Les Misérables"` |
| 3 标点后 | cambridge-academic-14-3 / `["groups", 0, "blocks", 1, "runs", 0, "text"]` | `"Customer Services Manager:Angela"` | `"Customer Services Manager: Angela"` |
| 3 标点后 | cambridge-academic-13-4 / `["groups", 13, "blocks", 1, "runs", 10, "text"]` | `",and suggested some methods of doing this."` | `", and suggested some methods of doing this."` |
| 4 Unicode | cambridge-academic-10-4 / `["groups", 14, "items", 2, "prompt"]` | `"What is said about 'silent genes'？"` | `"What is said about 'silent genes'?"` |
| 4 Unicode | cambridge-academic-13-4 / `["groups", 8, "blocks", 3, "runs", 0, "text"]` | `"Between 1923 and 1954，Cutty Sark was used for"` | `"Between 1923 and 1954, Cutty Sark was used for"` |
| 4 Unicode | cambridge-academic-13-2 / `["groups", 11, "blocks", 0, "runs", 4, "text"]` | `". An experiment in 2005，in which participants were given either oxytocin or a "` | `". An experiment in 2005, in which participants were given either oxytocin or a "` |
| 5 gap间隔 | cambridge-academic-10-1 / `["groups", 0, "items", 1, "prompt"]` | `"Heard about company from: 2【   】"` | `"Heard about company from: 2 【   】"` |
| 5 gap间隔 | cambridge-academic-14-2 / `["groups", 0, "items", 9, "prompt"]` | `"no regular medication apart from  10【   】"` | `"no regular medication apart from 10 【   】"` |
| 5 gap间隔 | cambridge-academic-14-2 / `["groups", 5, "items", 9, "prompt"]` | `"ions could be sent to the same place by  40【   】"` | `"ions could be sent to the same place by 40 【   】"` |
| 6 括号/引号 | cambridge-academic-10-4 / `["groups", 0, "blocks", 5, "runs", 2, "text"]` | `" )"` | `")"` |
| 6 括号/引号 | cambridge-academic-14-3 / `["groups", 0, "items", 8, "prompt"]` | `"· Wilby Street (quite near the 【   】 )"` | `"· Wilby Street (quite near the 【   】)"` |
| 6 括号/引号 | cambridge-academic-11-1 / `["groups", 0, "blocks", 4, "runs", 2, "text"]` | `" + ￡250 deposit (  "` | `" + ￡250 deposit ("` |

## 高亮保护与跳过条目

只读关联 annotations → attempts → paper_versions，共 **158 个唯一 (paper_id, block_id)**。逐个解析正文/题块、`question:itemId`、`question-bank:groupId:optionId` 和 transcript block，验证整个对象相等，覆盖正文字符与 UTF-16 偏移所依赖的原字符串。

其中 **33 个文本字段**有清洗候选但被跳过；下面列出全部受保护条目，含本来无需修改的块。听力 transcript 全文随 review.json 保持原字节。

### cambridge-academic-10-1（35 条）

- `question:r2`, `question:r5`, `rp1-b0`, `rp1-b1`, `rp1-b10`, `rp1-b11`, `rp1-b12`, `rp1-b2`
- `rp1-b3`, `rp1-b4`, `rp1-b5`, `rp1-b6`, `rp1-b7`, `rp1-b8`, `rp1-b9`, `rp2-b10`
- `rp2-b12`, `rp2-b14`, `rp2-b16`, `rp2-b18`, `rp2-b2`, `rp2-b4`, `rp2-b6`, `rp2-b8`
- `rp3-b1`, `rp3-b10`, `rp3-b11`, `rp3-b2`, `rp3-b3`, `rp3-b4`, `rp3-b5`, `rp3-b6`
- `rp3-b7`, `rp3-b8`, `rp3-b9`

### cambridge-academic-20-4（123 条）

- `lg8-p1`, `lg8-p2`, `lg8-p9`, `question-bank:lg4:G`, `question:l25`, `question:l26`, `question:r11`, `question:r15`
- `question:r23`, `question:r25`, `rg4-p0`, `rp1-b0`, `rp1-b1`, `rp1-b10`, `rp1-b2`, `rp1-b3`
- `rp1-b4`, `rp1-b5`, `rp1-b6`, `rp1-b7`, `rp1-b8`, `rp1-b9`, `rp2-b1`, `rp2-b11`
- `rp2-b3`, `rp2-b5`, `rp2-b7`, `rp2-b9`, `rp3-b0`, `rp3-b10`, `rp3-b12`, `rp3-b14`
- `rp3-b2`, `rp3-b4`, `rp3-b6`, `rp3-b8`, `tr-seg-lp1-001`, `tr-seg-lp1-003`, `tr-seg-lp1-005`, `tr-seg-lp1-006`
- `tr-seg-lp1-007`, `tr-seg-lp1-011`, `tr-seg-lp1-015`, `tr-seg-lp1-018`, `tr-seg-lp1-019`, `tr-seg-lp1-021`, `tr-seg-lp1-023`, `tr-seg-lp1-024`
- `tr-seg-lp1-026`, `tr-seg-lp1-028`, `tr-seg-lp1-031`, `tr-seg-lp1-032`, `tr-seg-lp1-033`, `tr-seg-lp1-036`, `tr-seg-lp1-039`, `tr-seg-lp1-040`
- `tr-seg-lp1-042`, `tr-seg-lp1-044`, `tr-seg-lp1-048`, `tr-seg-lp1-049`, `tr-seg-lp2-002`, `tr-seg-lp2-004`, `tr-seg-lp2-006`, `tr-seg-lp2-008`
- `tr-seg-lp2-010`, `tr-seg-lp2-012`, `tr-seg-lp2-014`, `tr-seg-lp2-015`, `tr-seg-lp2-016`, `tr-seg-lp2-017`, `tr-seg-lp2-023`, `tr-seg-lp2-024`
- `tr-seg-lp2-025`, `tr-seg-lp2-026`, `tr-seg-lp2-032`, `tr-seg-lp3-001`, `tr-seg-lp3-003`, `tr-seg-lp3-004`, `tr-seg-lp3-007`, `tr-seg-lp3-009`
- `tr-seg-lp3-011`, `tr-seg-lp3-012`, `tr-seg-lp3-013`, `tr-seg-lp3-014`, `tr-seg-lp3-015`, `tr-seg-lp3-016`, `tr-seg-lp3-018`, `tr-seg-lp3-021`
- `tr-seg-lp3-023`, `tr-seg-lp3-025`, `tr-seg-lp3-029`, `tr-seg-lp3-030`, `tr-seg-lp3-031`, `tr-seg-lp3-032`, `tr-seg-lp3-036`, `tr-seg-lp3-037`
- `tr-seg-lp3-040`, `tr-seg-lp3-044`, `tr-seg-lp3-045`, `tr-seg-lp3-046`, `tr-seg-lp3-047`, `tr-seg-lp3-048`, `tr-seg-lp3-052`, `tr-seg-lp4-001`
- `tr-seg-lp4-002`, `tr-seg-lp4-003`, `tr-seg-lp4-004`, `tr-seg-lp4-005`, `tr-seg-lp4-007`, `tr-seg-lp4-008`, `tr-seg-lp4-009`, `tr-seg-lp4-010`
- `tr-seg-lp4-011`, `tr-seg-lp4-012`, `tr-seg-lp4-013`, `tr-seg-lp4-014`, `tr-seg-lp4-015`, `tr-seg-lp4-020`, `tr-seg-lp4-021`, `tr-seg-lp4-022`
- `tr-seg-lp4-023`, `tr-seg-lp4-024`, `tr-seg-lp4-025`

## 四重核验结论与边界

- 身份/Schema：28/28 调用 `papers.validate_paper(candidate, root=...)` 成功；与数据库当前 manifest_json 的 `_content_identity` 相等；实际调用 `get_paper_version()` 后逐个比较四个 content 顶层字段，0 静默降级。
- 结构/白名单：对原备份和最终文件递归比对，非允许文本字段、容器形状、所有 ID、题号、input、option.id、gap 整个对象/数量/引用均不变；换行计数一致。另用独立正则逐字段验证下列真实 token，损坏数均为 0。
- 高亮：158/158 个已标注键对应对象完全不变。已标注 question-bank 保守锁定共享该选项的题目。
- 回归/打包：pytest 152 passed；Node summary gap 用例通过；最终 ZIP `testzip() is None`，包内全部 28 份 content 和修复后的 papers.py 与当前文件逐字节一致。

| 独立白名单类别 | 原库 token 数 | 损坏数 |
|---|---:|---:|
| decimals | 49 | 0 |
| money | 35 | 0 |
| times | 0 | 0 |
| chemical_locants | 2 | 0 |
| abbreviations | 41 | 0 |
| emails | 1 | 0 |
| urls | 0 | 0 |
| years_and_hyphens | 1772 | 0 |
| ellipsis_placeholders | 506 | 0 |

原库可扫描显示字段中的时间和 URL token 数为 0，不能用此宣称真实库已覆盖这些样本；额外回归夹具明确检查 `9:30`、`a.m.`、`p.m.`、`e.g.`、`Mr.`、`£12.50`、URL/邮箱以及年份与连字符。

## 数据库字节哈希变化说明

本任务所有生产数据库连接均为 `mode=ro` 且 `PRAGMA query_only=ON`，未执行数据库恢复、迁移或写 SQL。首轮核验时主库哈希与首轮清洗前一致；之后修正预检观察到主库物理哈希变化，来源没有证实（活动应用写入或 WAL checkpoint 等均可能，不能据此断言）。不能声称数据库全程字节未变。158 个标注键与初始集合仍一致，所有版本仍满足身份比对。

为验证任务测试不写生产库，最终 pytest 进程启用独立 SQLite 连接守卫：生产库只允许显式只读连接。记录为 active=true、production_readonly=0、production_write_attempts=0；即最终测试没有连接生产库。纠正写回前的当前数据库哈希在最终核验及测试/打包后的检查中均保持一致，其他 106 个受保护文件始终与首轮基线一致。初始哈希不被删除或伪装为未变：

- `user-data/db/app.sqlite3`：初始 `477f8013b989a042ce1c355f5c9091b65f8ee643b1e573294e3aa08fc20f5020`；纠正前及最终 `bf2e0873f03f4fb3232aa99886003e4554937ce390ae73ade3ca63dd41f1b9fa`。

## 真实命令输出

### `python -B tools/apply_content_punctuation.py --correct-once`

```text
cambridge-academic-10-1 {"after_punctuation": 1, "before_punctuation": 20, "gap_spacing": 8, "spaces": 57} idempotent_changes=0
cambridge-academic-10-4 {"after_punctuation": 3, "before_punctuation": 4, "brackets_quotes": 2, "gap_spacing": 18, "spaces": 16, "unicode": 2} idempotent_changes=0
cambridge-academic-11-1 {"after_punctuation": 1, "brackets_quotes": 3, "gap_spacing": 16, "spaces": 60, "unicode": 1} idempotent_changes=0
cambridge-academic-11-4 {"gap_spacing": 13, "spaces": 10} idempotent_changes=0
cambridge-academic-12-5 {"before_punctuation": 11, "gap_spacing": 19, "spaces": 63} idempotent_changes=0
cambridge-academic-13-2 {"after_punctuation": 1, "before_punctuation": 5, "gap_spacing": 18, "spaces": 47, "unicode": 1} idempotent_changes=0
cambridge-academic-13-3 {"after_punctuation": 3, "gap_spacing": 8, "spaces": 69, "unicode": 4} idempotent_changes=0
cambridge-academic-13-4 {"after_punctuation": 2, "before_punctuation": 24, "gap_spacing": 18, "spaces": 41, "unicode": 1} idempotent_changes=0
cambridge-academic-14-2 {"after_punctuation": 2, "before_punctuation": 17, "gap_spacing": 15, "spaces": 86} idempotent_changes=0
cambridge-academic-14-3 {"after_punctuation": 1, "before_punctuation": 4, "brackets_quotes": 2, "gap_spacing": 6, "spaces": 59} idempotent_changes=0
cambridge-academic-14-4 {"before_punctuation": 2, "gap_spacing": 11, "spaces": 37} idempotent_changes=0
cambridge-academic-15-1 {"gap_spacing": 15, "spaces": 31} idempotent_changes=0
cambridge-academic-17-2 {"before_punctuation": 1, "gap_spacing": 4, "spaces": 6} idempotent_changes=0
cambridge-academic-17-3 {"before_punctuation": 8, "gap_spacing": 5, "spaces": 8, "unicode": 2} idempotent_changes=0
cambridge-academic-18-2 {"before_punctuation": 2, "gap_spacing": 14, "spaces": 1} idempotent_changes=0
cambridge-academic-18-3 {"before_punctuation": 4, "gap_spacing": 10, "spaces": 23, "unicode": 6} idempotent_changes=0
cambridge-academic-18-4 {"after_punctuation": 1, "before_punctuation": 4, "gap_spacing": 2, "spaces": 25} idempotent_changes=0
cambridge-academic-20-1 {"gap_spacing": 1, "spaces": 7, "unicode": 21} idempotent_changes=0
cambridge-academic-20-2 {"gap_spacing": 10, "spaces": 14, "unicode": 9} idempotent_changes=0
cambridge-academic-20-3 {"gap_spacing": 14, "spaces": 7, "unicode": 13} idempotent_changes=0
cambridge-academic-20-4 {"gap_spacing": 1, "spaces": 1, "unicode": 3} idempotent_changes=0
cambridge-academic-21-1 {"spaces": 7} idempotent_changes=0
cambridge-academic-21-2 {"gap_spacing": 2, "spaces": 7} idempotent_changes=0
cambridge-academic-21-3 {} idempotent_changes=0
cambridge-academic-21-4 {} idempotent_changes=0
cambridge-academic-5-1 {"after_punctuation": 6, "before_punctuation": 30, "gap_spacing": 14, "spaces": 82} idempotent_changes=0
cambridge-academic-6-4 {"gap_spacing": 32, "spaces": 56} idempotent_changes=0
cambridge-academic-8-2 {"before_punctuation": 14, "gap_spacing": 9, "spaces": 78} idempotent_changes=0
Backed up 28/28 originals; sole correction from immutable backups; elapsed=1.395s
```

### `python -B tools/verify_content_punctuation.py`

```text
cambridge-academic-10-1: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
cambridge-academic-10-4: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
cambridge-academic-11-1: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
cambridge-academic-11-4: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
cambridge-academic-12-5: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
cambridge-academic-13-2: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
cambridge-academic-13-3: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
cambridge-academic-13-4: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
cambridge-academic-14-2: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
cambridge-academic-14-3: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
cambridge-academic-14-4: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
cambridge-academic-15-1: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
cambridge-academic-17-2: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
cambridge-academic-17-3: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
cambridge-academic-18-2: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
cambridge-academic-18-3: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
cambridge-academic-18-4: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
cambridge-academic-20-1: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
cambridge-academic-20-2: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
cambridge-academic-20-3: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
cambridge-academic-20-4: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
cambridge-academic-21-1: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
cambridge-academic-21-2: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
cambridge-academic-21-3: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
cambridge-academic-21-4: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
cambridge-academic-5-1: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
cambridge-academic-6-4: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
cambridge-academic-8-2: schema=PASS identity=PASS hot_reload=PASS whitelist_damage=0 gap_drift=0 highlight_drift=0 remaining_writable=0
PASS: 28/28 schema + DB identity + actual hot reload; 158 annotated pairs unchanged; 107 protected files unchanged; 1.545s
Independent whitelist tokens: {"abbreviations": 41, "chemical_locants": 2, "decimals": 49, "ellipsis_placeholders": 506, "emails": 1, "money": 35, "times": 0, "urls": 0, "years_and_hyphens": 1772}
```

### `python -m pytest -q`

```text
........................................................................ [ 47%]
........................................................................ [ 94%]
........                                                                 [100%]
============================== warnings summary ===============================
E:\anaconda3\Lib\site-packages\_pytest\cacheprovider.py:475
  E:\anaconda3\Lib\site-packages\_pytest\cacheprovider.py:475: PytestCacheWarning: could not create cache path C:\Users\zz\Desktop\ITLES_Deep\.pytest_cache\v\cache\nodeids: [WinError 5] 拒绝访问。: 'C:\\Users\\zz\\Desktop\\ITLES_Deep\\.pytest_cache\\v\\cache'
    config.cache.set("cache/nodeids", sorted(self.cached_nodeids))

E:\anaconda3\Lib\site-packages\_pytest\stepwise.py:51
  E:\anaconda3\Lib\site-packages\_pytest\stepwise.py:51: PytestCacheWarning: could not create cache path C:\Users\zz\Desktop\ITLES_Deep\.pytest_cache\v\cache\stepwise: [WinError 5] 拒绝访问。: 'C:\\Users\\zz\\Desktop\\ITLES_Deep\\.pytest_cache\\v\\cache'
    session.config.cache.set(STEPWISE_CACHE_DIR, [])

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
152 passed, 2 warnings in 19.19s
```

### `node --experimental-vm-modules tests/test_summary_gaps.mjs`

```text
Summary gaps: selection, saved answer, read-only review, text fallback, and answer shape passed.
(node:28608) ExperimentalWarning: VM Modules is an experimental feature and might change at any time
(Use `node --trace-warnings ...` to show where the warning was created)
```

### `python tools/build_mac_update.py`

```text
Built mac/IELTSLocal-Mac-Update-20261125.zip (5.13 MiB)
```

### `python -B tools/finalize_content_punctuation.py（包与最终哈希检查）`

```text
ZipFile.testzip() is None: True
28/28 packaged content.json files match final disk bytes: PASS
Packaged papers.py matches approved identity fix: PASS
Post-test/build protected-file hashes unchanged: 107/107
Production SQLite write-capable connections in final pytest: 0
ZIP SHA256: f03321781a21c0ba34d57164c1eff27c44a82ce18867d00566214012fec6a51f
```

pytest 的两条警告仅为现有 `.pytest_cache` 目录拒绝写入；Node 的提示为要求使用的 experimental VM Modules 警告。未为消除这些提示而修改无关权限或业务代码。

## 交付文件

- `content_punctuation_audit_report.md`：本报告。
- `tools/_content_punct_backup/`：28 份最初原始 content.json，按 paper/version 保留相对路径。
- `tools/_content_punct_audit/scan.json`：唯一初扫输出，含六类前 10 条真实样本和身份冲突。
- `tools/_content_punct_audit/apply_initial.json` / `apply.json`：首轮及最终修复路径、前后全文、计数、跳过字段与哈希。
- `tools/_content_punct_audit/verify.json`、日志及 `pytest_sqlite_guard.json`：最终核验证据；初轮证据和中止预检日志保留。
- `mac/IELTSLocal-Mac-Update-20261125.zip`：沿用原打包脚本命名，实际为本次最终重新生成的包，包含 28/28 份 content。
