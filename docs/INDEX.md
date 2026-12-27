# 文档索引 | Documentation index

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

## 阅读建议 | How to read

- **要改代码** → 只看 `../README.md` 和 `../CHANGELOG.md`。本目录的方案稿只解释"当初为什么这样设计"。
- **要查某个参数为什么是这个值** → `../CHANGELOG.md` 里搜参数名。
- **要看失败的实现** → 直接读 `vidslim/failure.py` 和 `vidslim/engine.py` 的 `_fail()`，
  不要读 `失败处理方案.md`。

## 关于「开发记录」 | About development records

2026-12-27 起，迭代记录、机制约定与易错点统一记在 `../CHANGELOG.md`：
顶部为时间线，末尾附录为机制约定与协作偏好。原 `docs/开发记录.md` 已合并进
`CHANGELOG.md` 并移除，不再单独维护。

As of 2026-12-27, development records (timeline, conventions and pitfalls) live in
`../CHANGELOG.md`. The former `docs/开发记录.md` was merged into it and removed.
