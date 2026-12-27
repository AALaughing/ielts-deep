# IELTS Local 架构升级进度表（路线 1）

适用项目：`C:\Users\zz\Desktop\ITLES_Deep` · 版本基线：`db.APP_VERSION = "1.5.3"`

| 编号 | 目标 | 前置 | 状态 | 证据 | 人工验收 |
|---|---|---|---|---|---|
| A01 | 建立可复现基线（路由/表结构/依赖/隔离测试） | Pre-edit backup | 自动测试通过待人工验收 | `docs/architecture/evidence/A01.md` | 待验收 |
| A02a | 验证 full/user 两种备份恢复往返与校验 | A01 | 自动测试通过待人工验收 | `docs/architecture/evidence/A18_1.6.md` | 待验收 |
| A02b | 恢复失败时回滚保住原数据并检查缺失媒体 | A02a | 自动测试通过待人工验收 | `docs/architecture/evidence/A18_1.6.md` | 待验收 |
| A03 | 统一实例复用与 projectId/dataId 启动隔离 | A01 | 自动测试通过待人工验收 | `docs/architecture/evidence/A18_1.6.md` | 待验收 |
| A04 | 修复首页和历史页统计（分科分离整科与部分题） | A01 | 自动测试通过待人工验收 | `docs/architecture/evidence/A18_1.6.md` | 待验收 |
| A06 | 建立 SQLite `PRAGMA user_version` 迁移机制（v2） | A01 | 自动测试通过待人工验收 | `docs/architecture/evidence/A18_1.6.md` | 待验收 |
| A05 | 冻结开考时试卷与评分依据快照 `attempt_paper_snapshots` | A06 | 自动测试通过待人工验收 | `docs/architecture/evidence/A18_1.6.md` | 待验收 |
| A14 | 统一页面退出 `beforeLeave` 与幂等 `destroy` 生命周期 | A01 | 自动测试通过待人工验收 | `docs/architecture/evidence/A18_1.6.md` | 待验收 |
| A18 | 阶段 1.6 + A14 全量回归测试、双实例冒烟与收口 | A02a–A14 | 自动测试通过待人工验收 | `docs/architecture/evidence/A18_1.6.md` | 待验收 |
