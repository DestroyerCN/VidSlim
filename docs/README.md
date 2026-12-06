# docs —— 开发文档存档 | Development documents archive

本目录存放**设计阶段的方案稿**，保留作为决策依据。
不在这里放当前有效的说明 —— 那些在项目根目录。

This folder holds **design-stage documents**, kept as decision records.
Current documentation lives in the project root instead.

## 三份现行文档 | Current documents

| 文件 | 面向 | 内容 |
|---|---|---|
| File | Audience | Contents |
|---|---|---|
| `../README.md` | 开发者 | 项目定位、环境、构建、配置、提交规范 |
| `../CHANGELOG.md` | 开发者 | 每次改动的原因与影响范围 |
| `../USER_GUIDE.md` | 使用者 | 安装、操作步骤、参数含义、常见问题 |

## 本目录里的方案稿 | Design records in this folder

| 文件 | 写于 | 状态 | 还有用吗 |
|---|---|---|---|
| File | Written | Status | Still useful? |
|---|---|---|---|
| `规则配置方案.md` | 2026-10 | 已实施 | 设计存档。实际实现比方案窄，以代码为准 |
| `运行配置方案.md` | 2026-10 | 已实施 | 设计存档。两套配置的拆分依据在这里 |
| `前端改造-方案对齐.md` | 2026-11 | 已实施 | 界面改版的需求来源，解释「为什么改成侧边栏」 |
| `文件分类方案.md` | 2026-09 | 已执行 | 早期目录清理的依据，一次性任务，已无后续价值 |
| `失败处理方案.md` | 2026-09 | 已过时 | 当前失败机制已重写，**不要照着这份改代码** |
| `开发环境搭建.md` | 2026-12 | 现行 | 已并入 `../README.md`「本地开发」一节，此处为冗余备份 |

## 阅读建议 | How to read

- **要改代码** → 只看 `../README.md` 和 `../CHANGELOG.md`。本目录的方案稿只解释"当初为什么这样设计"。
- **要查某个参数为什么是这个值** → `../CHANGELOG.md` 里搜参数名。
- **要看失败的实现** → 直接读 `vidslim/failure.py` 和 `vidslim/engine.py` 的 `_fail()`，
  不要读 `失败处理方案.md`。

## 关于「开发记录.md」 | About 开发记录.md

2026-12-06 之前，所有内容都堆在 `docs/开发记录.md`（4266 行）里，
包含当前状态、界面约定、踩坑记录和 83 条迭代日志。

拆分之后：
- 迭代日志 → `../CHANGELOG.md`
- 当前有效的约定与参数 → `../README.md`
- 原文件保留，但**不再更新**，仅作历史参考

Before 2026-12-06 everything lived in `开发记录.md` (4266 lines).
After the split, the changelog moved to `../CHANGELOG.md`, current conventions
moved to `../README.md`. The original file is kept but **no longer maintained**.
