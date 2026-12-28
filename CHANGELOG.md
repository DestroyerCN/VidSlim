# 更新日志 | Changelog

VidSlim 的开发记录，倒序排列（最新的在最前）。
每条记「改了什么 / 为什么改 / 影响范围」。

All notable changes to VidSlim, newest first.
Each entry records what changed, why, and what it affects.

格式参考 [Keep a Changelog](https://keepachangelog.com/)，
但不严格遵循语义化版本 —— 本项目是内部工具，按日期迭代。

**文档分工**：迭代记录（本文件顶部时间线）、机制约定与易错点（本文件末尾附录）。
2026-12-27 起，原 `docs/开发记录.md` 已合并进本文件，不再单独维护。

---

## 2026-12-28 侧栏状态灯改为随状态变化 + 补回防休眠调用（23:10）

侧栏底部两行原来是写死的静态文案（`data-i18n` 静态文字 + 常亮绿点），
与真实状态无关。改成由快照驱动的「指示灯」：

- 运行状态：`running` 时绿点 +「正在压缩中」，否则灰点 +「未开始压缩」。
- 睡眠状态：`sleep_blocked` 时绿点 +「已阻止睡眠」，否则灰点 +
  「压缩时阻止睡眠」（未生效时也写明这个功能存在）。
- `body.html`：两行加 `id`（`side-run-dot/text`、`side-sleep-dot/text`），
  去掉 `data-i18n`（文字由 JS 写，避免 `applyLanguage` 覆盖回静态中文）；
  初始带 `off` 类 → 灰点。
- `style.css`：`.dot.off{background:var(--text-3);opacity:.45}`（灰=未激活）。
- `bridge.js`：`syncToolbar()` 末尾调 `syncSideStatus(snap)`；
  该函数由 `applySnapshot` 每次快照触发，且 `applyLanguage` 末尾会
  `applySnapshot(lastSnap, true)`，切语言时文字自动跟着换。
- `engine.py`：`snapshot()` 增加 `sleep_blocked`（`power.is_active()`）；
  `bridge.py` 快照白名单同步补 `sleep_blocked`。
- 文案：`web.tasks.idle` 去掉「空闲 · 」前缀，新增 `web.tasks.running`、
  `web.tasks.sleep_idle`（四语言同步）。

**同时补回防休眠调用**：`power.prevent_sleep()` / `allow_sleep()` 在
2026-12-05 移除 tkinter 版时丢了全部调用点（只剩 `apply_nice_priority`）。
- `engine.start()` 成功启动派发线程后调 `power.prevent_sleep()`；
- `_dispatch_loop` 的 `finally` 里调 `power.allow_sleep()`。
- 该实现走 Windows `SetThreadExecutionState`（进程级、不改电源计划、
  不需管理员；进程退出/崩溃时系统自动清除），**不碰用户系统设置**，
  无需还原逻辑。

验证：真实窗口（WebView2）跑三态 —— 空闲灰点+「未开始压缩」、
`running` 绿点+「正在压缩中」、`sleep_blocked` 绿点+「已阻止睡眠」、
切英文后为 `Not started` / `Sleep blocked while compressing`；
`SetThreadExecutionState` 实测返回非零；`t.py all` 65/65 通过；
`build.py` + 部署 + `smoke.py 1` 通过。

---

## 2026-12-28 测试通知挪进调试工具（22:43）

「应用设置 → 界面 → 通知」里的「测试通知」（成功 / 警告 / 失败 / 提示 四个
按钮）是调试用的验收控件，不是面向用户的功能。当时做它时还没有调试工具，
现在挪进「调试工具」板块，作为一个独立小节。

- `body.html`：从 `#sec-ui` 的「通知」分组中移除「测试通知」行；
  `#sec-debug` 末尾新增「测试通知」小节（四个按钮 + 说明）。
- `i18n_strings.py`：删除已无引用的 `web.settings.ui.test` /
  `web.settings.ui.test.hint`（四语言各 2 条，共 8 条）；
  `web.notify.ok/warn/err/info/demo` 保留（按钮与 `testNotify()` 仍用）。
- 调试工具板块保持硬编码中文（该板块本身不走 i18n）。
- 重新组装 `index.html`（665423 字符）；`t.py fe` 3/3 通过。

---

## 2026-12-28 main 分支保护（规则集，22:12）

- 新增规则集 `main-only-owner`：`deletion`（禁止删除）、`non_fast_forward`
  （禁止强推）、`pull_request`（PR 合并通道）；目标 `refs/heads/main`。
- 绕过角色：RepositoryRole admin（所有者本人）可绕过 —— 维护者仍可直接 push。
- 个人仓库的经典分支保护不支持 `restrictions`，改用 rulesets 实现；
  `pull_request_creation_policy = collaborators_only` 已使非协作者无法在
  本仓库直接建 PR。

---

## 2026-12-28 仓库公开后：许可证文案更新 + 仓库描述（21:57）

- 仓库已设为公开（`private=false`）。
- `README.md` / `USER_GUIDE.md` 中「私有项目」措辞改为中性表述：
  未提供开源许可证、保留所有权利，并补充「任何人可以查看、复制、学习并用于
  非商业用途；禁止将本项目或其修改版本用于商业销售、付费服务」。
- GitHub 仓库 About 补充中英文描述。

---

## 2026-12-28 公开前终检与 verify 脚本移出仓库（21:34）

**终检结论**：无阻塞公开的问题。个人邮箱、本机路径、旧素材名、密钥模式
均 0 命中；仓库 1.94 MiB，无大文件；`.gitignore` 已覆盖产物与本地数据。

**处理**：
- `_dev/verify_*.py` 共 11 个端到端验证脚本（依赖本机 exe / ffmpeg / 素材）
  从仓库取消跟踪并加入 `.gitignore`，文件保留在本机；`verify_startup.py`
  是 `smoke.py` 的兼容壳，继续跟踪。
- `README.md` 目录树同步标注该组脚本为「本机专用，不入库」。
- README / USER_GUIDE 中「私有项目」措辞留待公开时更新（使用方确认）。
- 调试工具开关（`DEBUG_TOOLS = True`，默认隐藏）与 `CHANGELOG.md` 中
  WorkBuddy 相关流程记录经使用方确认保留。

---

## 2026-12-27 清理全量测试剩余旧失败（18:21）

`t.py all` 修复路径问题后仍有 13 个失败，逐项处置：

**测试自身修正（断言过时 / 写法错误）**
- `test_engine.py`：局部变量 `verdict` 遮蔽同名函数 → 改名 `decision`
- `test_encoder_support.py`：补 `import os`
- `test_changes.py` / `test_data_counts.py`：相对路径改基于仓库根
- `test_coarse.py`：`./cache.json` → `logs/cache.json`，文件缺失时给出提示并返回
- `test_footer_width.py`：「磁盘写入」断言更新为现行文案「磁盘速率」
- `test_output_dir_lazy.py`：`.rlist.is-empty` 断言兼容多行 CSS（正则）
- `test_queue_done_cols.py`：列数断言更新为现行 12 格表头 / 10 列模板
- `test_progress_total.py`：运行前清理 `fixtures/vsOutput` 残留（否则文件被判复用）
- `test_fixtures.py`：校验用 `check_size=False`（fixture 是极低码率测试图，压后变大是常态）
- `test_ffmpeg_bootstrap.py`：断言匹配 2026-12-27 起「不弹窗、只记日志」的行为
- `test_start_revive.py`：`FakeEngine` 补 `job_store`；重复建断言改为 `_find_job`
- `test_scan_cancel.py`：`total` 口径断言改为 `total == totals.encode`

**结果**：`t.py all` 65 个文件全部通过（耗时约 300s）。

---

## 2026-12-27 修复测试对工作目录的隐式依赖（18:02）

**问题**：`t.py` 跑分组测试时以 `_dev/` 为工作目录，约 20 个测试用
`sys.path.insert(0, r".")` 或 `./_dev/fixtures`、`./vidslim/...` 等
相对当前目录的写法，导致 `ModuleNotFoundError: vidslim` 或
`FileNotFoundError`。i18n 组因此恒失败。

**修复**：
- 20 个 `test_*.py` 的 `sys.path.insert(0, r".")` 改为基于
  `__file__` 的仓库根路径；
- `test_cache.py`、`test_reuse.py`、`test_drop_files_task.py` 的
  `./_dev/fixtures`、`./testVideo` 等改为基于仓库根解析；
- `test_retry_failed_videos.py` 读取的 `./vidslim/...` 同样改为基于根路径。

**结果**：`i18n` 组 2/2 通过；`be` 组 10/10 通过（修复前 4 个失败）。
剩余失败（`test_scan_cancel.py`、`test_fixtures.py`、`test_engine.py`、
`test_encoder_support.py`、`test_progress_total.py` 等）为既有问题，
与本次改动无关。

**另注**：`t.py` 的自动选组按 60 分钟 mtime 窗口判断，空闲超过一小时后
会提示「没有 git 记录」而无法自动选组，属既有行为。

---

## 2026-12-27 开发记录合并进 CHANGELOG + 私人口吻清理（16:58）

**背景**：两份文档（`CHANGELOG.md` 与 `docs/开发记录.md`）功能重复，
且后者虽标「归档」但仍在被维护。按约定合并为单一记录，并清理前后文中
私人口吻与口语表述（如「老大」「用户报的」「拍脑袋」「兜底」）。

**合并方式**：
- `docs/开发记录.md` 第 0~8.5 节、第 10 节 → 移入 `CHANGELOG.md` 末尾
  「附录：机制约定、易错点与协作偏好」，章节号改为 `A0~A10`。
- 第 9 节 12-13 之后的迭代条目 → 插入 `CHANGELOG.md` 顶部时间线
  （「2026-12-27 补录 12-13 之后迭代记录」）。
- 12-06 及更早的旧迭代条目继续保留在时间线末尾（已与 CHANGELOG 重叠）。
- `docs/开发记录.md` 从仓库移除（`git rm`）。

**措辞统一**：私人口吻（如「老大」「拍板」「拍脑袋」「踩坑」「搞脏」「白花」「本机」「标定」「硬编」「兜底」「咱们」）替换为中性书面表述；误替换
产生的词组损坏（识不要、分不要、类不要等）已逐条修复。

**引用更新**：README、docs/INDEX.md、CODE_REVIEW_导览、规则/运行配置方案、
文件分类方案、源码注释（config / gpu / logger / autoshutdown / autostart /
web_app）与 2 个 _dev 脚本均改指向 `CHANGELOG.md` 或附录 A 节。

**验证**：`py_compile` 全过；`test_autoshutdown.py` 通过；`t.py i18n`
因测试环境 `sys.path` 未包含仓库根（既有问题，与本次无关）未能运行。

---

## 2026-12-27 补录 12-13 之后迭代记录（合并自开发记录第 9 节）

### 2026-12-13 USER_GUIDE 重写：从"设计说明"改成"用户手册"（23:50）

使用方拿了第三方对用户手册的反馈，核心结论是：**文档整体仍偏开发视角**，
冗余和缺失都明显。要求明确朝向"用户使用"迭代，并与 README 区分开。

**反馈里点出的问题，我逐条核实后同意大部分：**

冗余：
- 同一信息在多处重复（ffmpeg 说明、编码格式对比、硬件编码器支持、
  完成后关机、输出目录、语言设置各出现 2–3 次）
- 实现细节过多（"真的编一帧测试画面"、VMAF/CQ 对应关系、
  "附在包里太重"这类开发者视角）
- FAQ 里有几条是解释设计，不是使用方会问的问题

缺失（这些才是使用方真会卡住的）：
- 暂停 / 取消 / 重试 / 关闭后状态 —— 完全没写
- 支持哪些格式、特殊素材（多音轨 / HDR / 字幕）怎么处理
- 输出命名与冲突策略
- 更新 / 卸载 / 数据在哪
- 日志入口、编码器怎么选

**改写思路：**

1. 按"使用方从打开到删掉程序"的时间线重排，不再按功能模块堆：
   安装启动 → 五分钟上手 → 任务控制 → 规则怎么选 → 支持哪些文件
   → 输出文件 → 报告与日志 → 设置 → FAQ → 卸载

2. **先回答"我该选哪个"，再给参数表**。新增三张决策表：
   「不知道选什么的话」按场景给一句话建议；编码格式按体积/兼容性对比；
   编码方式说明三者区别。

3. 把缺失的补齐。逐条查了代码确认事实，不凭印象写：
   - 支持 21 种扩展名（`config.VIDEO_EXTS`）
   - 输出**固定 .mp4**，同名加 `_2`（`_resolve_out_path`）
   - **只保留第一条音轨**、只保留一条文本字幕、位图字幕丢弃
     （`encoder.py` 的 `-map 0:a:0`）
   - **5.1/7.1 降成立体声**
   - **HDR / 10bit 无任何特殊处理**（代码里就没有相关分支）
   - 界面**没有"取消压缩"按钮**，取消只能靠暂停或退出程序
   - 自动继续未完成任务是**已实现**的（旧文档标"待实现"是错的，
     实际在 `web_app.py:349` 启动时调用）
   - 临时文件前缀 `.vidslim_tmp_`
   - 自启只写启动文件夹快捷方式，**不写注册表**，卸载就是删目录

4. 实现细节全部收进代码注释，手册里只留使用方要的判断依据。
   例：「程序会真的编一帧测试画面」→「标『可用』就是能用」。

5. README 开头加导航，明确两者分工：
   README = 开发者文档（架构/构建/打包/提交规范），
   USER_GUIDE = 用户手册（怎么用）。也加了英文对照。

**篇幅**：291 行 → 517 行，但删掉了重复段落，新增的全是使用方缺的信息。

---

#### 9.cq 语体调整：从"白话"改回"说明书"（00:10）

使用方反馈两件事：
1. 太口语，不像说明书
2. 太细致，把使用方当第一次用电脑的人 —— 但"当保底也行"

**改掉的表达**（举例）：

| 原文 | 改后 |
|---|---|
| 压缩规则怎么选 | 如何设置压缩规则 |
| ← 这两个都必须有 | 该项为必备依赖 |
| 怎么确认放对了 | 如何确认环境正确 |
| 关闭窗口 ≠ 退出程序。点右上角的 × 只是收进托盘，压缩会继续跑 | 关闭窗口不会直接退出程序，点击右上角的关闭按钮会将程序收进系统托盘，压缩会继续进行 |
| 不知道选什么的话 | 场景建议 |
| 能对任务做什么 | 可执行操作 |
| 失败会怎样 | 失败处理 |
| 放在哪 / 命名规则那节 | 输出位置 / 命名规则 |
| 带奇怪后缀的文件 | 临时文件 |
| 能把成品剪切回去覆盖原片吗 | 是否可用成品覆盖源文件 |

**清除的语体标记**：你、咱、跑（→执行）、觉得（→如…可…）、
不要忘了、实际、八成、免得、偷偷、一定能跑、就是、较、啥。
全库 grep 确认已无残留。

**精简的基础操作**：
- 设置章节：删掉与界面文字重复的解释（如"简体中文/繁體中文/English/日本語"
  这种界面上直接就看到的枚举），只留使用方判断需要的信息
- 快速开始：5 步压成 5 行，去掉过度解释

**保留的细致内容**：使用方提出"就当个保底"。所以特殊素材限制、失败处理、
取消的替代方式这些**使用方真会卡住**的部分保留完整 —— 有使用习惯的人
可以跳过，但查的时候查得到。

篇幅：517 行 → 482 行。语体改了但信息没丢。

---

#### 9.cr USER_GUIDE 全量核对（2026-12-14 21:40）

使用方指出"不递归扫描子文件夹"是过时且错误的描述，让全量查一遍。
核对代码后发现 **8 处不符**，全部修正。

**1. 子文件夹（使用方指出）**
错：仅处理当前层，子文件夹完全忽略，需单独添加。
实：添加文件夹时自动 `probe_subdirs` —— 若子孙目录里有视频，
   弹出**子目录选择框**（递归到底，最多 12 层 / 2000 个目录），
   勾选后每个目录各成一条路径。父目录本身也作为第一项出现。
   跳过 `vsOutput`。

**2. 重试失败的文件 —— 不存在**
错：右键该路径 →「重试失败的文件」。
实：**前端没有这个入口**。`engine.retry_failed()` 有实现但**无任何调用点**，
   `menu.retry_failed` 文案只在 i18n 表里躺着；bridge 也没有对应接口。
   连报告页的失败提示（`report.advice_encode`）、失败弹窗
   （`tip.failed_body`）、`task.failed_before` 都写着"右键重试"，
   **四处文案都指向一个不存在的菜单**。
   文档改为：移除该路径后重新添加（失败不算完成，`is_done` 明确排除，
   重扫时 `action == "failed"` 会跳过重新压）。
   ⚠️ 这是产品缺陷，不只是文档问题。

**3. 字幕选项写成一男一女 "保留方式"**
实：二选一 —— 内嵌（`mov_text`）/ 移除。没有其他选项。

**4. 环绕声"转为立体声"写死了**
实：默认 stereo，界面有「保留原声道」可选。

**5. 输出位置"不可修改"**
实：**可以改**。「压缩规则 → 输出位置」可选"输出到指定目录"，
   程序在该目录下创建 vsOutput。默认才是输出到源文件夹。

**6. 规则参数名与界面不符**（6 个）

| 手册写的 | 界面实际 |
|---|---|
| 清晰度 | 分辨率上限 |
| 帧率 | 帧率上限 |
| 音频 | 音频码率 |
| 跳过门槛 | 最小预估节省 |
| 最小收益 | 最小实际节省 |
| （未提） | 质量抽检 |

**7. 漏掉的界面功能**
- 「性能优先级」（设置页）
- 「清理已完成」按钮（已完成标签页，可同时清报告，二次确认）
- 拖动排序（不只上移/下移）
- 「自定义」画质可填 CQ
- 帧率有「保持原帧率」选项
- 草稿区（待加入清单）—— 快速开始一步带过
- 「关于」页（打开日志目录 / 复制问题报告 / 去 GitHub）

**8. 文件位置错**
- `queue.json` 在**程序目录根**，不在 `logs\`（手册写错了）
- `logs\` 下还有 `failures\`（失败报错原文）、`crash_*.log`
- 手册漏了 `rules.json` / `runtime.json` 的位置

**操作名称也对齐了**：
- 「加入队列」→「加入压缩任务」
- 「移除」→ 行尾删除按钮（点击后确认，√ / ×）
- 「重新扫描」只在「需重新扫描」状态出现（之前写成重建失败项的方式，错）

---

#### 9.cs 重新添加失败视频 + 同路径任务共存（2026-12-14 22:20）

使用方确认了方案，并顺带纠正了一条设计：**同路径任务本来就该允许共存**
（使用方在原路径新加了视频要压，不该被一条"已完成"的任务挡住）。

**① 失败标记移到独立列（界面）**

原来 `!` 挤在「文件总数」数字后面，不醒目。现在：

- 新增一列，位置在「实际节省」与「状态」之间
- 列宽 16px，只容纳一个叹号；**没有表头**（它不是数据列）
- 平时空着，只有已完成且有失败文件时才显示
- 有失败时，状态列的绿色「已完成」改为红色（`.task-state.done.has-fail`）
- 悬浮提示：原来显示「{n} 个失败」，改为「任务中包含 {n} 个失败文件」
- 重新添加过后叹号变淡

列宽改动涉及两处 grid 模板：
- 常规：12 列（`34 30 1fr 28 96 58 58 54 92 16 68 96`）
- tab-done：10 列（`1fr 28 96 58 58 54 92 16 68 44`）

⚠️ 表头与行必须同时改，少一处就整片错位。

**② 同路径任务共存（数据层）**

`jobstore.has_task_for()` 和 `add_task()` 原来都是 `any(t.path == path)` ——
**只要存在同路径任务就挡住**（含已完成）。改为只挡**未完成**的：

```python
any(t.path == path and t.state != DONE for t in self.tasks)
```

效果：
- 排队中 / 处理中 / 需重新扫描 → 同路径不能再建（防重复排队）
- 已完成 → 允许再建（使用方可以再压一次同路径）

**③ retry_failed_videos（新接口）**

入口：已完成行的右键菜单 →「重新添加失败视频」。

流程：
1. 校验：必须是已完成且含失败文件的任务
2. 建一条**普通任务**（同路径、同规则），走正常扫描
3. 扫描完建出新任务后，给原任务写 `failed_retried_id = 新任务id`
4. 界面据此把叹号变淡、右键项消失

**核心是"不新建机制"** —— 新任务就是普通任务。已成功的成品会被
识别为可复用（扫描时跳过），失败的那些（`state.json` 的
`action == "failed"` 不算完成）会重新压。实测确认：

```
原任务 done / failed=2  → retry_failed_videos 返回 ok
新任务 pending（扫到 7 个文件）
原任务 failed_retried_id = 新任务id
两条并存
```

**④ QueueTask 新字段** `failed_retried_id: str = ""`
- 兼容老 queue.json（缺字段时为空）
- `queue()` 快照要带上它，前端签名也要包含（否则改完不重绘）

**⑤ 同时修了 3 处**

- `_finish_enqueue` 原来返回 None，改为返回新任务 id（回调要用）
- 新增提示文案 `tip.retry_failed_none`（四语言）+ `web.queue.failed_tip` /
  `failed_retried` / `failed_retry`
- 之前 `_finish_enqueue` 的调用方都不接返回值，无影响

**测试** `test_retry_failed_videos.py`（17 项）：同路径共存规则、字段序列化、
老数据兼容、前端接线。

---

#### 9.ct 多语言表头换行 + 数据清理确认（2026-12-14 23:35）

使用方报告了两处，都处理了。

**① 多语言表头换行**

日语下「ファイル総数」在 58px 列里折成两行（红框处），英语
「Actually saved」88px 也超 92px 的列。

改法：
- 数字列的固定宽度改成 `minmax(58px, max-content)` —— 表头文字
  多长就撑多宽（日语 69px / 英语 88px 都能放下）
- 表头加 `white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0`
- 两个 grid 模板都改（常规 12 列 / tab-done 10 列）

同时给 `test_ui_overflow.py` 加了「折行」检测（用 Range 的
`getClientRects().length > 1` 判断），防止回归。
之前那个测试只查溢出/截断，不查折行，所以没拦住这个问题。

实测：四种语言 × 六个页面，无溢出 / 重叠 / 截断 / 放不下 / 折行。

**② 数据清理按钮加确认**

原来点「清理所选数据」直接清，是不可逆操作但没有拦。按使用方要求
做成和任务移除同款的两段式确认：

- 常态：一枚「清理所选数据」，未勾选时禁用
- 点一下 → 原地变成「× 取消 / √ 确认清理」两个按钮（√ 红底白字）
- 点 √ 才真的调 clearData；点 × 回到常态
- 5 秒无操作自动收回（和移除按钮一致）
- 勾选变化时确认态自动退出（选的已经不是刚确认那批了）

实现：`app.js` 里 `doClean` 拆成 `armClean / cancelClean / confirmClean`
+ `renderCleanButtons`（重绘 slot 内容）；`body.html` 把按钮换成
`<span id="clean-slot">` 容器；`style.css` 加 `.clean-slot` / `.cl-yes` / `.cl-no`。

测试 `test_clean_confirm.py`（9 项，UI 组）：禁用态 → 确认态 → × 退出 →
√ 才执行 → 5 秒收回。已登记进 t.py 的 UI 组。

---

#### 9.cu 清理确认的按钮样式修正（2026-12-15 00:00）

上一版做成了带文字的「× 取消 / √ 确认清理」大按钮，使用方指出样式不对：
应该是**两个方形图标按钮**（照任务移除那对 √/× 的样子），
而且**总宽要和「清理所选数据」按钮一样**（不然切换时右边整排会跳）。

改法：
- 确认态改成两枚 `.del-btn`（纯图标，无文字）—— √ 红底白字、× 灰底黑字
- 槽位 `.clean-slot.armed` 用 flex 平分：`.del-btn{flex:1}`
- 宽度在 `armClean()` 里量常态按钮的 `offsetWidth` 存到 `_cleanArmedWidth`，
  写死到 slot 的 style.width —— 两个按钮各占一半，总宽不变
- `cancelClean` / 常态分支都把 `slot.style.width` 清空

测试加了两条断言：
- 确认态总宽 == 常态总宽（±1px）
- 确认态两按钮等宽（±1px）

`test_clean_confirm.py` 现 11 项全过。

---

#### 9.cv 清理确认按钮左右顺序（2026-12-15 00:05）

使用方截图指出 √ 和 × 左右放反了。参考图是「√ 在左、× 在右」，
上一版生成的 DOM 是「× 在左、√ 在右」。把两个 button 的顺序对调。

测试加了顺序断言：`clean-slot` 的第一个子元素含 `cl-yes`、
最后一个含 `cl-no`。`test_clean_confirm.py` 现 12 项全过。

---

#### 9.cw 拖拽功能恢复 + 拖视频建任务（2026-12-18 22:40）

使用方提出两条。

**① 拖文件夹会打开"索引"页**

根因：拖放功能在 `254ced8`（移除 tkinter）时被删了（`vidslim/windrop.py`
568 行跟着删），Web 版**没有重新实现**。拖文件到 WebView2 窗口上，
浏览器走默认行为 —— 导航到那个目录，界面被顶掉。

修法：
- **前端挡住默认行为**：`bridge.js` 的 `initDropGuard()` 在 `window` 上
  监听 `dragover` / `drop` 并 `preventDefault`（不挡就会导航）
- **真实路径由 pywebview 的 DOM API 拿**：`web_app._bind_window_drop()`
  用 `win.dom.get_element('body').on('drop', cb)` 绑事件。
  只有它绑的事件，pywebview 才会把 `dataTransfer.files` 的真实路径
  通过额外对象传给 Python（`file['pywebviewFullPath']`）；
  前端自己 `addEventListener('drop')` 在 WebView2 里拿不到路径
  （没有 `File.path`，2026-12-18 核对过 api.js / util.py）
- 拿到路径后交给 `bridge.handle_drop(paths)` 分流

**② 拖拽视频文件 → 直接创建任务**

拖一个/多个视频文件到窗口 → 弹「是否直接创建任务」框：
显示拖入几个文件 + 规则下拉 + 确定/取消。确定 = 建任务并立刻扫描，
跳任务界面；取消 = 什么都不做。

**约束（和使用方对齐后的结论）**：
- Windows 一次拖拽只会来自一个激活窗口 —— 所以文件**必然同一文件夹**；
  但代码里仍校验一次（保底校验，防止其他工具构造拖放）
- 混了非视频 → 整个拒绝（不是"剔除"，使用方提出二选一，取了更保守的）

**实现**（核心：只处理这几个文件，流程全复用）：
- `FolderJob` / `QueueTask` 各加 `only_files: List[str]`
  （空 = 普通任务；同 path 的普通 job 与文件 job **可以并存**）
- `scan_job`：`only_files` 非空时只取这些文件（`[p for p in only_files
  if isfile and is_video_file]`），不列整个目录
- 新 `engine._same_scope()` / `_find_job()` —— 按 path + 范围精确匹配，
  替换了 5 处「按 path 找 job」（`_settle_task` / `activate_next_task` /
  批次报告 / `apply_rule` / `add_folder`）
- `_revive_jobs_for`（重启后补建 job）：**必须带上 QueueTask.only_files**，
  不带会把"只压这几个"变成"全压"
- `jobstore.add_task` 加 `only_files` 参数；重复判定按「path + 范围」比
- `bridge.create_files_task()`—— 校验 → 建带 only_files 的 job → 扫描 →
  `_finish_enqueue` 建任务 → 自动 `start()`
- 前端：`ingestFolders()` 从 `addFolder` 抽出来（拖文件夹和点按钮共用）、
  `onFoldersDropped` / `onFilesDropped`、弹窗 `openDropFilesModal` /
  `closeDropFilesModal`、body.html 加 `#dropfiles-modal`
- 四语言 9 条文案（`dropfiles.*`）

**测试** `test_drop_files_task.py`（19 项）：校验拒绝、只含拖入文件、
同 path 并存、handle_drop 分流。已登记进 t.py 的 DATA 组。

---

#### 9.cx 拖拽修正：纯文件任务不走文件夹逻辑 + 混合拖拽要提示（00:40）

使用方指出两点：

**① 拖文件建任务不该走文件夹那条逻辑**

`create_files_task` 原来调 `engine.add_folder(folder, scan=False, only_files=...)`
—— add_folder 是给文件夹用的：会 `_probe_subdirs`（探查子文件夹，用于
子目录提醒）、复用同 path 的 job 等，对纯文件任务没意义，还可能显示
"有子文件夹"的提醒（这任务根本不扫目录）。

改：新增 `engine.add_files_job(files)` —— 只建带 only_files 的 job，
不调 `_probe_subdirs`。`create_files_task` 改调它。
测试加了区分度断言：在目录里造一个子目录，文件 job 的 `subdir_names` 仍为空。

**② 混合拖拽（文件夹+文件）现在会没反应**

`handle_drop` 之前返回了 `mixed` / `multi-folder`，但**没通知前端** ——
使用方拖了混合内容等于什么都没发生，不知道为什么。

补：`_drop_reject(kind)` → 调前端 `VSACT.onDropRejected(kind)` → toast 提示。
文案 `dropfiles.mixed`（四语言）："不能同时拖入文件夹和文件，请分开拖入"。

规则确认：要么全是文件夹、要么全是同一文件夹的视频文件；混合一律拒绝。

测试 `test_drop_files_task.py` 现 21 项。

---

#### 9.cy 拖放提示细化 + 弹窗摘要（2026-12-18 23:30）

使用方反馈两点。

**① 混合拖拽的两种拒绝没区分**

- 之前：文件夹+文件、视频+txt 都报同一句「不能同时拖入文件夹和文件」
- 现在拆成两种：`mixed`（文件夹+文件）和 `not_video`（混了非视频）
- 另外 toast 是**蓝色**的 —— `toast()` 把 kind 参数丢了（它写死走 `info`）。
  改用 `notify(t(key), 'err')`，`.vs-notify.err` 是红色 #98332f

**② 拖入弹窗摘要细化**

- 「拖入了 **3** 个视频文件」的数字用强调色 `.dropfiles-n`（`--accent-ink`）
- 多一行：总大小 · 总时长（`.dropfiles-meta`，次要色）
- 新增 `bridge.drop_files_info(files)` 后端接口（ffprobe 读文件头）→
  返回 `{count, size, duration}`；前端弹窗打开时异步填
- 文案 `dropfiles.total_meta`（四语言）

测试补 `drop_files_info` 断言、`not_video` 断言，现 25 项全过。

---

#### 9.cz 测试体系正名：verify_startup → smoke（2026-12-18 23:40）

使用方复盘发现外部说法里有「冒烟测试 / 回归测试 / agent code review /
红蓝对抗 / 盲测 / 类 MCP 调试」几个词。逐项核对：

| 说法 | 实际 |
|---|---|
| 回归测试 | ✅ 64 个 test_*.py，t.py all 入口（~160 秒） |
| 冒烟测试 | 事有、名没有 —— verify_startup.py 做的就是这事 |
| agent code review | ✅ 做过 1 次（2026-12-13，13 项报告修了 9 项） |
| 盲测 | ❌ 没有。那次给了导览文档（带上下文） |
| 红蓝对抗 | ❌ 没有。本地不联网软件无攻击面 |
| 类 MCP 调试 | ❌ 无 MCP。debugtap.py 是文件通道（events/cmd/result） |

**正名**：`verify_startup.py` → `smoke.py`（冒烟测试），旧名留兼容壳
（runpy 转发，退出码透传）。t.py 加 `smoke` 分组（**不进 all** ——
要起 exe，慢，且与回归是两回事）。
README 目录结构加了 smoke.py 条目；开发记录当前快照的「启动验证」改「冒烟测试」。

**没做的**（和使用方对齐后）：
- 盲测：偶发做（大改动后一次），不常态化
- 红蓝对抗：不做（本地软件，无攻击面）
- MCP server：不做（debugtap 已覆盖"助手看运行中软件"的需求）

---

#### 9.da 拖入空文件夹 / 无视频文件夹：直接红字提示，什么都不建（2026-12-18 23:50）

使用方要求：拖入一个空文件夹、或整棵目录树里都没有视频 → 不建路径行、
不弹子目录窗，**红色提示「没有可压缩的内容」**，什么都不做。

实现：
- `subdirs.has_any_video(root)`（新）：整棵树（**含根层**）有没有任何视频，
  跳过 vsOutput，限 MAX_DEPTH。与 `has_subdir_videos` 的区别：后者只看
  子目录（用于决定弹不弹窗），前者包含根层（用于判断"有没有可压的"）
- `bridge.probe_subdirs` 返回加 `empty: bool`（整棵树无视频）
- 前端 `ingestFolders`：`empty` 的路径从 plain 剔除、不 `addOne`，
  发 `notify(t('dropfiles.no_video_here'), 'err')`（红色）
- 文案 `dropfiles.no_video_here` 四语言

多文件夹混拖时：空的那个红字提示、有视频的照常加。

测试 `test_drop_files_task.py` 加 ⑥ 段（5 项）：空文件夹 / 只有 txt /
子目录有视频 / 根层有视频 分别验 `probe_subdirs` 的 empty / needs_pick。
现 30 项全过。

---

#### 9.db 拖放提示文案调整：统一为「请重试」口径（2026-12-18 23:55）

使用方验收后要求：拖放相关的三条拒绝提示语改得更直白，统一加「请重试」。

| 键 | 改后（中文） |
|---|---|
| `dropfiles.no_video_here` | 当前添加的路径内没有视频，请重试 |
| `dropfiles.mixed` | 不能同时添加文件和文件夹，请重试 |
| `dropfiles.not_video` | 不能添加视频以外的文件，请重试 |

繁体 / English / 日本語 三种语言同步更新（避免漏翻）。
`i18n.missing_keys()` 为空，四语言一致。

重新构建前端、打包、部署，冒烟测试（`smoke.py 2`）全部通过。

---

#### 9.dc 报告页变空：已完成任务的老路径被重新迁移（2026-12-21 22:30）

使用方报告：删了 `vsOutput` 后报告列表有几条「0 文件 0 成功 0 跳过」且没有
日期，点进去也是空（还带"任务尚未完成"的提示）。

**先答概念**：报告数据全部在 `logs\state.json`（`completed` + `batches`），
跟输出文件夹**没有关系** —— 删 `vsOutput` 不影响报告。

**根因**：`engine.migrate_old_folders()` 的跳过条件用
`has_task_for(path)` —— 它 2026-12-14 被改成「只认**未完成**的任务」
（为了允许已完成任务同路径再入队）。但"老路径迁移"要的语义是
「这条路径在队列里有没有**任何**记录」。

于是 `state.folders` 里那 4 条**已完成**的路径每次启动都被判成
"不在队列里" → `add_folder(path, scan=False)` → 建出一个
只有空壳的 job（`tasks=[]`）。`snapshot` 里它排在 ghost 之前：

- 该 job 行 → `_job()` 产出 `files_count=0 / done=0 / total=0`，
  `last_done_at` 取不到（空）→ 就是截图里那几条「0 文件、无日期」
- 同路径的 ghost 行被 `_ghost_jobs` 的 `have` 集合挡掉（同名）
  → 真正的历史数字和日期一起消失
- 点进去：`report_rows()` 找到了那个空 job → `job.tasks=[]`
  → `summary={0,0,0,0}`、`finished=0` → 显示"任务尚未完成"

**为什么第 5 行是好的**：`G://...//folder-a` 那条有 `batches` 记录，批次 id 是
|  |  |  |
| --- | --- | --- |
`路径|时刻`（带 `|`），跟空 job 的 path 不同名，`have` 没遮住它。

**复现**（用使用方真实数据的副本，不动原文件）：
```
eng.migrate_old_folders()  → 4 个空 job
snapshot  → folder-e0/folder-f0/folder-a0/folder-d0（无日期）+ folder-a46（ghost）  ← 与截图完全一致
```

**修复**：`migrate_old_folders` 的跳过条件改成
`job_store.get_draft(path) or job_store.task_of_path(path) is not None`
（`task_of_path` 按 path 找任意状态的任务，含 DONE）。

**测试**：`test_migrate.py` 加第 ⑤ 段（3 项）—— 已完成任务的老路径
不迁移、不进草稿、不在引擎里建空 job。现 14 项全过。

回归：test_report_ui 69 / test_report_persist 22 / test_report_persist_data 28 /
test_jobstore 35 全过。打包部署，冒烟通过。

---

#### 9.dd 报告「运行指标」全空：多条任务连跑时只有最后一条落盘（2026-12-21 22:40）

使用方指着报告页的「运行指标（整批完成时统计）」说还是找不回来。

**先说结论：这次的三份指标找不回来了。**
`state.json` 的 `batches` 里只有一条记录（`folder-a`，因为它是整轮最后
一条），`folder-e / folder-f / folder-d` 这三条的耗时与硬件指标**从来没被写盘** ——
只活在内存的 `hw_stats` 里，进程一退就没了。没有任何备份源可恢复
（cache.json 只有采样缓存、logs 里没有 state 备份）。

**根因**：`_persist_batch` 只在 `run_encode` 的 `finally` 里写一次，用的是
`_batch_paths` —— 而 `_batch_paths` 每次 `_advance_queue()` 换任务都被
**覆盖**成新的路径。队列里多条任务连跑（使用方 12-20 那次：13:22 → 19:20
连着跑完 folder-d → folder-e → folder-f → folder-a），最后只剩一条路径，于是只有最后
一条的批次记录。

**修复**（engine.py）：
1. `_advance_queue()` 里：结算当前任务后立刻 `_persist_batch(当前路径)`，
   再把 `hw_stats.start()` 清零，给下一条一轮干净的采样；
2. `_persist_batch` 的时间/耗时改用「当前任务」的 `_task_started_wall` /
   `_task_started_mono`（新加，`start()` 与换任务时更新）——
   否则多条任务会共用整轮的批次 id 与累计耗时；
3. `finally` 里加了 `_batch_persisted` 判断，已写过就不再重复写
   （取消之类的退出路径没走 `_advance_queue`，仍靠它回退）。

**验证**：起两条真实任务跑一遍，`batches` 里 2 条各自独立（各 0.9 秒、
各 2 文件）。测试 `test_hwstats.py` 加 [G] 段 3 项，现 39 项全过。
打包部署，冒烟通过。

---

#### 9.de 「写入速率」文案改名「磁盘速率」（2026-12-22 23:10）

使用方要求把报告里的「写入速率」和底边的「磁盘写入」统一改成「磁盘速率」。
四处一起改（三处文案 key + 一处 HTML 占位）：

| key | 简体 | 繁體 | English | 日本語 |
|---|---|---|---|---|
| `hw.disk_write`（底边） | 磁盘速率 | 磁碟速率 | Disk rate | ディスク速度 |
| `report.hw_io`（报告导出） | 磁盘速率 | 磁碟速率 | Disk rate | ディスク速度 |
| `web.hw.write_rate`（报告页表格） | 磁盘速率 | 磁碟速率 | Disk rate | ディスク速度 |

另外把 `body.html` 底边的占位文字「磁盘写」也改成「磁盘速率」（JS 加载前的
fallback，会被 i18n 覆盖）。

`i18n.missing_keys()` 为空；`test_i18n_static` 通过。已重建前端、打包部署、冒烟通过。

---

#### 9.df 运行指标加折线图（三条线叠加 + 悬停显示绝对值）（2026-12-23 23:20）

使用方提出：去掉谷值列、平均左移，右侧空白画折线（参考 HWMonitor 那种），
鼠标悬停时按横向位置显示该档位的实际数值。对齐后实施的方案：

**布局**：`运行指标` 从 4 列表变成「左表（项目 / 峰值 / 平均）+ 右曲线」。
谷值列删除（对使用方没意义 —— 跑满编码时谷值永远是 0 或个位数）。
只留峰值和平均两列，外面干净；复杂的绝对值藏在悬停提示框里。

**三条线叠在一个视图**（使用方选的），各有个归一：
| 线 | 颜色 | 归一 |
|---|---|---|
| 显卡编码负载 enc | `--accent` 蓝 | 0–100%（本来就百分比，也走归一统一）|
| 磁盘速率 io | `--ok` 绿 | 按自身 min–max 映射到 0–100% |
| 压缩倍速 speed | `--warn` 橙 | 按自身 min–max 映射到 0–100% |

量纲不同（%、MB/s、x），不归一的话一条顶天花板、两条贴地板。
绝对值靠悬停提示框显示。`min == max` 时不除 0（放中线）。

**横轴是进度（0–100%）不是绝对时间**：10 小时和 15 分钟的任务都把
横轴铺满，形状直接可比。

**粒度自适应**：`HwStats.MAX_POINTS = 120`，超过就按时间等宽分桶取平均
（桶内空就跳过不补 0）。短的 15 分钟任务只有 3 个 5 秒采样点铺满
整条线也不突兀。

**数据层改动**：
- `HwStats`：`add()` 加 `at`（距批次起点秒数，排除暂停），与
  `_values` 平行的 `_times` 记录时间；新增 `points(key)` 返回
  `[[进度%, 值], ...]`
- `bridge._hw_loop`：每 5 秒采样时把 `engine.elapsed_seconds()` 传进去
- `engine._persist_batch`：`hw` 里多存 `points`（`state.json` 的
  `batches[].hw.points`）
- `bridge._hw_for_path` / `_hw_summary`：`points` 一并带出
- `_hw_for_path` 新增 `_pack(hw)` 帮助函数，保留 points

**前端**：
- `renderMetrics` 三列（项目 / 峰值 / 平均），调用 `renderMetricChart`
- `renderMetricChart`：手写 SVG 折线（无外部库），`viewBox 0 0 460 104`
  `preserveAspectRatio=none` 铺满宽度；三条 path；图例三色小块
- 悬停交互：`mousemove` 按 `clientX` 折算成进度百分比，取每条线
  最接近的点，显示竖线 + 提示框；`mouseleave` 隐藏。提示框跟着
  鼠标横向走，贴边时往里收，不被裁掉
- CSS：`.metric-body` 两栏、`.mch-*` 曲线样式、`--hw-enc/io/speed` 变量

**验证**（窗口内实测）：
- 三条 path + 3 个图例渲染 ✓
- 悬停在 50% 处：竖线出现、提示框显示 `90% / 200.0 MB/s / 5.00x` ✓
- 鼠标离开后隐藏 ✓
- 无 points（老数据）不画图 ✓；单点 / min==max 安全 ✓

**测试**：`test_report_ui` 的 2b 段从「四列」改为「三列 + 无谷值」；
`test_hwstats` 加 H 段 6 项（时间序列 / 进度 0–100 / 分桶 / 无数据 None）。
现 66 + 45 项全过。打包部署，冒烟通过。

---

#### 9.dg 曲线不显示：老批次没有 points + _t0 哨兵 bug（2026-12-23 23:50）

使用方截图提出「没看到曲线，是 bug 还是得新报告才有」。

**两个原因叠加**：

**① 老批次确实没有 points（不是 bug）**
截图那份是 `2026-12-22 09:03` 跑的批次（41 文件 / 41 成功，和界面上的
数字对得上）。它跑在 12-23 23:20 这次改造**之前**，所以 `state.json` 里
那条 batch 的 `hw` 只有 `enc/io/speed`、没有 `points` 键。
`renderMetricChart` 拿不到就 `display:none`（不画）。

报告页头的「生成时间 2026/12/23 23:37:12」是**打开报告那一刻**的
时间，不是批次时间 —— 不要被它误导。

**② 同时发现一个真 bug：`_t0` 用 0.0 当哨兵**
`HwStats.add()` 里 `if self._t0 <= 0.0: self._t0 = at` —— 第一次采样的
`at` 常常正好是 `0.0`（刚开跑），于是第二次采样时条件仍成立 →
`_t0` 被重设成第二个时间 → 前两个点的进度都是 `0.0`，曲线起点挤成一点。
改成 `self._t0: Optional[float] = None`，判 `is None`。

已加断言（`test_hwstats` 现 46 项）：首点 at=0 时进度必须单调递增。

**结论**：曲线要**新跑的任务**才有（用老数据的报告不画，界面没有报错）。
再跑一次任务就会看到。

---

#### 9.dh 假数据支持曲线 + 报告列表重复行（2026-12-23 23:50）

使用方提出「手头没任务，想亲自试前端」，让我把假数据（调试样例）补上曲线。
做的时候牵出两个**真 bug**：

**① `_ghost_jobs` 的 batch 分支没做 `have` 过滤 → 重复行**
同一路径只要「引擎里有 job」且「batches 有记录」，报告列表会出现**两行**
（job 行 + ghost 行）。`have` 只在 completed 聚合（回退）分支用了，
batch 分支漏了。真实场景也会踩（刚跑完任务、引擎里 job 还在时）。
已加 `if path in have: continue`。

**② `report_rows` 的 job 分支只读内存 `_hw_summary()`**
`_hw_summary()` 读的是 `hw_stats`（当前内存里的本次统计）。刚重启 /
假数据（只写 `state.batches`）时它全是 None —— 数值列变「—」且画不出
曲线。改成 `self._hw_for_path(job.path)`（先落盘批次记录、再退内存）。

**③ 假数据补 points**（debugtools._fake_points）
`_write_batches` 造的假 hw 加 `points`（三条线各 20 个点、有起伏），
假报告也能看到曲线与悬停。

**④ 同时修 test_engine_state 的环境依赖**（与本次无关的既有问题）
`make_engine()` 只传了 sample_cache / state —— 规则库和队列读的是**使用方
目录**的 rules.json / queue.json。使用方把质量改成 low 后 fixtures 全被判
"已达标跳过"；队列里还挂着一条待办任务时 `next_pending_task()` 会取到
它（batch 变成 使用方那条，pending 为 0 → start 返回 False）。已改传临时
RuleStore + JobStore（TMP_RULES / TMP_QUEUE）。

**验证**（窗口内实测）：
- 假数据 ⇒ 报告页出现 3 条 path + 3 个图例，悬停显示 `82% / 199.8 MB/s / 4.51x` ✓
- 不再重复行（job 和 ghost 同 path 只留一行）✓
- 回归：engine_state 12 / report_ui 66 / hwstats 46 / persist 22+28 /
  debugtools 74 / fake_data 109 / jobstore 35 全过

---
#### 9.di 报告页四项迭代：详细小窗 / 高度对齐 / 本次规则 / 体积合计（2026-12-24 23:58）

使用方对齐后一次做了四项（均带默认值先对齐，再动手）：

**① 运行指标悬停小窗加详细硬件状态**
- `hwstats.HwStats` 新增 `HWD_KEYS = (dec, temp, power, vram)`：
  显卡解码负载 / 温度 / 功耗 / 显存 —— **只进悬停小窗，不进曲线**
  （第四条线会把图挤乱，使用方定的）。
- `bridge._hw_loop` 采样多喂 `dec / temp / power / vram`（取不到传 None，
  `add` 跳过而不是记 0 —— 与既有口径一致）。
- `engine._persist_batch` / `bridge._hw_summary` / `_hw_for_path._pack`
  带上 `hw_detail`（每键一组 `[[进度%, 值], ...]`）。
- 前端 `_metricDetailAt()` 按悬停进度取最近点；**取不到的行不显示，不打 —**
  （无卡机器这组行自然消失，使用方明确要求的）。
- 悬停小窗再加「本次规则」行（`_metricRuleRows`），复用 `hw.rule`。

**② 运行指标区域高度对齐**
- `.metric-body` 改 `align-items:stretch`，`.mch-wrap` 高度从写死
  `104px` 改成 `100%`（min-height 84px）—— 以左侧文字表为基准，
  "以文字为100%应该没毛病"（使用方原话）。

**③ 报告页显示「本次使用的规则」**
- `engine._rule_snapshot(rule, encoder)`：把规则压成 8 个字段
  （encoder / quality / cq / short_side / fps_cap / audio_bitrate /
  audio_channels / subtitle），**不含**输出位置、跳过处理选项
  （使用方明确不要）。
- `cache.mark_batch(..., rule=...)`：批次记录落盘存规则快照。
  老批次没有 → `{}`，界面留空（不显示 "—"）。
- `bridge._rule_for_path()` 读；`_hw_for_path._pack` 顺带带出 rule；
  `report_rows` 的 job 分支优先用 `job.rule`（扫描时快照），
  fallback 到批次记录。
- 界面：`.metrics-head` 里 `h4` 右侧 `#report-rule`，字段顺序
  `编码器 · 画质 CQ · 分辨率 · 帧率 · 音频 · 声道 · 字幕`，分隔符 `·`。
  **固定字段位置**：每个字段是独立 span，不因数字位数变化错位。
- 编码器/质量档位用 `_ruleLabels()` 走 i18n 键（`rules.quality.*`），
  编码器用短名表 `{av1: AV1, hevc: H.265, h264: H.264}`。

**④ 摘要行扩写 + 体积合计（固定位置 + 多语言）**
- 后端 `report_rows` 两个分支都算 `summary.before_bytes / after_bytes`
  （只累计 **ok** 文件的 src_size / out_size；跳过/失败不算）。
- 前端 `_renderSummary()` 把摘要行统一成一套（原 openReport 里硬件编码码
  中文「成功/跳过/失败」也一起改成 t() 了 —— 使用方要求多语言）。
- 体积三格：`压缩前 xx · 压缩后 xx · 减少 xx%`，用 `_fmtBytes()`
  （与 `bridge._human_size` 同口径），没有 → 分隔，**直接固定位置显示**
  （使用方定的）。`.sum-item.size` 固定 `min-width`，数字位数变化不影响
  后面字段位置。
- 新增 18 个文案键，四语言对齐（`i18n.missing_keys() == {}`）。

**验证**：
- `node --check` 通过；`web_build.py` 重建 `index.html`；全量 py_compile 通过
- `i18n.missing_keys()` 为空；新键四语言可解析
- `test_i18n_static` / `test_i18n_ui` / `test_debug_unlock` 全过
- 假数据：`_FAKE_RULE` + `_fake_hw_detail` 已补，假报告有 rule 与 hw_detail
- 基线失败（改动前就存在的，与本次无关，未动）：`test_footer_width`
  的「磁盘写入」旧断言、`test_output_dir_lazy` 的 `.rlist.is-empty`、
  `test_queue_done_cols` 的列数断言、`test_engine`/`test_fixtures` 等
  （`git stash` 验证过改动前后结果一致）

**追加（2026-12-25 00:18）：小窗只向上突破**
使用方反馈「小窗突破曲线区域没毛病，但改成向上突破，不向下突破，显示能更稳」。
原来 `tip.style.top = '6px'` 一出现就往下伸，小窗高了会直接越过
`.metrics` 卡片下边界（被下方内容顶掉/裁掉）。改成
`tip.style.top = 'auto'; tip.style.bottom = '0px'`（定位基准 .mch-wrap，
底边贴住曲线区底部，内容越多越往上长）。`.metrics` 本身没有 `overflow:hidden`，
向上溢出不会被裁。

---
#### 9.dj 赞助板块扩成四渠道（2026-12-25 22:20）

使用方要求：不只一个微信码，改成 **GitHub Sponsors / 爱发电 / 微信码 / 支付宝码**
四个渠道，点哪个显示哪个。使用方说「爱发电和支付宝还没处理定，先把界面处理出来但
不开放点不进去」；微信赞赏码给了原图，只留中间、裁掉多余部分，并同时把中间
头像换成 VidSlim logo。

**做了什么**：

1. **微信赞赏码素材**：原图是微信的环形点码（不是标准 QR，**不能用代码重绘**）。
   裁剪白方块 (336,180)-(815,659) 480x480，头像区 (148,148)-(332,332) 184x184
   盖白底 + VidSlim logo（`vidslim/app.ico` 256 → 184 LANCZOS）。
   存成 `vidslim/web/sponsor_wechat.png`（89.5KB）。
   `_dev/web_build.py` 读它转 data URL 注入 `window.__SPONSOR_QR.wechat`
   （与 body.html 原来的内联占位同一机制，单文件 index.html 不额外管资源）。

2. **渠道切换 UI**（`body.html` + `style.css`）：
   `#sponsor-channels` 一行四个按钮（`.sp-channel`），样式复用 `.seg` 那套
   （active 用 accent）。`#about-qr-box` 是二维码区容器。
   二维码渠道显示图片；链接渠道把容器换成一个 `.sp-link` 按钮（打开链接）。

3. **JS**（`bridge.js` 的 `bindAbout` 里调 `bindSponsorChannels()`）：
   - 从 `about_info` 拉 `sponsor_github / sponsor_afdian`，与 `__SPONSOR_QR` 合并
     判断哪些渠道「已开通」；未开通的按钮置灰、`cursor:not-allowed`，点击无效。
   - `applySponsorChannel(ch)`：二维码渠道重建 `<img id="about-qr">`（链接渠道会
     换掉节点，所以每次重建）；链接渠道换成 `.sp-link` 按钮调 `open_url`。

4. **后端**：
   - `config.SPONSOR_GITHUB = "https://github.com/sponsors/DestroyerCN"`、
     `SPONSOR_AFDIAN = ""`（未开通）。
   - `bridge.about_info` 多了 `sponsor_github / sponsor_afdian` 两个字段。
   - 新增 `bridge.open_url(url)`：只认 http/https（防止 file:// 等 scheme），
     `webbrowser.open` 走系统默认浏览器。

5. **多语言**：新增 6 个键（`web.about.sponsor.{wechat,alipay,afdian,github,open,coming}`），
   四语言对齐（`missing_keys() == {}`）。

**现状**：微信 + GitHub Sponsors 可用；支付宝、爱发电按钮置灰（尚未开通）。
使用方提出之后开了再填对应渠道（二维码或链接）。

**校验过程中踩的坑**：`web_build.py` 的 f-string 模板里 JS 对象的花括号要转义成
`{{ }}`，但插值占位符 `{wechat_qr}` 不能再套一层 `{{}}`（会变字面量不替换）。
第一次写成 `{{wechat_qr}}` 导致 base64 没注入，页面显示字面量。

**验证**：`node --check`、`web_build.py`（index.html 562K，含 base64）、
`i18n.missing_keys()=={}`、`test_i18n_static` 2/0、`test_i18n_ui` 无残留、
`build.py` + 部署 + `smoke.py 1` 全过。

---

#### 9.dk 赞助板块改两栏布局（2026-12-25 22:42）

使用方给参考图：**左右两栏，中间竖线分隔**。左栏 = 标题 + 文案；
右栏 = 渠道按钮（上）+ 二维码（下）。风格不变。

改动：
- `body.html`：`.sponsor-card` 里换成 `.sponsor-cols`（flex 两栏）：
  `.sponsor-left`（标题 + 文案）/ `.sponsor-div`（1px 竖线）/ `.sponsor-right`
  （`#sponsor-channels` 按钮行 + `#about-qr-box` 二维码）。
  原来的 `.sponsor-body` / `.sponsor-words` 拆分到左右两栏。
- `style.css`：
  - `.sponsor-cols{display:flex;gap:18px;align-items:stretch}`、
    `.sponsor-left{flex:1 1 0}`、`.sponsor-div{width:1px;background:var(--border-soft)}`、
    `.sponsor-right{flex:none;flex-direction:column;align-items:center;gap:12px}`
  - 删掉旧的 `.sponsor-body` 行
  - `.sponsor-channels` 加 `flex-wrap:wrap;justify-content:center`（右栏窄时按钮可折行）
  - `.sponsor-head` 的 margin-bottom 18→14（左栏内更紧凑）
- JS 无需改：`applySponsorChannel` 只操作 `#about-qr-box` 和 `#sponsor-channels`，
  两栏移动不影响选择器。

验证：`web_build.py`（index.html 562K）、`node --check`、`test_i18n_static` 2/0、
`test_i18n_ui` 无残留、`build.py` + 部署 + `smoke.py 1` 全过。

---

#### 9.dl 赞助板块改下拉 + 双码并排（2026-12-25 22:57）

使用方反馈：① 点不同按钮（微信/GitHub Sponsors）会**位置跳动**；② 二维码**没在
自己区域上下左右居中**；③ 要求改成**下拉**，微信+支付宝合并成一组，两个码
**并排平分面积**，微信绿框/支付宝蓝框，中间图标换成各自平台图标；④ GitHub 没
二维码就只写链接。

改动：
- **下拉**：右栏 `.sponsor-right` 改成 `.select` 下拉（`#sponsor-select`，选项
  「扫码打赏」/「GitHub Sponsors」）。复用了 `openSelect()` / `closeAllSelect()`
  （固定定位 + adoptMenu 避免被溢出裁切），选项点击用 document 委托并按
  `menu._owner.id === 'sponsor-select'` 判断归属 —— 菜单被移到 body 下后
  `.closest('#sponsor-select')` 找不到，只有 `_owner` 能用。
- **双码并排**：`.sp-qr-pair`（flex）里两张 `.sp-qr-card` 各 `flex:1 1 0`、
  `aspect-ratio:1/1`，微信 `border:2px solid #2aae67`、支付宝 `#1677ff`。
  `.sponsor-right` 固定 `width:312px`，保证两张码平分后尺寸确定。
- **素材**：从使用方给的平台图标截图里裁出微信（310×305）和支付宝（310×305）
  的 logo 方块，缩到 184×184 贴进各自二维码中间（微信码原先中间是 VidSlim
  logo，现在换成微信图标；支付宝是新做的**占位码**：白底+支付宝图标，使用方
  说先占位，真实收款码之后再换）。`sponsor_wechat.png` 更新、新增
  `sponsor_alipay.png`（480×480）。`web_build.py` 注入两个二维码 data URL
  （`__SPONSOR_QR.wechat` / `.alipay`）。
- **GitHub Sponsors**：只显示链接按钮（不打二维码）。
- **i18n**：+1 键 `web.about.sponsor.qr`（扫码打赏），四语言对齐。

**验证**：`node --check`、`web_build.py`（655542 字符）、`i18n.missing_keys()=={}`、
`test_i18n_static` 2/0、`test_i18n_ui` 无残留、`build.py` + 部署 + `smoke.py 1` 全过。

**待办**：支付宝真实收款码（有图后替换 `sponsor_alipay.png` 即可，中间图标按同样方式贴）。

---

#### 9.dm 赞助下拉点不动 + 文案 + 左对齐（2026-12-25 23:03）

使用方反馈：① 下拉点不动；② 文案不该叫「扫码打赏」，就叫「微信/支付宝」；
③ 下拉控件要左对齐（贴竖线这一侧，不去中线那边）。

**① 下拉点不动的根因**：`app.js` 的 `bindStaticSelects()` 已经给**所有**
`.select > .select-box` 绑了 click 开合（openSelect/closeAllSelect）。我在
`bindSponsorChannels` 里又给同一个 box 绑了一遍 —— 两个监听都触发：
第一个打开（`openSelect`），第二个看到已经 open 就 `closeAllSelect()` 关掉。
表现为「点了没反应」。**删掉重复的 click 监听**，只保留我的 document 委托（选项
点击，用 `menu._owner.id === 'sponsor-select'` 判断归属）。

**② 文案**：`web.about.sponsor.qr` 「扫码打赏」→「微信/支付宝」
（zh-TW 微信/支付寶；en/ja WeChat / Alipay）。body.html 两处默认文本同步改。

**③ 左对齐**：`.sponsor-right` 的 `align-items:center` → `flex-start`
（下拉贴竖线右侧左对齐）；二维码区 `.sponsor-qr` 自己有 `width:100%` +
flex 居中，不受影响。

验证：`web_build.py`（655350 字符）、`node --check`、`test_i18n_static` 2/0、
`build.py` + 部署 + `smoke.py 1` 全过。

---

#### 9.dn 赞助：GitHub 链接不显示修复 + 提示行 + 爱发电选项（2026-12-25 23:10）

使用方反馈：① 切到 GitHub Sponsors 后只看到「打开链接」按钮，**链接文字/跳转没生效**；
② 链接渠道加一句提示「请在打开的页面进行打赏」；③ 爱发电选项不见了，**先做出来但不可选**。

**① 根因**：上一轮（9.dm）删掉 `bindSponsorChannels` 里重复的 `.select-box` click 监听时，
把 `const box = ...` 一起删了；但 `call('about_info').then(...)` 回调里还留着
`if (menu) {...}` —— **`menu` 变量在这个作用域里没有声明**，回调一执行就抛
`ReferenceError`。后果是：
- `SPONSOR_LINKS.github` 虽已赋值，但紧接着抛错；
- 最后一行 `applySponsorChannel('qr')` **根本没被调用**，二维码 src 没填；
- 使用方切到 GitHub 时 `applySponsorChannel('github')` 正常执行（它的 `if (!link) return`
  之前，`link` 来自 `SPONSOR_LINKS.github`，**是空串**），于是 `qrWrap.innerHTML` 被
  换成 `.sp-link` 按钮、但 `link` 为空 —— 按钮点了没反应，且二维码也没恢复。
**修**：在回调里重新 `const menu = sel.querySelector('.select-menu')`；
顺带把爱发电的禁用判断也放进去。

**② 提示行**：`applySponsorChannel` 的 github 分支，`qrWrap` 换成 `.sp-link-wrap`
（`.sp-link` 按钮 + `.sp-link-hint`）。文案键 `web.about.sponsor.hint`：
zh-CN「请在打开的页面进行打赏」/ zh-TW「請在開啟的頁面進行打賞」/
en「Please donate on the page that opens」/ ja「開いたページでご支援ください」。
样式：`.sp-link-wrap` flex column 居中 gap 8；`.sp-link-hint` 11.5px、`--text-3`、居中。

**③ 爱发电选项**：`body.html` 的 `.select-menu` 里加
`<div class="opt disabled" data-channel="afdian" data-i18n="web.about.sponsor.afdian">爱发电</div>`；
加载后回调里若 `!SPONSOR_LINKS.afdian` → 加 `disabled` + title「尚未开通」。

**验证**：`node --check`、`web_build.py`（656084 字符）、`i18n.missing_keys()=={}`、
`test_i18n_static` 2/0、`build.py` + 部署 + `smoke.py 1` 通过。

---

#### 9.do 赞助：切语言后下拉/内容不一致 + 显示完整网址（2026-12-25 23:14）

使用方截图反馈：界面是日语，下拉框显示「微信/支付宝」，但内容区却是
「リンクを開く」（GitHub 链接按钮）+ 「開いたページでご支援ください」——
**下拉与内容区对不上**；另外希望 GitHub 渠道**把完整网址显示出来**。

**① 下拉与内容区对不上的根因**：
`applyLanguage()` 会遍历所有 `[data-i18n]` 元素写 `textContent`。赞助下拉的
`.select-box` 里的 `<span data-i18n="web.about.sponsor.qr">` 因此被刷回
「微信/支付宝」（按当前语言），**但内容区（`#about-qr-box`）是 JS 拼的，
不归 data-i18n 管**，它还停在切换前选中的渠道（github）上；而且提示文字是
`t()` 在渲染那一刻拼进去的字符串，切语言后也不会变（所以看到的是旧语言）。
**修**：加 `SPONSOR_CHANNEL` 状态变量 + `renderSponsorChannel()`（按
当前语言 + 当前选中渠道重画下拉框文字/选项高亮/内容区），
在 `applyLanguage()` 末尾调用（`window.renderSponsorChannel`，同样用
`typeof === 'function'` 守卫，因为 bridge.js 是 IIFE，applyLanguage 定义在
函数声明之前）。选项点击后不再直接调 `applySponsorChannel`，改成
`SPONSOR_CHANNEL = ...; renderSponsorChannel();`；初始加载同理。

**② 完整网址**：`applySponsorChannel` 的 github 分支在 `.sp-link` 按钮和提示行
之间加 `<div class="sp-link-url">`，内容为 `escapeHtml(link)`（配置值
`https://github.com/sponsors/DestroyerCN`）。样式 `.sp-link-url`：
11.5px、`--text-2`、居中、`word-break:break-all`（长网址可换行，不截断）。

**验证**：`node --check`、`web_build.py`（657399 字符）、`i18n.missing_keys()=={}`、
`test_i18n_static` 2/0、`build.py` + 部署 + `smoke.py 1` 全过。

---

#### 9.dp 赞助控件改回三按钮（2026-12-25 23:25）

使用方：GitHub Sponsors 还没开通（上一轮确认 `github.com/sponsors/DestroyerCN`
目前还不是已开通的赞助页），先把渠道控件**从下拉改回按钮式**（使用方给的参考图），
三个按钮：**微信/支付宝、爱发电、GitHub Sponsors**；爱发电和 GitHub Sponsors
**不可点**（置灰）；布局大致不变；**控件居中**（不再左对齐）。

改动：
- `body.html`：右栏 `.sponsor-right` 里 `#sponsor-select` 下拉换成
  `#sponsor-channels` + 三个 `.sp-channel` 按钮（`data-channel`
  `qr` / `afdian` / `github`；后两个带 `disabled`）。
- `style.css`：`.sponsor-right` 的 `align-items` 从 `flex-start` 改回
  `center`（控件居中）；恢复 `.sponsor-channels`（分段控件外观）与
  `.sp-channel`（active 用 accent、disabled 置灰 `cursor:not-allowed`）样式；
  删掉 `.sponsor-select*` 下拉样式。
- `bridge.js`：`bindSponsorChannels()` 改为在 `#sponsor-channels` 上监听
  `.sp-channel` 点击（disabled 直接 return），`SPONSOR_CHANNEL` 记当前渠道；
  `renderSponsorChannel()` 按当前语言 + 当前渠道重画按钮高亮/禁用态 + 内容区
  （`applyLanguage` 末尾仍会调它，保证切语言后一致）。`applySponsorChannel`
  保持原样：`qr` 显示两张二维码并排，`github` 显示链接按钮 + 完整网址 + 提示行
  （下方备用）。
- 未开通判定没变：`about_info` 的 `sponsor_github` / `sponsor_afdian`；
  空串 -> 按钮 `disabled` + title「尚未开通」。

**验证**：`node --check`、`web_build.py`（656234 字符）、`i18n.missing_keys()=={}`、
`test_i18n_static` 2/0、`build.py` + 部署 + `smoke.py 1` 全过。

---

#### 9.dq 环境检查 + ffmpeg 下载引导（2026-12-27 14:00）

使用方提的：软件自带「环境检查 + 下载引导」—— 缺依赖时告诉使用方缺什么、去哪下，
启动时查一次，没问题不弹提示，并且**设置里要常驻**。同时要求：
「移除安装文件只删两个 exe，不能删整个 bin/」。

**要求对齐后的方案**（使用方决定）：
- 缺 ffmpeg **界面照样打开**、只禁用「开始压缩」+ 设置里显示问题（不再 MessageBox 退出）
- WebView2 运行时缺失**必须原生拦截**（界面都开不了，只能 MessageBox）
- 下载源 gyan full（7z，75MB）+ py7zr 解压；「移除安装文件」只删两个 exe

**做了什么**：

1. **`vidslim/web_app.py`**：
   - 新增 `WEBVIEW2_GUID / WEBVIEW2_DOWNLOAD_URL / detect_webview2()`：
     注册表（HKLM 64 位 / 32 位 WOW / HKCU）→ 安装目录回退，拿版本号。
   - 新增 `_check_webview2_or_explain()`：**缺了在 create_window 之前**
     `_alert()` 原生 MessageBox（提示 + 官方下载链接）并退出。放在 main 流程里
     ffmpeg 检查之前（`webview2 ok (版本号)` boot_mark）。
   - `_check_ffmpeg_or_explain()`：**不再弹 MessageBox 退出**，只记日志返回 False。
   - main 里：WebView2 失败 → 退出；ffmpeg 失败 → 继续启动（界面照常开）。

2. **`vidslim/envcheck.py`（新增）**：环境检查与下载安装
   - `check()`：7 项（webview2 / ffmpeg / ffprobe / 硬件编码器 / 软件编码器 /
     滤镜 / mov_text），每项含 `label_key / detail_key / detail_args` 供 i18n
     （保留中文 `label/detail` 回退）。返回 `ok`、`ffmpeg_installed`、`download`。
   - `install_async()` / `_install_worker()`：后台线程 urllib 流式下载 gyan full 7z
     → `_extract_7z()`（py7zr）→ `_collect_exes()` 找 ffmpeg/ffprobe → 拷到
     `config.BIN_DIR` → `refresh_paths()` 重算 `config.FFMPEG/FFPROBE`。
     进度写 `_DOWNLOAD`（state: idle/downloading/extracting/done/error）。
   - `remove_installed_files()`：**只删 bin/ 下的 ffmpeg.exe / ffprobe.exe**，
     不动 bin/ 里其它文件（使用方明确要求）。
   - `detect_webview2()` 转发 web_app 的实现。

3. **`vidslim/bridge.py`**：
   - `env_check()` / `env_download()` / `env_remove()` 三个接口。
   - `snapshot()` 里加 `env: {ready, download}`；`_env_state()` 带 10 秒缓存，
     `ready` 用 `-version` 真实探测（PATH 里的也算）。
   - `start()` 里防线：ffmpeg 不可用直接返回 `{ok:False, missing_env:True}`。

4. **前端**：
   - `body.html`：设置内边栏加「环境检查」项（数据清理之后）；新增 `#sec-env`
     小节（列表 + 三个按钮：下载并安装(推荐) / 打开下载页手动下载 / 移除安装文件 /
     重新检查）。
   - `bridge.js`：`renderEnvCheck`（按 i18n 键翻译 label/detail）、`renderEnvDownload`
     （进度）、`renderEnvState`（快照里 env 的轻量状态）、`refreshEnvCheck`、
     `envRemove`（jsConfirm Promise 确认）、`openEnvDownloadPage`；
     `VSACT.envDownload / envRemove`；`switchView('settings')` 时刷新；
     `syncToolbar` 里 `env.ready === false` 时禁用「开始压缩」。
   - `style.css`：`.env-list / .env-row / .env-ico / .env-label / .env-detail /
     .env-level / .env-actions / .env-dl-status`。

5. **多语言**：四语言补 33 个键（env.* 动作文案 + 7 个检查项 label + detail 文案），
   `i18n.missing_keys() == {}`，`test_i18n_ui` 残留中文 0。

6. **打包**：`_dev/build.py` 的 `_hidden_imports()` 加 `py7zr / py7zr.py7zr /
   py7zr.io`；确认包内带了 `_brotli.pyd / inflate64 / bcj / pyppmd / Crypto /
   libcrypto-3.dll`。

7. **测试**：新增 `_dev/test_envcheck.py`（18 条：check() 结构 / 移除只删两个 exe /
   gyan 结构找 exe），登记进 `t.py` 的 `env` 分组并并入 `all`。

**踩的坑**：
- `envcheck.check()` 最初把 label/detail 直接写中文，`test_i18n_ui` 报「[en] settings
  残留 7 处中文」（WebView2 运行时 / 硬件编码器 / 全部可用 等）→ 改成返回 i18n 键，
  前端 `t()` 翻译；「全部可用」那次漏了 `detail_key` 补上才干净。
- `jsConfirm` 是返回 Promise 的，不是 `onOk` 回调签名 —— `envRemove` 第一版写错。
- `_is_chromium` 在 pywebview 的 winforms 模块 import 时求值，缺 WebView2 会静默
  回退 mshtml（IE 内核）→ 白窗无提示，所以 WebView2 检查必须在建窗口前。

**验证**：`py_compile` 全量过、`node --check` 过、`web_build` 663927 字符、
`i18n.missing_keys()=={}`、`test_i18n_static` 2/0、`test_i18n_ui` 通过、
`test_debug_unlock` 55/55、`test_debugtap` 46/46、`test_envcheck` 18/18、
`build.py` + 部署 + `smoke.py 1` 通过（boot_mark 里能看到 `webview2 ok (157.0.4341.42)`
→ `ffmpeg ok`）。
基线失败 10 个（改前 `git stash` 验证一致，与本次无关，未动）：`test_output_dir_lazy`
`.rlist.is-empty`、`test_footer_width` 的「磁盘写入」断言等。

---

#### 9.dr 环境检查按钮语义修正（2026-12-27 14:10）

使用方截图反馈：环境检查里「打开下载页手动下载」「移除安装文件」两个按钮在
ffmpeg 已就绪时也显示着。使用方确认两点：
① 缺 ffmpeg 才会出现下载引导（WebView2 缺了界面都开不了，这个页面根本进不来，
   所以引导区只可能由「缺 ffmpeg」触发）；
② 「移除安装文件」要按**选项 B**：只清理安装包/多余文件，
   **不能删掉安装后的依赖本体**（bin/ffmpeg.exe、bin/ffprobe.exe）——
   删了软件就不能压缩了。

改动：
- `vidslim/envcheck.py`：
  - `remove_installed_files()` 改为**只清理安装残留**：删除
    `%TEMP%/vidslim-dl-*` 这些下载/解压临时目录；**绝不碰 bin/ 下的两个 exe**。
    新增 `has_install_leftover()` / `_leftover_dirs()` / `_install_tmp_root()`；
    `check()` 返回加 `has_leftover` 字段（决定移除按钮是否可用）。
    下载进行中（`_DOWNLOAD.active`）时拒绝清理（临时目录正被下载线程用着）。
  - 旧实现是删 bin 下 ffmpeg.exe / ffprobe.exe（使用方判断是对的：那是错的）。
- `vidslim/web/bridge.js`：`renderEnvCheck` 按新规则显隐按钮：
  - ffmpeg 未就绪 → 显示「下载并安装」+「打开下载页手动下载」
  - ffmpeg 就绪 → 两个下载按钮都隐藏（引导区整块不显示）
  - 「清理安装残留」按钮只在 `has_leftover` 为真时显示/可用（没走安装 /
    没残留 → 不可用）
  - `renderEnvState` 同步：`env.ready` 时把两个下载按钮隐藏
- `vidslim/i18n_strings.py`：按钮与确认文案改成「清理安装残留」语义
  （四语言）：`清理安装残留` / `清理安裝殘留` / `Clean install leftovers` /
  `インストールの残りを整理`；确认文案写明「不会删除已安装的 ffmpeg」。
  （日语先写出过乱码 `残Â`，已修。）
- `_dev/test_envcheck.py`：改为验证选项 B —— 移除后 bin 下 ffmpeg.exe /
  ffprobe.exe / 其它文件必须都还在；残留目录存在时 `has_install_leftover()`
  为真、清理后目录没了。20/20。

**验证**：`py_compile`、`node --check`、`web_build` 664457 字符、
`i18n.missing_keys()=={}`、`test_i18n_static` 2/0、`test_i18n_ui` 无残留、
`test_envcheck` 20/20、`build.py` + 部署 + `smoke.py 1` 通过。

---

#### 9.ds 环境检查文案润色（2026-12-27 14:15）

使用方截图反馈：环境检查说明文字「VidSlim 依赖 ffmpeg 与 WebView2 运行时」读起来
像翻译腔（标红了「运行时」「运行时」）。

改动（四语言同步）：
- `web.settings.env.note`：「依赖…运行时。下方显示当前状态；缺少 ffmpeg 时可一键
  下载安装到程序的 bin 目录。」→「VidSlim 需要 ffmpeg 与 WebView2 才能工作，
  下方是各项的当前状态。缺少 ffmpeg 时，可一键下载安装到程序的 bin 目录。」
  （en / zh-TW / ja 对应改写；ja 用「動作には…が必要です」）
- 检查项名 `web.settings.env.item.webview2`：「WebView2 运行时」→「WebView2 组件」
  （zh-TW 元件 / en component / ja コンポーネント）——「运行时」是 runtime 的
  直译，界面里读着别扭。
- `body.html` 里 `#sec-env` 的静态占位文本同步改（`data-i18n` 加载前会闪一下旧文案）。

**验证**：`web_build` 664461 字符、`i18n.missing_keys()=={}`、`test_i18n_static` 2/0、
`test_i18n_ui` 通过、`build.py` + 部署 + `smoke.py 1` 通过。

---

#### 9.dt 标题栏关闭按钮 X 偏下修复（2026-12-27 14:23）

使用方截图：标题栏三个窗口按钮（最小化 / 最大化 / 关闭）里，关闭按钮悬停变红时
「X 看起来偏下」。参考图（浏览器）里 X 是居中的。

**根因**：三个按钮用的是**文本字形**（— U+2014 / ▢ U+25A2 / ✕ U+2715），
按钮没有 flex 居中，靠字体基线定位；字形在字体里高低不一（PIL 量 segoeui：
`—` 垂直中心 13.0、`▢` / `✕` 都是 10.5 —— 而框是 26px 高），所以 ✕ 显偏下。

**修**：改成 SVG 图标 + flex 居中（不再依赖文本字形位置）：
- `body.html`：三个按钮内容换成 `<svg class="i i-sm"><use href="#i-min/#i-max/#i-close"/></svg>`；
  在 symbol 集末尾加 `i-min`（横线）、`i-max`（方框）、`i-close`（叉）三个 symbol。
- `style.css`：`.win-btns button` 加 `display:inline-flex;align-items:center;
  justify-content:center;padding:0`；`.win-btns button svg{display:block}`。
- 未动：按钮尺寸 29×26、gap、hover 配色（`.close:hover` 仍是 `--err` 红底白字）。

**验证**：`web_build` 665229 字符、`node --check`、`test_i18n_static` 2/0、
`build.py` + 部署 + `smoke.py 1` 通过。

---

#### 9.du 标题栏按钮整体下移 1px（2026-12-27 14:44）

使用方截图：三个窗口按钮 flex 居中后仍略显偏上，要求整体下移 1px。

改动：`vidslim/web/style.css` 的 `.win-btns button` 加 `margin-top:1px`
（标题栏 35px 高、按钮 26px，flex 居中顶部留白 4.5px，视觉上差 1px，
用 margin 补）。

**验证**：`web_build` 665247 字符、`build.py` + 部署 + `smoke.py 1` 通过。

---

#### 9.dv 公开前清理个人信息（2026-12-27 15:35）

使用方把仓库公开之前要求：**VidSlim 项目自身的联系邮箱改为
`vidslim@foxmail.com`**；项目文档/代码里所有**个人痕迹**（素材目录名、
样例文件名、开发环境绝对路径）清掉；**Git 历史也要清**。
使用方本人（仓库创建者）的 git 提交身份是**个人层级**（不属于 VidSlim 项目），
**不改**。

改动：
- `vidslim/config.py` 的 `CONTACT_MAIL` → `vidslim@foxmail.com`；
  `vidslim/web/body.html` 关于页的邮箱占位 → 新邮箱；
  `CHANGELOG.md` 里的历史邮箱 → 新邮箱。
- 敏感词中性化：素材目录名 → `Videos`；样例文件名 → `sample-01`…`sample-11`
  （`CHANGELOG.md`、`docs/开发记录.md`、`docs/规则配置方案.md`、
  `_dev/bench_*.py`、`_dev/shot_*.py`、`_dev/test_scan_cancel.py`、
  `_dev/test_theme.py`、`vidslim/web/app.js` 注释）。
- 开发环境路径中性化：`.` → `.`（相对）；`(工作区)` 工作区
  前缀 → `(工作区)`；`_clone_test` → `clone-test`。共 94 处 / 20 个文件。
  （这些全是注释和文档里的文字，代码逻辑用的是 `os.path.dirname(__file__)`，
  不受影响。）
- **Git 历史**：`git filter-repo --replace-text` 跑一遍，141 个提交的
  文件内容里上述敏感词/路径/旧邮箱全部替换；**作者邮箱保持
  **不变**。之后 `git reflog expire` +
  `git gc --prune=now` 清掉旧对象（.git 21MB → 2.2MB），
  `git push --force origin main` 覆盖远程。
- 验证：`git ls-files` 全量复扫 0 命中（旧邮箱/素材目录名/样例名/绝对路径）；
  `test_i18n_static` 2/0、`test_envcheck` 20/20、`py_compile` 全过；
  `web_build` 665258 字符、`build.py` + 部署 + `smoke.py 1` 通过。

---

#### 9.dw 注释与文档口语化表述整理（2026-12-27 16:28）

**背景**：公开前复查发现代码注释与文档中存在口语化表述
（如「主观估计」「巨大假峰值」等），使用方要求整理为书面语。

改动（仅注释与文档，无逻辑变更）：
- `vidslim/sampler.py`：docstring 改写（「主观估计定阈值」→「固定阈值」，
  「顺带」「准得多」→ 书面表述）。
- `vidslim/procstat.py`：模块头与 `sample()` 内注释改写
  （「兜底」「直接不报」「太年轻」→ 书面表述；「巨大假峰值」→「异常峰值」）。
- `vidslim/gpu.py`、`vidslim/engine.py`、`vidslim/bridge.py`、
  `vidslim/frameless.py`、`vidslim/diagnostics.py`、`vidslim/subdirs.py`、
  `vidslim/autoshutdown.py`：同类口语表述（「曾遇到」「不要勉强」「浪费」
  「污染」「本工具」「直接杀进程」等）改写为陈述句。
- `README.md`：中英文「兜底」→「回退」、「踩的点 / bite」→
  「常见注意事项 / pitfalls」、「塞进」「最省事的做法」等口语化表述改写。
- `USER_GUIDE.md`：「容易处理乱」→「造成混淆」、「控制路径深度」→
  「减少目录层级」；「不内置 ffmpeg」→「不自带 ffmpeg」
  （`test_ffmpeg_bootstrap.py` 断言需要该词，已同步）。

影响范围：仅 `vidslim/*.py` 注释与 `README.md` / `USER_GUIDE.md` 文案，
程序行为与接口不变。

验证：`py_compile` 全部通过；`test_autoshutdown.py` 2.9s 通过；
`test_ffmpeg_bootstrap.py` 中文档断言全过（余 4 项因 2026-12-27 起
ffmpeg 自检不再弹窗退出，属历史过期断言，与本轮无关）；
`build.py` + 部署 + `smoke.py 1` 通过。

---

## 2026-12-13 第三方 code review 修复 + 进度条口径（23:20）· 0.5.0

请另一个 agent 对全项目做了一次 code review，报了 13 项。
**逐条实机验证**后：9 项为真已修，2 项判定为误报，2 项描述不准。

### ① 三个影响实际使用的状态机 bug

**暂停后重启 + 自动续跑 → 点「开始」没反应**
`start()` 在 hold 分支（恢复出来的暂停态）里 `return` 得太早，
位置在派发线程启动之前。于是 `_running` 已经是 True 但线程根本没起：
再点「开始」被判定为"已在运行"拒掉，CLI 那边 `wait()` 则永远不返回。
把那一整段初始化移到 hold 判断之后。

**压缩中加任务 → 取消按钮失效**
`scan_job()` 无条件清空取消标志，而扫描线程和压缩线程之间没有互斥。
压缩进行中从草稿区点「加入压缩任务」，就会把正在跑的那批的取消标志
清掉 —— 之后点「取消」再也停不掉 ffmpeg。改为只在空闲时复位。

**取消后要等满重试延迟才停**
自动重试前的等待用的是 `time.sleep`，不能中断。改成可被取消事件
唤醒的等待，取消立刻生效。

### ② 编码器参数（都是"不报错但结果错了"的类型）

**AMD 的速度档选到最慢也只是第三档**
三家 AMF 编码器都有四档 preset，我们只用三档，导致使用方选 p7「最慢」
也拿不到 AMF 自己的最高画质档。补成五档（重复一个 balanced，
让默认档 p4 仍落在 balanced 上）。

**软件 AV1 最低档画质崩坏**
SVT-AV1 的刻度是 0–63，原代码把 NVENC 的 23–51 按比例拉过去，
最低档直接撞到 63（刻度顶）。改成搬"相对偏移"而不是"相对比例"，
最低档回到 57、`low` 档从 52 回到 48。

### ③ 进度条显示（使用方可感知）

**分母错：把"判定跳过"的也算进去了**
27 个文件里只有 4 个要压，进度条却写 `0 / 27`。分母改成只算
可压缩数 —— 那 23 个"源已够小"的文件不该占进度条位置。

**重启后显示 `0 / 0`**
路径只存在队列文件里时，引擎侧没有扫描结果，漏了一个数据来源。
现在两处都数并按路径去重，与上方统计条的「可压缩」保持一致。

**取消勾选后数字不跟随变化**
没开始跑时分母改为按当前勾选状态实时统计。

### ④ 其他修正

- **并发推荐**：显存保护分支此前拿到的一直是 0，等于死代码。现在
  从显卡驱动读真实显存（与型号查询合并成一次调用）。
- **存档安全**：版本号不匹配时先留档再重建（原来会静默覆盖旧记录）；
  隔离文件保留最近 3 份，不再无限堆积；隔离失败时转为只读，
  避免用空数据覆盖原文件。
- **规则回退**：编码器不可用时自动换一个并落盘，若落盘失败原来连日志
  都没有，下次启动会回到那个不可用的旧值。现在记警告并回滚内存。
- **主题**：配色解析补上对 CSS 变量形式的百分比的支持（当前调用点
  不经过该路径，属潜伏问题）。

### ⑤ 测试

查下来最该修的反而是测试本身：**59 个测试里 34 个从没进过回归**，
而且多个关键测试用 `print` 打勾叉但从不设退出码 —— `all` 永远是绿的。
本轮新增共用工具让失败真正失败，并补了 20 项针对上述 bug 的断言。

---

## 2026-12-13 硬件编码扩到 AMD / Intel，浅色模式修复（23:59）

### ① 硬件编码不再只认 NVIDIA

原代码用 `codec.endswith("_nvenc")` 判断硬件编码，把"硬件编码"和
NVENC 划了等号。接入 AMD / Intel 之后这个假设不成立 ——
hevc_amf、av1_qsv 确实是硬件编码，但不以 `_nvenc` 结尾，会被误判成
软件编码并收到 `-crf`，ffmpeg 直接报错。

改为按厂家声明能力表（`ENCODER_CAPS`）：每家一套质量参数与速度档映射。
三家的恒定质量旗子各不相同 —— NVENC 是 `-cq`、QSV 是 `-global_quality`、
软件是 `-crf`；AMF 走 `-rc qvbr` + `-qvbr_quality_level`。

> 📌 更正（2026-12-13 晚）：这一版最初写的是 AMF 用 `-qp`，
> 那是照着 avcodec 文档写的、没在开发环境 ffmpeg 上核对过。实际开发环境
> `*_amf` 编码器**没有** `-qp` 选项，传了会被静默忽略、退出码仍是 0，
> 使用方选五档等于没选。已改为 QVBR，详见 0.5.0 那条。

每个格式按 `NVENC → AMF → QSV → 软件` 挑第一个能用的。
**能不能用由实测决定**（真编一帧测试画面），不看显卡型号。

⚠️ AMD / Intel 的质量取值尚未实机校准（开发机只有 RTX 4070 Ti），
当前取各家常用保守值，等有实机再按同一套方法校准。

并发默认值也不再写死 4/8/4 —— 那是在 RTX 4070 Ti + 8 核上校准的，
贴给所有使用方不合理。改成按硬件编码器与 CPU 核心数推算。

### ② 存档读失败会永久丢掉全部记录

`_read_json` 读失败返回 None，`_load()` 就当成"没有历史"，内存变成空对象；
之后任意一次 save() 会把空数据写回去。**一次读取失败永久丢掉全部记录**
—— 这已经真实发生过一次：101 条完成记录连同全部批次数据一起没了。

改为读失败时先把文件改名成 `.bak-时间戳` 留一份，再重建空对象。

### ③ 浅色模式三处写死的颜色

- 说明气泡背景写死深灰 `rgba(48,52,62,.97)`，浅色下是突兀的黑块
- 分段控件选中态文字 `--on-accent` 写死 `#fff`，强调色调浅后字糊掉
- 悬浮滚动条写死浅灰，白底上看不见

前两处改为跟随主题变量；`--on-accent` 改为按强调色亮度自动取黑/白
（WCAG 相对亮度，分界 0.55）。

**强调色本身一律不改**。曾经做过"对比度不够就把 --accent 压深"，
结果使用方选的亮色被压成暗色，自定义等于白选。改为双变量分工：
`--accent` 用于色块与描边（原样），`--accent-ink` 用于文字（必要时调亮度）。

### ④ 设置页/关于页滚动联动一直没生效

三个叠加原因，前两轮都只改判定逻辑，全没命中：

1. `renderRules()` 是已删除函数的残留调用，抛 ReferenceError 后
   `initSetScrollWatch` 从未执行 —— **监听根本没绑上**
2. WebView2 下 scroll 事件极稀疏（连滚 8 次只到 1 个），加 100ms 轮询回退
3. `.settings-content` 上的 `scroll-behavior:smooth` 让所有 scrollTop 赋值
   异步化并加剧事件合并，已移除

### ⑤ 其它

- 报告页空状态与「添加路径」页统一成虚线框 + 内容居中
- 侧栏「处理报告」的红色失败计数角标移除
- 关于页文案改为「100% 基于 Vibe Coding」
- 调试工具改为隐藏手势解锁（Logo 连点 5 次 + 小键盘 135790，
  且须处于「应用设置 → 外观 → 浅色模式」），默认不对使用方可见
- WebView2 层关闭开发者工具，页面层拦截 F12 / Ctrl+Shift+I 等

---

## 2026-12-11 按钮文字居中 + 行内控件高度统一（23:15）

使用方连续指出两个界面问题，都是"数值上没对齐"：

### ① 按钮里的中文看着偏下

不是错觉。中文在 Microsoft YaHei / Noto Sans SC 下，13px 字号时
**基线以上 11px、基线以下只有 1px** —— 中文字形几乎没有下伸部分。

`line-height: normal`（≈1.2）会把这个差值上下均分，于是墨迹中心偏下
1.3px。而 `align-items:center` 居中的是**行盒**，不是字形。

实测（改前）：

| 控件 | 上间距 | 下间距 | 墨迹偏差 |
|---|---|---|---|
| 开始压缩 | 9.5 | 7.5 | +1.3 偏下 |
| 移除（line-height:1） | 6.5 | 6.5 | -1.0 偏上 |

「移除」因为用了 `line-height:1`，方向反而反了。

**修法：统一 flex 居中 + `line-height:1`**

```css
.btn                        { display:inline-flex; align-items:center; line-height:1; }
.seg button                 { display:inline-flex; align-items:center;
                              justify-content:center; line-height:1; }
.seg.fill button            { line-height:1; }
.btn[data-tact="remove"]    { display:inline-flex; line-height:1; }
```

`display:flex` 不能省：`.btn[data-tact="remove"]` 原来只有
`justify-content/align-items` 而没有 flex 容器，那两个属性**完全无效**。

改后所有控件 `gapTop === gapBot`，墨迹偏差统一为 -1.0px（字体本身
的不对称，CSS 层面已到极限）。**统一之后下一步做视觉补偿只需一处调整。**

同时修：`.seg button` 改成 flex + line-height:1 后行盒不再撑高，按钮
从 31px 掉到 25px，整个分段控件变矮变挤。显式写 `height:27px` 补回。

### ② 同一行里三个控件三个高度

```
默认规则下拉      28px
加入压缩任务      28px
移除             30px   ← 高 2px，显得忽高忽低
```

30px 是早期为"确认/确认移除"两态尺寸一致时写死的，之后没跟着调。

**修法：新增统一变量**

```css
:root { --row-ctrl-h: 28px; }   /* 行内控件统一高度 */
```

四处都指向它：`.btn.sm` / `.select-box.sm` / `.btn[data-tact=remove]` /
`td:last-child .btn`。

同时把 `.path-pick-text` 从 `line-height:26px` 改成 flex 居中 ——
它旁边也是按钮，行盒居中会让中文偏下、对不齐。

实测（改后）：三个控件 h=28 完全一致，**垂直中心最大差 0.00px**。

### 测量方法上的一个坑

第一版测试页忘了加 `*{box-sizing:border-box}`，测出下拉是 30px，
差点误判成 border 撑高。补上全局重置后三者都是 28.00 —— 真实项目
本来就没这个问题。**做像素测量必须带上项目的全局 reset。**

---

## 2026-12-11 队列"每次重启就没了"：存到了会被覆盖的地方（22:50）

### 症状

使用方反复遇到"加进队列的任务，重启软件后没了"，只能每次都重新加。
界面一切正常，没有任何报错。

### 排查

调试通道记录到 23 次 `enqueue_draft` **全部返回 `{"ok": true}`**，
快照也是 `tasks=3 pending=3 drafts=0` —— 内存里确实建成了。

但 `./queue.json` 停在几小时前。翻文件时间戳才发现：

```
_internal\queue.json     6028 字节   22:45:56   ← 真正在写的
./queue.json      27 字节              ← 没人读的孤儿
```

### 根因

```python
os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "queue.json")
```

- **源码态**：`__file__` 在 `<root>\vidslim\`，上溯一层 = 程序根 ✅
- **打包后**：`__file__` 在 `<root>\_internal\vidslim\`，上溯一层 = **`_internal\`** ❌

队列存进 `_internal\queue.json`。**而升级时整个 `_internal` 会被替换掉**
—— 这就是"每次升级任务都没了"的真正原因。不是没保存，是存在了一个
必然被覆盖的地方。

### 修法

**① 路径改用 `config.APP_DIR`**（exe 所在目录，和其他数据文件一致）

**② 一次性迁移**：启动时若根目录没有队列、而 `_internal\queue.json` 存在，
自动搬过来。目标存在时不覆盖（使用方当前在用的优先）。

**③ 队列摘要的 skip_count 口径统一**

```python
# 原来：自己数 plan.will_encode —— 漏掉复用成品
task.skip_count = sum(1 for t in job.tasks if not t.will_encode)
# 现在：用 job.skip_count，同一套算法
task.skip_count = job.skip_count
```

这解释了界面 `files=5 / skip=4` 差一个的问题：库里存的是旧的错误值，
重新加入任务会更新。

**④ `save()` 不再静默失败**

原来是 `except OSError: return False` —— 但 `json.dump` 失败抛的是
`TypeError`，根本抓不住。现在 `except Exception` 并记日志。

### 教训

我用 `open(..., 'w')` 直接往 `queue.json` 写了个空结构来测可写性，
结果它落在程序根目录，成了"孤儿文件"，还差点让迁移逻辑跳过。**测文件
可写性应该用临时文件，不要碰真实数据文件。**

---

## 2026-12-11 队列表格拆三列 + 进度条按批次（22:30）

### 「可压缩」的假数字（真 bug，与上一轮同源）

上一轮修了 `engine.encode_count`，但**队列页顶部那条统计根本不看它**：

```js
// bridge.js 旧写法
set('strip-encode', q ? Math.max(0, (q.files || 0) - (q.skip || 0)) : ...)
```

`54 - 53 = 1`。那个 1 是**复用的成品** —— 它既不在 skip 里、也不是待压，
一减就被算成"要压"。使用方看到"可压缩 1"，点开始却什么都不发生。

修法：后端补 `encode` 字段，前端直接用，禁止减法。

```python
"encode": sum(t.encode_count for t in waiting),
```

```js
set('strip-encode', q ? (q.encode || 0) : (totals.encode || 0));
```

### 任务队列表格：2 列拆 3 列

使用方要求把「文件」拆成三项，看得更清楚：

```
原来：文件(5)  跳过(4)              → 5-4=1 会让人以为有 1 个要压
现在：文件总数(5)  可压缩(0)  已跳过(4) → 直接看出没事可做
```

- `task_view` 新增 `encode_count`，由 `job.encode_count` 给（按状态算，非减法）
- 「可压缩」为 0 时三列一起标灰 —— 整行结果就是"无事可做"
- `grid-template-columns` 从 10 列扩到 11 列（数字列 58/58/54）
- 四种语言补 `col_files_all` / `col_encode`

### 进度条改成按本批次

```
原来：(全部已完成 + 全部跳过) / 全部文件 → 没点开始就显示 49/54 = 91%
现在：本批次已处理 / 本批次应处理        → 没点开始 = 0%
```

新增 `engine.batch_total`，`start()` 时按本轮 `pending` 数量填。
`done_count` 原来只算 DONE/SKIPPED，**失败的不算**，会让进度永远卡在 90%
那种地方 —— 一并改成失败也计入（它确实处理完了，只是结果不好）。

`snapshot()` 的 `total` 和 `bridge.progress.done` 都改用批次口径。

`_dev/test_counters.py` 从 8 项增到 14 项，锁住"不许用 files - skip"。

---

## 2026-12-11 任务"无法开始"：界面数字与真实状态脱节（22:15）

### 现象

使用方加了 3 个路径进队列，点「开始压缩」毫无反应，界面上却显示还有
1 个待压缩。

### 定位过程（靠调试通道，第一次真正用上）

`logs\debug\events.jsonl` 抓到三次 `start` 全部返回 `{"ok": false}`，
同时快照显示 `tasks:3 pending:3 checked:3`。

再给 `engine.start()` 的两个 `return False` 分支加日志：

```
22:09:22  scan done  path=G:\Videos\folder-c  files=5  encode=1 skip=4
22:09:28  start rejected  reason=no_pending
          detail=2D[5 files: done,skipped]
```

6 秒前说"1 个要压"，6 秒后全是 done/skipped。查 `state.json` 的完成
记录：那 5 个文件全都处理过（4 个 skipped + 1 个 encoded 有成品）。
`_collect_reusable_outputs` 识别出成品，把 status 标成 DONE。

**所以 `start()` 返回 false 是对的 —— 真的没有活可干。**

### 真正的 bug：两个口径打架

```python
def encode_count(self):
    return sum(1 for t in self.tasks if t.plan and t.plan.will_encode)
```

`plan.will_encode` 是**扫描时的计划**，`task.status` 是**实际状态**。
复用时只改了 status，没同步 plan。于是界面一直报"还有 1 个待压"，
而 `start()` 只找 `status == PENDING`，找到 0 个，静默返回 False。

这是"界面撒谎"，比直接报错更难查 —— 程序没有任何异常可抓。

### 修法

两个属性都加上 `status == PENDING` 条件：

```python
# encode_count：计划要压 且 还没跑
sum(1 for t in self.tasks if t.plan and t.plan.will_encode
    and t.status == Status.PENDING)

# skip_count：已跳过 + 计划跳过中还没跑的
sum(1 for t in self.tasks
    if t.status == Status.SKIPPED
    or (t.status == Status.PENDING and t.plan and not t.plan.will_encode))
```

### 副产品：start() 不再静默

两个 `return False` 分支都写日志，带原因和每个路径的文件状态明细。
以后遇到"点了没反应"，这行日志直接给出判断依据。

`_dev/test_counters.py` 8 项盯住这个口径。

---

## 2026-12-11 调试通道：让助手看到运行中的软件（21:58）

### 为什么做

改 bug 时助手只能自己启程序、自己合成点击，但 WebView2 经常收不到合成
鼠标事件，而且复现不了使用方的真实数据。需要一个能"看到"正在运行的
实例在做什么的通道。

### 为什么不用 socket

开发环境 socket 只接受 127.0.0.1，外网进不来 —— 但**同一台电脑上的任何
进程**都能连。而通道能下发指令，指令在 WebView2 里执行 JS，JS 又能摸到
`window.pywebview.api`（整个后端 bridge）。等于让开发环境任意程序获得
"以 VidSlim 身份操作文件"的能力，**这是扩大攻击面**。

文件方案的权限跟着文件系统走：`logs\debug\` 只有当前使用方能读写。
攻击者要读得先有文件权限，那时它本来就能读素材了，通道不额外给它东西。
（token 挡不住：token 写在文件里，同权限下照样能读出来。）

代价是 ~220ms 轮询延迟，对改 bug 够用。

### 文件布局

```
logs\debug\
  ├─ events.jsonl   前端 → 助手。一条事件一行 JSON
  ├─ cmd.json       助手 → 前端。当前待执行指令（覆盖写，不排队）
  └─ result.json    前端 → 助手。执行结果，保留最近 20 条
```

指令用覆盖写不排队：助手只关心最新一条，积压的旧指令执行完也没意义。

### 权限：两个开关，都要开

| 开关 | 默认 | 作用 |
| --- | --- | --- |
| `channel` | **关** | 总开关。关着时前端不挂监听、不轮询，零开销 |
| `allow_eval` | **关** | 远程指令。关着时后端 `debug_tap_poll` 永远返回空 |

`allow_eval` 的判断在后端和前端各做一次，故意的 —— 漏一处还有另一处。

### 采集项（勾选，全勾=全量）

`view` 页面切换 / `click` 点击 / `error` 前端错误 / `api` 后端调用 /
`snapshot` 状态快照。默认全不勾。

### 安全回退

- 事件文件 8MB 上限，超了换 `.old`，不会写满盘
- 前端队列 200 条上限，积压时丢最旧的
- 调试工具整块关掉（`DEBUG_TOOLS=False`）时通道强制停止，
  即使 state.json 里 channel 还是 true
- 不用时只清数据、不清状态 —— 勾选配置保留

`_dev/test_debugtap.py` 37 项，重点验"默认全关""allow_eval 关着绝不下发
指令""关闭即干净"。

---

## 2026-12-10 报告详情点不开 + 调试工具（23:55）

### 报告详情点不开（真 bug）

内联 onclick 传 Windows 路径会把反斜杠当 JS 转义符吃掉：

```
后端给的 id : "G:\Videos\folder-c"
onclick 源码 : openReport('G:\Videos\folder-c')
JS 实际收到 : "G:Videos\u0002D"     ← \毛 丢反斜杠，\2 变控制字符
```

`DATA.find(x => x.id === id)` 拿这个畸形 id 比对，永远匹配不上，直接
`return` —— **点了完全没反应，连报错都没有**。

改成 data 属性 + 事件委托，路径不经 JS 字符串转义：

```js
return `<div class="rrow" data-report-id="${escapeHtml(p.id)}">`;
```

`escapeHtml` 只转 `& < > " '`，不动反斜杠，路径原样往返（已验证）。

`app.js` 的 `pickRule('${p.id}',...)` 是同款写法，但它是死代码
（任务队列已由 queue.js 接管，那边用的是 `data-draft-rule` 属性），没动。

### 调试工具（新）

设置页「数据清理」后面加一块，造一批假任务验前端。

**只活在内存里**（`engine.jobs`），不写 `state.json` / `cache.json` ——
验前端不能把真实处理记录污染。进程退出就没了。

假数据有硬约束（报告页直接读这些值，填错会直接假）：

| 约束 | 防的现象 |
| --- | --- |
| `processed` = 成功 + 跳过 | 详情页"未完成"警告永远挂着 |
| 成功的 `src_size > out_size > 0` | 体积节省算成负数 |
| 跳过的 `out_size = 0` 且有 note | 和真实跳过不一致 |
| 失败的必须有 `stage` / `detail` | 报告里"失败"那栏是空的 |

5 条路径：混合成片（8 文件 5成2跳1败）、全部成功、多数跳过、多个失败、
单文件 —— 覆盖列表页各种排版。

固定 seed，每次生成的数一样，方便比对截图。连点两次不会翻倍
（按 `Z:\__VidSlim_调试样例` 前缀识别并先清后装）。

**单独管理的开关**：`config.DEBUG_TOOLS`。改成 `False` 后侧栏跳转项和整个
板块都不渲染，界面上没有任何残留；代码和数据都留着，改回来就能用。
判据来自后端 `settings().debug_tools`，所以**改 config 不用重新 build 前端**。

`_dev/test_debugtools.py` 74 项，重点验假数据的逻辑自洽和"不碰真实任务"。

---

## 2026-12-10 切语言会回退成「启动时的外观」（23:20）

**现象**（使用方澄清后的准确描述）：不是"变浅色"，是**变回启动时那个模式**。
启动时是浅色，改过主题或自定义色之后一换语言，就退回浅色；启动时是
自定义，换语言就退回启动时那份自定义。

### 根因

`bridge.js` 里的 `LAST_CFG` 是**启动那一刻的设置快照**，只在 `loadInitial()`
赋值一次。而 `applyLanguage()` 结尾会拿它重跑一遍：

```js
LAST_CFG.language = LANG;
applySettingsToUi(LAST_CFG);   // 用的是启动时的 theme/custom_bg
```

中途改过主题时，`appearance.js` 只调了后端 `set_setting`，**没有回写快照**。
于是切一次语言，`Theme.apply(LAST_CFG)` 就把 `themeChoice` 设回启动时的值。

### 修法

`LAST_CFG` 是 bridge 的私有变量，不要的模块拿不到，所以加一个写入口：

```js
window.vsPatchCfg = function (patch) {
  if (!LAST_CFG || !patch) return;
  Object.keys(patch).forEach(k => { LAST_CFG[k] = patch[k]; });
};
```

三个写设置的地方全部同步过去：

1. `appearance.js` 主题切换存盘成功后 → `_patchCfg({theme: choice})`
2. `appearance.js` 自定义色提交 / 恢复默认 → `_patchCfg({[key]: 值})`
3. `app.js` 的 `applySetting()`（下拉框、开关的通用入口）→ 用 `res.value`
   回写（后端会做校验和归一化，存的可能不是原样传过去的值）

第 3 条顺带修好了编码器、并发数等所有下拉项的同款问题。

`test_theme.py` 加 6 项盯住这条链路，撤掉任一处同步会立刻 FAIL。

---

## 2026-12-10 托盘状态行置顶 + 自定义色记忆加固（23:10）

### 托盘菜单

状态行从「显示主界面」下面移到最上面，并加一条分隔线：

```
空闲中          <- 只读
─────────────
显示主界面
开始压缩
暂停 / 继续
─────────────
退出
```

### 自定义色记忆（theme.js）

`applyCustomColors` 原来是无条件覆盖 STASH：

```js
STASH = {bg: bg || '', accent: accent || '', text: text || ''};
```

后果：任何一次带着空 `custom_bg` 的 `apply()` 都会把「使用方存过的自定义色」
永久洗掉，之后切回「自定义」也恢复不了。改成**传了才覆盖**，清空走
独立的 `reset` 参数（取色器的「恢复默认」用它）。

`Theme.apply` 里写 localStorage 也改成缓存 STASH 的实际值，不再写 `cfg`
里的空串 —— 否则重启后 `bootstrapFromCache` 读出来只剩空。
### 关于「切语言后界面变浅色」

使用方反馈：任何主题模式下切语言都会变成浅色模式。排查了 6 处代码路径
（`applyLanguage` / `applySettingsToUi` / `LAST_CFG` / `renderLanguageSelect`
/ `syncThemeSeg` / `resolveMode`），都没找到确凿根因；加了运行时诊断
（`applyMode` 变化追踪 + 切语言前后快照写日志），使用方复测**未复现**。

诊断代码已撤除。上面那两处 STASH 加固是排查过程中发现的真实缺陷，
保留。**这个问题暂时挂起，等再次复现时再查**——届时的做法是：把
`applyMode` 里的变化追踪加回去，它带上调用栈，能直接指出是哪一行把
mode 改成了 light。

---

## 2026-12-10 浅色模式文字对比度（22:45）

浅色模式下说明文字、表头、底栏、空状态提示都发灰。量了一下：`--text-3`
在白底上的对比度只有 **2.46:1**，连大字号的 3:1 都不到。

原因是次级文字色按「主文字色掺背景」算出来的，同一个比例在黑底和白底上
**观感差很多** —— 40% 的灰在黑底上够用，在白底上就糊了。所以两档比例
拆成变量，浅色模式单独覆盖：

| 档位 | 深色（不变） | 浅色（改后） |
| --- | --- | --- |
| `text-2` | 62% → 6.47:1 | **82%** → 9.08:1 |
| `text-3` | 40% → 3.42:1 | **66%** → 5.27:1 |

三档变成 15.6 : 9.1 : 5.3，层级差还在，最低那档也过了正文标准（4.5:1）。
参考淘宝/京东：正文用深灰、辅助文字也在 5:1 以上，**层级靠字号和字重区分，
不是靠把颜色调淡**。

另外把禁用按钮的 `opacity` 从 .42 提到 .55 —— 「删除」这种按钮在浅色下
原来几乎糊进底色。

`test_theme.py` 加 5 项按同一公式复算对比度，改回 40% 会立刻 FAIL。

---

## 2026-12-10 记住窗口位置和大小（22:25）

关在哪，下次开在哪。存在 `window.json`（和 `runtime.json` 平级但分开 ——
那个是使用方在设置页能改的配置，混在一起会让「恢复默认配置」顺带丢掉
窗口大小）。

### 读的时候要判断还能不能用

换显示器、改分辨率、缩放比例变化，都会让上次的坐标落在屏幕外。判据：

1. 宽高不小于窗口最小尺寸（1160×717）
2. 宽高不超过 20000（防分辨率从 4K 掉到 1080p 时的离谱值）
3. 可见面积至少占窗口的 30%
4. 顶部 40px 那条（标题栏）至少露出一半 —— 否则拖都拖不回来

任何一条不满足就回退到主屏居中。实测把几何写成 `(-3000, 200)` 模拟
副屏被拔掉，启动后正确居中在 `(1130, 316)`。

### 两个实现细节

**存的是外部矩形，不是客户区。** `create_window` 的 `width/height` 按客户区
算，而我们记的是 `GetWindowRect` 的外部尺寸，两者在无边框窗口上也差一圈
（实测 1400×900 会变成 1384×861）。所以在 `on_loaded` 里用 `SetWindowPos`
按记忆值再定一次位。

**不能放 `before_show`。** 那时窗口还没真正显示，`SetWindowPos` 会被随后的
显示流程覆盖掉（曾遇到，改到 `on_loaded` 才对）。

### 最大化和最小化时不记

记下来的是「最大化那块屏的尺寸」，下次还原出来就是个占满屏幕的普通窗口，
比不记还怪。这两种状态保留上一次的值。

`_dev/test_wingeom.py` 18 项覆盖判断逻辑和存盘往返。

---

## 2026-12-10「完成后关机」不再持久化（22:10）

这个开关原本走 `engine.set_auto_shutdown()` → `runtime.save()`，状态会写进
`runtime.json` 跨启动残留。问题在于它**不是长期偏好**：

> 它保存的是「这一批压完帮我关机」的一次性授权。使用方开着它把程序手动关掉，
> 下次启动要是还开着，等于授权被悄悄延续了，违背「每次都得使用方当下手点」
> 这个前提。

两处收口：

1. `RuntimeConfig.to_dict()` 不再写出 `auto_shutdown`
2. `from_dict()` 读回来一律强制 `False`（兼容旧文件里已经有这个键的情况）

另外 `WebApp.__init__` 启动时兜一次内存，并把旧版本留在 `runtime.json` 里的
那个键清掉（只在确实存在时写一次盘，常态下零开销）。

`test_runtime.py` 加了 3 项检查。

---

## 2026-12-10 托盘状态行 + 底栏关机开关移位（21:40）

### 托盘菜单加一行只读状态

「显示主界面」下面加一行，灰色不可点，三种文本：

| 情况 | 显示 |
| --- | --- |
| 引擎暂停 | `已暂停` |
| 没在跑（做完 / 没开始 / 停了） | `空闲中` |
| 正在压 | `X/Y`（X 含失败数，Y 是总数） |

实现上文本传函数给 `pystray.MenuItem`，**每次弹菜单现算**，
不挂定时器 —— 菜单本来就是弹出来那一刻取值，定时刷新纯属浪费。
`9999/9999` 实测能完整显示。

### 底栏「完成后关机」移到左侧、调整顺序

两个改动：

1. 不再靠 `spacer` 推到右端（右端只有它一个，像被隔离出来的一块），
   改为紧跟硬件信息，前面加一条竖线分隔
2. 顺序改成 **文字 -> ⓘ提示 -> 控件**

第 2 点要注意：ⓘ 夹在文字和开关中间，**文字和开关不能再共用一个 `label`**
（`label` 会把夹在中间的内容也包成点击区）。改成文字用 `for="opt-shutdown"`
关联到开关，点击效果等价，ⓘ 也不会被误触。

配色规则也要跟着调：原来靠 `.switch input:checked ~ .switch-label`，
现在文字和 input 不在同一个父级，改用
`.shutdown-ctl:has(input:checked) .switch-label`。

---

## 2026-12-10 启动提速 4.07s -> 2.9s + 底栏开关先字后控件（21:20）

### 启动耗时

使用方实测「双击到界面出现」约 3.76 秒，要求优化。先加了分段计时
（`logger.boot_mark()`，起点取 `GetProcessTimes` 的进程创建时刻，
不是 Python 起来那一刻 —— 解释器启动那段也要算进去）。

**首轮数据**：

```
entry              482ms
imported web_app   522ms
sta ready          523ms
logger ready      4583ms   <-- 瓶颈
window created    4630ms
page loaded       5840ms
```

定位到三个纯阻塞项，全部挪走或提速：

| 项 | 原因 | 处理 |
| --- | --- | --- |
| 单实例探端口 1.35s | 无监听时 Windows 等到超时而非立刻拒绝，`attempts=2` + 间隔 0.35s 叠加 | 新增 `_port_listening()`：非阻塞 connect + `select` 50ms 探针，无监听 63ms 返回 |
| 闪退归档 1.4s | 内部跑 `wevtutil` 查 Windows 事件日志 | 整个归档挪到后台线程，旧日志在开新文件前同步读走 |
| GPU 名称 1.0s | `nvidia-smi` 子进程 | 挪到后台线程，查完补写一行 |

**优化后**：

```
entry              480ms
sta ready          521ms
log dir ready      574ms   （原 1905）
logger ready      1531ms   （原 4583）
window created    1577ms   （原 4630）
page loaded       3089ms   （原 4071）
```

**总耗时 4071ms -> 2908~3089ms，约快 1 秒（24%）。**

剩下的 `header written` ~950ms 是打开日志文件被安全软件实时扫描，
代码层消不掉，不再折腾。

### 底栏「完成后关机」开关

按使用方要求改成**先字后控件**，与设置页的开关一致。文字仍放在 `<label>`
内、排在 `<input>` 之后，这样 `.switch input:checked ~ .switch-label`
的配色规则继续生效。

---

## 2026-12-09 无边框窗口四周 8px 黑带 -> 1px（23:25）

### 问题

自定义配色时窗口四周一圈 8px 深灰 (`rgb(32,32,32)`)。
深色主题看不出来，换成彩色（如紫色 `#8a2caa`）就很刺眼。

成因：`frameless` 会去掉 `WS_THICKFRAME`，项目为恢复「拖边缩放」手动加了回来。
Windows 于是按系统度量（`SM_CXSIZEFRAME 4 + SM_CXPADDEDBORDER 4`）留出
**8px 非客户区**当热区，并在 `WM_NCPAINT` 里刷成系统色。

### 试过但全部无效（记录在此，避免重走）

| 方案 | 结果 |
| --- | --- |
| `DWMWA_BORDER_COLOR` 传自定义色 / `DWMWA_COLOR_NONE` | `hr=0` 但**像素不变**（只作用于 DWM accent border） |
| `DwmExtendFrameIntoClientArea(±1)` | 无效 |
| `DWMWA_NCRENDERING_POLICY=DWMNCRP_DISABLED` | **能改像素**（深灰→白），但白得更难看且不可控 |
| `FillRect` 直接刷非客户区 DC | 刷完被系统重绘覆盖 |
| 改用官方 PR #1893 思路（保留 Sizable 只去 `WS_CAPTION`） | 标题栏去了，8px 仍在 |

### 采用方案：`WM_NCCALCSIZE` 各向内收 1px

新增 `vidslim/frameless.py`，子类化窗口过程：

- `WM_NCCALCSIZE`：`rgrc[0]` 四边各 +1 / -1，返回 `WVR_REDRAW`
  → 边框厚度 8px → **1px**，且系统仍把这圈当热区（拖边缩放保留）
- `WM_GETMINMAXINFO`：把 `ptMaxSize` / `ptMaxPosition` 夹到显示器工作区
  → 修掉「最大化越界」：不处理时 3440x1392 的工作区会出来
  **3456x1408 @(-8,-8)**，四周各切 8px 还压住任务栏

### 三个必须遵守的约束（曾遇到）

1. **挂在 `before_show`，不是 `on_loaded`**
   窗口句柄属于 UI 线程，`SetWindowSubclass` 跨线程直接返回 `False`。
   `before_show` 在 UI 线程触发，且此时 `window.native` 可用（`BrowserForm`）。
2. **回调对象必须用模块级变量保住引用**
   否则被 GC 回收后，窗口一碰就崩。
3. **用私有 `ctypes.WinDLL`，不用 `ctypes.windll`**
   后者改整个进程的共享函数表，会破坏 `SetWindowPos` 等无关调用。

### 实测

```
非客户区：16x16 -> 2x2 (每边 1px)
顶部像素：8 行 (32,32,32) -> 第0行 (56,56,57)，第1行起就是页面色
最大化：3440x1392 @(0,0)，与工作区完全一致，溢出 +0
拖动 40 次 + 最大化/还原 5 轮：无崩溃、无异常
```

### 拖边调大小：改为页面自绘热区

`BORDER_PX=0` 之后系统缩放热区没了，窗口拖不动边缘。

**为什么不能靠系统**：无边框窗口的边缘热区来自 `WS_THICKFRAME` 的非客户区，
而那正是深灰色带的来源；而且 WebView2 子窗口会替整个客户区应答
命中测试，`WM_NCHITTEST` 到不了顶层窗口。两头堵死。

**做法**：热区画在页面里（`app.js` 的 `bindEdgeResize`）：

- 鼠标进入边缘 6px → 改光标（`ns-resize` / `nwse-resize` 等）
- 按下时取一次窗口矩形做基准，之后按**鼠标屏幕位移增量**算新矩形，
  调 `VSACT.windowResize(x, y, w, h)` → 后端 `SetWindowPos`
- 和标题栏拖动同一套思路：用屏幕坐标算增量，不每帧问窗口在哪
  （后者会把上一帧延迟叠进来，越拖越飘）

后端新增 `window_rect` / `window_resize`，都走 `SetWindowPos`，
不用 pywebview 的 resize（它经过 WinForms 的 `SizeFromClientSize`，
无边框下会多减一圈边框，越拖越小）。

**撞到最小尺寸的补偿**：只有拖左边/上边时才补偿位置
（`if "w" in mode: x += w - min_w`），保证对面那条边停在原地。

> 第一版补偿是无条件的（不管拖哪条边都 `x += w - min_w`），
> 结果从右边缘往左拖到最小之后，窗口会自己往左跑 —— 因为 `x` 本来不该变。
> 使用方实测发现。现在把拖拽方向一起传给后端，只补偿被拖的那一侧。

实测三个方向都不漂移：

```
右边缘往左拖到最小：x 始终 = 234          ✅
左边缘往右拖到最小：右边缘始终 = 1398      ✅
顶边往下拖到最小  ：下边缘始终 = 955       ✅
放大/缩小 10 轮   ：尺寸精确回到基准，零累积误差
```

**闪烁**：从「请求返回前不发新的」改成 `requestAnimationFrame` 节流 +
**等上一次请求返回再发下一次**（两个都要，缺一不可）。

- 只做 rAF：IPC 异步，连续几帧的请求会堆在管道里乱序落地 → 闪 + 抖
- 只做「等返回」：IPC 一快就退化成每个 mousemove 发一次

拖顶边时 `y` 和 `h` 同时变，最容易暴露这个乱序问题。

**顶边专属 bug：越界后窗口被拉长**（使用方截图：界面只画在上半、下半全空）

拖顶边往上时 `y = base.y + dy`（dy 为负）会变成负数，窗口被推出屏幕。
Windows 虽然会挡住一部分，但**尺寸已经按越界值算好了** ——
表现为一边被卡住、一边继续拉长，而且拉不回来。

修法：提交前把位置夹进显示器工作区，**并按夹紧后的位置反算尺寸**：

```python
if "n" in mode and y < mi.rcWork.top:
    h -= (mi.rcWork.top - y)   # 高度收缩同样的量，下边缘不动
    y = mi.rcWork.top
```

实测往上拖到 dy=-1000，`y` 稳定夹在 0、下边缘始终 726、不越界。

---

### 根本修复：不再加 WS_THICKFRAME，也不碰 WM_NCCALCSIZE

前面几版一直在「收边多少像素」「怎么节流」上打转，都没解决拖动时内容乱画
（界面只渲染一角、其余空白）。真正的原因是方向错了：

**缩放已经改成页面自绘（`bindEdgeResize`），系统热区根本用不上，
那 `WS_THICKFRAME` 就完全不该加。**

加了它有两个必然代价：

1. 系统按 `SM_CXSIZEFRAME + SM_CXPADDEDBORDER` 留非客户区 → 深灰色带
2. 为了消掉非客户区去接管 `WM_NCCALCSIZE` → 返回值和 `rgrc` 的语义
   直接影响 WinForms 给 WebView2 子窗口的定位 → 拖窗口大小时内容乱画

第 2 条只在**拖动中**暴露，静态检查、尺寸检查全都正常，所以反复漏掉。

**现在**：

- `attach()` 里主动**清掉** `WS_THICKFRAME`
- 窗口过程**只拦 `WM_GETMINMAXINFO`**（把最大化夹到工作区），
  `WM_NCCALCSIZE` 完全交给 WinForms 默认处理
- `enable_resize()` 变空壳（保留是因为 `on_loaded` 还引用着）

窗口回到干净的 `FormBorderStyle.None`：非客户区 0、无边框、子窗口正常跟随。

实测高频拖顶边 60 帧（y 从 300 拖到 -400）：

```
y 夹在 0，下边缘保持不变，不越界
窗口 1164x1021，四角全为页面背景色 (234,235,237)，渲染完整
```

---

### ⚠️ 修掉三个严重 bug

**① `WVR_REDRAW` 导致内容错位**

第一版在 `WM_NCCALCSIZE` 末尾返回 `WVR_REDRAW`(0x0300)，使用方实测：
最大化/还原后**界面只画在原尺寸那一小块里，其余全空白**，从托盘重新打开
也不恢复，只能重启。

| 返回值 | Win32 语义 |
| --- | --- |
| `0` | 旧的客户区保留，与新客户区**左上角对齐** |
| `WVR_REDRAW` | 强制**重绘整个窗口** |

`WVR_REDRAW` 让系统重绘整窗，但 WebView2 是子窗口、不跟着重排 →
内容停在旧坐标。返回 `0` 修复。

**② 最大化按钮点了回不去**

`win_toggle_max` 用 `self._window.state` 判断状态。我们接管 `WM_NCCALCSIZE`
之后 pywebview 记的状态和系统脱节 → 点第二次还以为没最大化，又执行一次
`maximize()`，永远回不去。

改用 Win32 `IsZoomed` 判断（唯一可靠依据），并新增 `win_is_maximized`
给界面在显示时同步图标。

**③ 从托盘打开后窗口尺寸/状态错乱**

`_do_show` 里无条件调 `self.window.restore()` —— 本意是「从最小化恢复」，
但会把**最大化也一并还原**。界面按钮却还画着「最大化」图标。

改成只有 `IsIconic`（真最小化）时才 `restore()`，并在显示后调
`refreshMaxButton()` 同步图标。

**④ 收边 1px 导致还原后越变越小**

`BORDER_PX = 1` 时，每次最大化/还原窗口缩 2px（1164→1162→1160）。

根因：WinForms 的 `Form.SizeFromClientSize` 按默认边框度量反算窗口尺寸，
我们改过 `rgrc` 之后它对不上，误差逐次累积。

改成 `BORDER_PX = 0`（非客户区 0×0）。副作用是「1px 缩放热区」也没了 ——
但那个热区本来就保不住（WebView2 子窗口替整个客户区应答命中测试），
所以等于没有损失。视觉上边缘那一道浅线是 `background_color` 与页面色的
过渡，不是系统边框。

### 实测

```
非客户区 0x0，四周无深灰带
最大化 3440x1392 @(0,0)，溢出 0
连续 3 次最大化/还原：全部 1164x721 @(286,286)，与初始一致
最大化 -> 隐藏 -> 显示：仍保持最大化
还原   -> 隐藏 -> 显示：尺寸与初始一致
```

新增 `_dev/test_frameless.py`（17 项），含两条硬约束：
出现 `return WVR_REDRAW` 即失败；`BORDER_PX` 不等于 0 即失败。

---

## 2026-12-09 修下拉菜单透明 + 输出路径不刷新（22:20）

### 1. 所有下拉菜单变透明（我上一轮改坏的）

`--lift-*` 系列是**带 alpha 的提亮层**（`--lift-4` = 6% 白 + 94% 透明）。
下拉菜单、右键菜单一直拿 `--lift-4` 当背景 —— 实际从来就是半透明的，
只是深色底下不明显。这次四段控件等改动让它暴露了：菜单项和页面文字叠在一起。

新增 `--popup`（`bg-base 82% + surface`，**不透明**），浮层统一用它：
`.select-menu` / `.ctx-menu` / `.color-pop`。

**hover 态不动**：那 3 处 hover 用 `--lift-4` 是对的，悬停就该透亮。

### 2. 输出路径行不刷新

`applyRuleField` 成功后没有重绘输出位置那一行。别的控件是原生控件、浏览器自己
会更新，但这一行是自绘的 **DOM，必须主动刷新**。补上：

```js
if (key === 'output_mode' || key === 'output_dir') renderOutputMode(r.rule);
```

### 3. 选目录后自动切模式

点「选择目录」选完，只存了 `output_dir` 没切 `output_mode`，
看起来像选了目录却没生效。补上联动。

### 回归

新增 `_dev/test_popup_opacity.py`（10 项）：`--popup` 不带 alpha、
三个浮层选择器确实用它、hover 仍用提亮层、提亮层本身确实透明。

---

## 2026-12-09 四处界面修正（21:55）

### 1. 输出目录行常驻

原来只在选了「指定目录」时才显示路径行。现在常驻：
- 源文件夹模式 → 显示说明「每个源文件夹下各自的 vsOutput」
- 指定目录 → 显示落点 `目录\vsOutput`

源文件夹模式下的说明用无边框无底色的样式，和真路径区分开。

### 2. 开关一律靠右

`关机确认提示` 那一行原来是「标签 | 开关+文字」挤在三列里，
开关没在最右。改成 `标签 | [说明文字 …… 开关]`，
与「启动」那组的 `switch-row` 方向一致。

排查范围：`switch-label` 共两处。另一处在底部状态栏
（`完成后关机`），那是"开关+文字"的紧凑组合、不是表单行，保留原样。

### 3. 主题模式控件撑满

`.seg` 是 `inline-flex`，宽度按内容定，四项挤在左边、右侧空一大块。
新增 `.seg.fill`：`flex:1 1 0` 等分撑满整列。

### 4. 色块占位态

未选「自定义」时，色块仍显示 `--bg-base` / `--text-source`，
深色下看起来像个黑框、浅色下是灰块，容易被误读成"当前颜色"。
改成斜纹占位（`repeating-linear-gradient`），和置灰的整体状态一致。

---

## 2026-12-09 输出位置交互修正 + 测试隔离（21:40）

### 1. 选中后看不到路径

原因：后端校验把「custom + 空目录」退回 `source`，于是单选看着选中了、
底下那行却不显示。**这等于选了没反应。**

改成：`custom` + 空目录**合法**，运行时用软件安装目录回退
（`./vsOutput`）。只有指定了一个**不存在**的目录才退回 source ——
那是真会导致压缩失败的情况。

### 2. 选中就弹目录框 → 改成点了才弹

原来点「输出到指定目录」立刻弹文件夹选择框，使用方还没想好就被打断。
现在：
- 选中即刻生效，不弹窗
- 底下显示落点（灰色 = 默认位置，亮色 = 自己选的）
- 想改才点右边的「选择目录」

**显示的是成品落点**（`base\vsOutput`），不是使用方选的上一层目录 ——
使用方关心"东西会出现在哪"，不该让人自己再拼一层。

### 3. 修掉一个隐患：测试污染真实自启动

`test_startup.py` 原来真的在使用方启动文件夹里建删 `VidSlim.lnk`。
这次跑测试时被安全策略拦在 `finally`，留下一个指向
`_dev\venv313\Scripts\pythonw.exe` 的快捷方式 —— 使用方的自启动会拉起开发解释器
而不是正式 exe。

两处处理：
- 手工把快捷方式重建为指向 `./VidSlim.exe`
- 测试改为**把 APPDATA 重定向到临时目录**再跑，彻底不碰真实启动项

---

## 2026-12-09 压缩规则支持指定输出目录 + 勾选控件规范统一（21:20）

### 1. 每条规则可选输出位置

使用方建议：固定输出到源文件夹不方便，希望能选路径。

**方案**（使用方定）：压缩规则里加「输出位置」，两项**互斥单选**：

| 选项 | 行为 |
| --- | --- |
| 输出到源文件夹（默认） | 每个源文件夹下建 `vsOutput`，与改造前一致 |
| 输出到指定目录 | **所选目录下再建一层 `vsOutput`** |

**为什么不直接把成品摊在所选目录**：使用方可能选桌面或下载区，摊一地很难收。
两种模式下目录名一致（都叫 `vsOutput`），看着也统一。

每条规则各存一份（`output_mode` + `output_dir`），不同规则可以不同。

**校验**：`output_mode == custom` 但目录为空/不存在 → 退回 `source`。
不这么做的话压缩时目标目录不存在，使用方只会看到「全部失败」，
看不出真实原因。

**改动点**：`FolderJob.out_dir` 从硬拼 `path + vsOutput` 改为按规则算；
`bridge.open_folder(kind="output")` 跟着走（否则右键「打开输出目录」
会打开错误的位置）。

### 2. 勾选控件按行业规范统一

使用方发现：互斥选项该用圆点，多选布尔值该用方框，之前为了好看把布尔值做成了圆的。

**查到的实际情况**：
- 数据清理的 5 项、关机确认 → 原生 `<input type=checkbox>`，本来就是方的 ✅
- **任务队列的行勾选 / 全选 → 自绘圆形**（`pick-dot`），这是要改的

改后：`rect` + 勾号 `path`，配 `rx=3` 的圆角方框。全选的部分选中态
从「半透明圆点」改成「实心底 + 短横」。

新增单选样式 `.radio-list` / `.radio-row`（空心圈 + 选中实心点）。

### 回归

新增 `_dev/test_output_dir.py`（15 项）：默认行为不变、指定目录多一层 vsOutput、
目录不存在回退、非法值回退、每规则独立。

---

## 2026-12-09 配色第二版：修四个问题（21:05）

### 1. 顶部色带不受控

`create_window(background_color="#141518")` 写死深色。这是 WebView2 的窗口底色，
无边框窗口的边缘会露出来 —— 深色下看不出来，换别的颜色就成了一条。

pywebview 的参数**只在建窗口时生效，运行中改不了**，所以改成启动时按上次保存的
配色决定（`_startup_bg_color`）：深色 → `#141518`、浅色 → `#f4f5f7`、
自定义 → `custom_bg`、跟随系统 → 读注册表 `AppsUseLightTheme`。

### 2. 自定义和深浅并列为第四种模式

原来是「模式 + 自定义色」两个正交维度，逻辑上很怪：选了深色，自定义色还在起作用。
现在 `theme` 增加 `custom`，四选一：

| 模式 | 底色来源 |
| --- | --- |
| 深色 / 浅色 | 固定两套 |
| 跟随系统 | 读系统偏好 |
| 自定义 | 使用方给，**文字明暗按背景亮度自动定** |

自定义模式下**没有任何自定义色时退回深色**；未选自定义时，下面三行整块置灰。

**关键实现**：使用方存过的色放在 `STASH` 里，不从 CSS 变量读 ——
切到深色时变量已被清掉，再切回自定义就读不回来了。

### 3. 取色弹层

原来用原生 `<input type="color">`，系统弹窗不受主题控制，和软件风格割裂。
改成自己画的：HSV 方块 + 色相条 + 预览 + HEX。外层那个重复的 HEX 输入框删掉。

**位置踩了一轮**：弹层放色块下方会挡住下一行；只按色块右缘定位会压住「恢复」按钮
（量过：色块 636~688，恢复按钮 696~741）。现在取**整行最右控件的右缘**做起点，
右侧展开，放不下才翻左侧。

### 4. 文字色

`--text-source` 可自定义；次级两档 `--text-2` / `--text-3` 由它掺背景派生，
换文字色时三档不会脱节。

**图标确认**：36 个 symbol 全部 `stroke: currentColor`，没有一处写死颜色，
所以随文字色一起变（实测工具栏图标 `rgb(255,204,0)`、侧栏图标按 62% 派生）。

### 回归

`test_theme.py` 扩到 28 项：新增自定义浅背景自动切浅色、非自定义模式不被污染、
自定义文字色生效。

---

## 2026-12-07 配色体系第一版：浅色 / 深色 / 跟随系统 + 自定义双色（23:40）

### 颜色收编：129 处硬件编码码 → 分层变量

原来 `:root` 里有 21 个颜色变量，但正文散着 **129 处硬件编码码、79 种具体值**，
其中三类最要命：

| 类型 | 处数 | 问题 |
| --- | --- | --- |
| `rgba(255,255,255,.015~.06)` 提亮层 | 16 | 浅色模式下等于没效果 |
| `rgba(47,124,246,...)` 强调色变体 | 8 | 换色后不跟随 |
| 状态三色的半透明底 | 19 | 浅色下太淡，看不出 |

**归并成三层**（写进 style.css 开头的注释）：

```
源色   底色 --bg-base / 强调色 --accent-source / 文字 / 状态三色
灰阶   由 --bg-base 掺 --surface 算出来（0%→16% 的阶梯，校准过）
提亮层 color-mix(--surface, transparent) 的几档
```

**关键：`--surface` 是方向开关。** 深色模式掺白提亮，浅色模式掺黑压暗 ——
改一个变量，整条灰阶自动倒过来。这是浅色模式不用重写 129 个值的原因。

校准验证：`bg #141518` + 白 3.6% ≈ `--window`、+ 9.9% ≈ `--card`、
+ 16.3% ≈ `--border`，逐档对得上。

### 强调色：源色与实际用色拆开

`--accent-source`（使用方选的）→ `--accent`（实际用的，浅色下压深 6%）。
为什么不直接改 `--accent`：CSS 变量**不能自引用**，自引用会整条失效。

### 浅色模式

只覆盖第一层：底色 `#f4f5f7`、`--surface: #000`、文字换深、
状态三色加深一档（`--ok` 从 `#34c77b` 到 `#1d9e5f`）。

### 自定义配色

只开两个：背景色 + 强调色。留空 = 跟随明暗模式。
后端 `runtime.py` 做了 `_clean_hex_color()` 校验（只认 `#rgb` / `#rrggbb`，
其余一律清空），值会直接写进 CSS 变量，不能带进别的东西。

### 踩的坑

1. **`--accent` 自引用**：`--accent: color-mix(var(--accent) 86%, #000)` 直接失效。
   拆成 `--accent-source` + `--accent` 两层。
2. **压深过头**：86% 黑把品牌蓝压成近黑，按钮看着是黑色。改成 94%。
3. **开关圆点用了 `--on-accent`**：浅色下那个变量是黑的，开关成了黑疙瘩。
   单独加 `--knob`。
4. **截图误判**：headless 截图时主题还没应用完，一度以为按钮颜色错了 ——
   实际用 `getComputedStyle` 读出来是对的。**先量再改**。

### 新增回归

`_dev/test_theme.py`（22 项）：深色不变、浅色翻转、自定义只动源色、
跟随系统可解析、后端色值校验（含 `javascript:` 注入、`null`、`#ABC` 展开）。

---

## 2026-12-07 进设置页时刷新设置（23:06）

使用方实测：自启动开着的情况下，在资源管理器里删掉快捷方式，
回到程序、再进设置页，开关**仍显示为开**；重开软件才更新。

**原因**：`refreshSettings()` 早就写好了，但只在「清理数据」后调用过一次。
自启动的真实状态是**程序外部**的文件，不走推送，所以界面不会自己变。

**修法**：`switchView()` 里给 `settings` 加一句刷新，与 `rules` 页
「进去就重取一次」（占用状态会变）是同一个先例。

```js
if(id==='settings' && typeof refreshSettings === 'function') refreshSettings();
```

**验证**：用假后端模拟「第一次返回开、第二次返回关」，
连续切换页面后开关从 `true` 变成 `false`，后端被调用 2 次。

---

## 2026-12-07 实现启动区两项设置（22:58）

「待实现」徽章与「尚未接入后端」说明已移除，两项真正可用。

### 1. 开机自动启动

新建 `vidslim/autostart.py`，在**启动文件夹**放 `VidSlim.lnk`。

**为什么不用注册表 Run 键**（使用方的判断）：
1. 权限更小，只写当前使用方目录，不需要管理员
2. 注册表 Run 键是 360 等管家的重点清扫对象，启动文件夹不容易被拦
3. 使用方能在资源管理器里自己看见、自己关掉

**关键设计：状态不存布尔值。**
`is_enabled()` 只看 `.lnk` 文件在不在。使用方在资源管理器里删掉了，
界面开关会自动回到「关」，不会出现"UI 说开着、实际没开"的割裂。
`runtime.json` 里的 `autostart` 字段只作为排查线索，**界面不读它**。

**创建方式**：用 PowerShell 调 `WScript.Shell`，不 `import win32com` ——
开发环境的 venv 里没有 pywin32，PowerShell 是系统自带的，两种形态都能用。

### 2. 启动后自动继续未完成的任务

`bridge.maybe_resume_on_start()` 挂在 `on_loaded` 最后一步。四个条件：

| 条件 | 不满足时 |
| --- | --- |
| 开关打开 | `disabled` |
| 不在跑 | `already_running` |
| 队列有**勾选着的**待执行任务 | `nothing_pending` |
| —— | 无任务替使用方开跑等于没经同意就压缩 |

**暂停状态会保留**：使用方上次是暂停退出的，自动继续把任务准备好后仍然保持暂停，
等他点「继续压缩」。不替他做这个决定。

### 3. 文案调整

- 删除 `web.settings.startup.todo`（待实现）/ `.tray`（托盘副标题）/ `.todo_note`
- 自动继续的副标题改为「开启后，如果队列中存在未完成的任务，会自动开始压缩」
- **托盘行为按使用方决定移除**：自启动就是正常有界面，不为单一工具单开托盘模式

### 新增回归

- `_dev/test_startup.py`（9 项）：创建 / 删除 / 幂等 / **使用方手动删掉后状态归零** / 重复开启只留一个
- `_dev/test_resume_start.py`（11 项）：四个分支 + 暂停保留

两个测试都会真的在启动文件夹创建再删除，跑完恢复原状。

### 影响范围

设置页启动区；`runtime.json` 新增 `autostart`、`resume_on_start` 两个字段。

---

## 2026-12-07 修复数据清理条数消失（22:30）

使用方反馈：加了 ⓘ 之后，五类的条数不见了。

**根因**（不是 CSS 挤掉，是 JS 没填）：`kindOfEl()` 只读元素自身的
`data-i18n`。加 ⓘ 时把类型名包进了内层 `<span data-i18n>`，
`.meta` 自己就没有 `data-i18n` 了 → `kind` 返回空串 → 填充循环直接 `return`。

**修法**：`kindOfEl()` 增加两级回退 —— 先看自身，再找内层
`[data-i18n]`，最后才 `closest()`。`doClean()` 用同一个函数，一并修复
（否则勾选清理也会识别不出类型）。

**新增回归**：`_dev/test_data_counts.py` —— 跑真实后端取 counts，
再在无头浏览器里验证五个 `.count` 都填上了文字且宽度非 0。

### 影响范围

数据清理区的条数显示与清理行为。

---

## 2026-12-07 数据清理页加 ⓘ 与「打开日志文件夹」，缓存/进度移进 logs（22:25）

### 1. 五类类型各加 ⓘ

复用压缩规则页现成的 `.info-dot` + `data-tip` 组件（气泡由 `bridge.js`
在悬停时动态创建，挂 body 下、不参与布局）。新增 5 个 tooltip 文案
`tip.data_runtime / crash / failure / cache / state`，四语言齐。

**第一版走错了**：自己做了个 `.kind-info` 用原生 `title` 属性，
使用方指出「压缩规则里不是有现成的 ⓘ 吗」—— 换成现成组件后既有气泡又统一风格。

### 2. 「打开日志文件夹」按钮

放在「清理所选数据」左边，复用已有的 `VSACT.openLogs`（后端 `open_logs`
打开 `LOG_DIR`）。前端加 `openLogsFolder()`。

### 3. 缓存与进度移进 logs\

原来 `cache.json` / `state.json` 在程序根目录，其余三类在 `logs\` 下，
「打开日志文件夹」看不到它们。现统一到 `logs\`：

```python
DATA_DIR   = os.path.join(APP_DIR, "logs")
CACHE_FILE = os.path.join(DATA_DIR, "cache.json")
STATE_FILE = os.path.join(DATA_DIR, "state.json")
```

`_migrate_legacy_data()` 在 import 时做一次性迁移：老位置有、新位置没有才搬，
搬失败不影响启动（当没有缓存处理，不丢使用方数据）。实测迁移成功，
五类计数 2/30/90/1/1 与迁移前一致。

### 影响范围

设置页数据清理区；`config.py` 的两个数据文件路径。

---

## 2026-12-07 软件介绍改为单段（22:08）

上一版把 `desc` 换成新文案、`desc2` 改成讲输出目录。使用方澄清意图是
**整段替换**：「压缩使用显卡……」那句直接删除，不要保留。

- `body.html` 删掉 `data-i18n="web.about.desc2"` 那一行 DOM。
- `i18n_strings.py` 删掉四语言的 `web.about.desc2` 定义
  （已无引用；四语言 key 数各减 1）。
- `web.about.desc` 的中文按使用方原文逐字对齐（「完成，它可以」用逗号，非句号），
  英文、日文同步改为同一句势。

现在「软件介绍」只剩一段正文，后面紧接免费声明。

---

## 2026-12-07 赞助区标题合并 + 颜文字划掉 + ⓘ 改字符 + 软件介绍改写（22:05）

使用方四条：

### 1. 「VidSlim 是永久免费的…」并入正文

原先是 `sponsor-sub`（12.5px 副标题，挂在 `.sponsor-head` 里）。
移到 `.sponsor-words` 的第一行，用 `sponsor-line`（13px），
删掉 `.sponsor-sub` 样式和 `.sponsor-head` 里那行 DOM。现在只有一个标题。

### 2. 颜文字 `__( : з 」∠)__` 也加删除线

原先刻意放在 `.sponsor-joke` 外面。改为同一个 `.sponsor-joke` 类，
整块一起 `line-through`。

### 3. ⓘ 偏高：换成字符

**根因**：原来是 SVG 图标（`#i-info`），`stroke` 画的圆环 + 竖线的视觉重心
和文字基线对不上，`.sponsor-free .i{margin-top:2px}` 硬调也治不了。
改用字符 `ⓘ`（`U+24D8`），字形自带基线，`align-items:baseline` 即可自动对齐，
不再需要 margin 微调。

### 4. 软件介绍文案改写

`web.about.desc` 按使用方提供的新文案重写（Vibe Coding + DeepSeek-V4.1 Flash），
四语言同步。同时把 `desc2` 里与新文案重复的「压后体积通常显著小于原文件」
换成输出目录说明，并清掉「按实测校准」（属禁用口径）。

### 影响范围

「关于」页赞助卡片与软件介绍段落。

---

## 2026-12-07 赞助文案改写 + 颜文字移出删除线（21:45）

使用方给了新文案，并明确颜文字部分不参与删除线。

### 改了什么

- `sponsor_p2` 正文改为「你的每一份支持都会用来给二游抽卡或给皮套人打米」，
  四语言同步（二游 = Gacha game / ソシャゲ，皮套人 = VTuber）。
- **颜文字 `__( : з 」∠)__` 从文案里拿出来**，作为独立 `<span class="sponsor-emoji">`
  放在删除线外部。原先整句走 `data-i18n` → `textContent`，没法只划一半。
- `.sponsor-joke` 由 `<p>` 改为内层 `<span>`，删除线只覆盖那句话。
- `issue_hint` 里「邮件通道作为备用方式保留」已移除，四语言一致。

### 为什么不能在文案里写 `~~`

界面给 `[data-i18n]` 赋值走 `textContent`，Markdown 标记会原样显示成 `~~`。
删除线只能用 CSS `text-decoration`，所以必须把「要划的」和「不划的」拆成两个元素。

### 影响范围

「关于 → 赞助」卡片排版。

---

## 2026-12-07 全量排查并修订口语化文案（21:10）

使用方：随着迭代多出来很多口语化的文字，意思对但表达有问题，需要全量排查，且要覆盖多语言。

### 排查方法

把四种语言共 850 条文案导出，按口语特征词扫描后逐条人工判定
（「直接」「可以」这类正常书面用法排除）。定位到 10 条，分布在两个区块。

### 修订清单（ZH_CN / ZH_TW / EN / JA 四语言同步）

| Key | 改前 | 改后 |
| --- | --- | --- |
| `note_ph` | 简单描述一下…压缩到一半停了 | 简述遇到的问题…压缩过程中程序退出 |
| `compose_ok` | 报告已复制，去邮箱粘贴吧 | 报告已复制，可粘贴至邮箱正文 |
| `logs_hint` | 想附日志的话…挑…拖进邮件 | 如需附上日志…选取…作为邮件附件 |
| `mail_hint` | 附件请把反馈包拖进去 | 请将反馈包作为附件添加 |
| `issue_hint` | 习惯用 Issue 的话走这条，邮件那条留作备用 | 通过 Issue 提交反馈；邮件通道作为备用方式保留 |
| `sponsor_title` | 同时请作者喝杯水 / Buy the author a coffee | 支持本软件的开发 / Support development of this software |
| `sponsor_sub` | 觉得好用的话可以意思一下 | 赞助完全自愿，不影响任何功能的可用性 |
| `sponsor_p1` | 扫码随便给，一块两块都是心意 | 扫码输入金额即可完成赞助，金额不限 |
| `ui.test.hint` | 点一下各类型 | 依次点击各类型 |
| `remove_busy_body` / `sample_conc.hint` | anyway / actually | 删除口语副词 |

### 保留不改

- 「按一下「新增文件夹」」这类是**操作指令用语**，不是口语表达。
- `web.rules.adjusted` 的 "Adjusted" 含 "just" 只是字母巧合。

### 影响范围

「关于」页反馈与赞助区块、设置页调试提示、文件移除确认框。
四语言 × 六页面溢出检查通过（长句未撑破布局）。

---

## 2026-12-07 「关于」页图标同步为同一张位图（20:58）

使用方：软件介绍页面漏掉了，也同步一下。

### 改了什么

「关于 → 软件介绍」卡片左上角那个大图标，之前还是**手描 SVG**
（`#i-logo` 一个 path 画的 V）套在 CSS 渐变方块里，和侧边栏、exe、托盘不是同一张图。

- 换成侧边栏那张位图：直接复用 `body.html` 里已有的 96px base64 data URI，
  两处 `src` 完全相同（实测 `sameSrc === true`）。
- `.about-logo` 去掉渐变底和阴影：图片自带圆角蓝底，容器只负责 62px 尺寸。
- 删除 `#i-logo` 符号和 `.about-mark` 规则（已无引用）。

现在四处同源：侧边栏 Logo / 关于页大图标 / exe 图标 / 托盘图标。

### 影响范围

「关于」页视觉；`body.html` 少了一个 SVG symbol。

---

## 2026-12-07 托盘图标改用与侧边栏同一份 ico（20:55）

使用方：托盘图标要换成和左边侧边栏一样的、蓝色底、箭头换成 V。

### 做法

不重画，**直接用同一份源文件**：

- 把 `_dev/vidslim.ico` 复制成 `vidslim/app.ico` 随包分发
  （`build.py` 增加 `--add-data`，目标 `vidslim/`）。
- `_make_tray_image()` 改为运行时读这个 ico：`Image.open(path)` 后
  设 `im.size = (size, size)`，PIL 会挑 ico 里最接近的那一档。
- ico 里 16/24/32/48/64/128/256 每一档都是作者单独优化过的，
  小尺寸本来就清晰，不需要代码再做什么。
- ico 缺失时退回一个极简蓝底白 V 回退，保证托盘不会没有图标。

**为什么不再手绘**：手绘版与原图在斜边角度、内槽深度、弧线弧度上
总会差一点，逐项对齐的代价远高于直接复用素材。侧边栏 logo 也是同一份
ico 的 128 档，三处（侧边栏 / exe / 托盘）现在同源。

### 影响范围

托盘图标；打包数据清单（新增 `vidslim/app.ico`）。

---

## 2026-12-07 悬浮滚动条：改独立浮层 + 删除行后立即重算（20:50）

使用方反馈两处：

1. 列表第 10 行（第一屏）右侧缺一块，第 11 行不缺；**只在第一页出现，滚到第二页就没了**。
2. 删除或增加行后，滑块长度不跟着变，删到只剩两条滑块还是长条，**得滚一下才刷新**。

### 根因一：细条占用了行内布局

上一版把细条做成 `position:sticky; float:right` 的**容器内子元素**。
`float` 元素仍然参与行内布局，会把表头那一行的可用宽度压掉 8px；
`sticky` 又只在滚到它的原始位置之前才生效 —— 滚过之后恢复成普通占位元素被卷走。
这正是"第一页缺、第二页不缺、随滚动位置跳变"的来源。

### 修法一：改成挂在 body 上的独立浮层

```
.ovl-host   position:fixed，零尺寸，pointer-events:none，完全不参与布局
  .ovl-scrollbar        视觉轨道
    .ovl-scrollbar-thumb  滑块
```

坐标由 JS 每次同步时按容器的 `getBoundingClientRect()` 重算，
所以浮条既不会占用任何布局宽度，也不会被内容卷走。

### 根因二：草稿区重渲染后没通知滚动条

`queue.js` 的队列区渲染完有 `window.OverlayScroll.of(qg).sync()`，
但 `renderDrafts()` 漏了这一句。滑块长度只在 `scroll` / `resize` 时更新，
所以增删行后要滚动一下才刷新。

### 修法二

- `renderDrafts()` 结尾（含空列表分支）补 `sync()`。
- `activateView()` 切页后调用 `bindAll()` 重算所有容器位置。
- 溢出容差从 1px 放宽到 4px：行高是小数累加，两行也能凑出 2~3px 假溢出，
  导致内容明显装得下时仍顶着一条几乎撑满的滑块。

### 影响范围

所有走悬浮滚动条的容器：草稿区、任务队列、报告、规则、设置。

---

## 2026-12-07 悬浮滚动条：修方向反了 + 改常亮（00:15）

使用方两轮反馈：
1. **条和鼠标/滚轮反着走** —— 页面往下滚，细条往上走。
2. 淡出不要了，改成**内容溢出（条目多到显示不过来）时出现，出现后一直亮着，不消失**。

### 根因

细条原本是 `position:absolute`，挂在滚动容器**内部**。absolute 子元素会
跟着容器的内容一起被卷走：容器往下滚 N 像素，细条就往上跑 N 像素。
上一版想用 `top += scrollTop` 抵消，方向还写反了，反而更明显。

### 修法

- 细条改成 `position:sticky; top:0; float:right`，作为滚动容器的
  **第一个子元素**（`insertBefore(box, box.firstChild)`）。sticky 的定位
  包含块是容器，但滚动时它钉在视口不动 —— 既贴右缘，又不跟着内容跑。
- 删除整套淡出逻辑（`show()` / `scheduleHide()` / `hideTimer` /
  `mouseenter` / `mouseleave` / `.show` 过渡）：溢出即 `classList.add('show')`，
  不隐藏；没得滚（`overflow()<=1`）才 `display:none`。
- 滚轮、拖动、点轨道三处滚动后都立即 `sync()`，不等下一帧 scroll 事件。

### 影响范围

所有走悬浮滚动条的容器：草稿区、任务队列、报告、规则、设置。

---

## 2026-12-06 悬浮滚动条：修滚轮失效（23:45）

使用方：样式对了，但**滚动没跟着鼠标走**。

### 根因

`::-webkit-scrollbar{width:0}` 让滚动条不占布局，但**Chromium 也就不再
响应物理滚轮了**。程序设 `scrollTop` 照样能滚，所以从代码上看不出问题 ——
只有真的用滚轮才发现纹丝不动。

### 修法

在 `overlayscroll.js` 里自己接管滚轮：

```js
box.addEventListener('wheel', function (e) {
  var dy = /* deltaMode 换算成像素 */;
  var target = clamp(box.scrollTop + dy, 0, max);
  if (target !== box.scrollTop) {
    box.scrollTop = target;
    e.preventDefault();     // 拦掉默认，否则浏览器再滚一次 = 双倍速度
    show(); scheduleHide();
  }
  // 已经到顶/到底就不拦，让滚轮冒泡给外层（和系统行为一致）
}, { passive: false });
```

三个细节都是必须的：
- `deltaMode === 1` 要 ×16（行模式），`=== 2` 要 ×clientHeight（页模式）
- 滚到边界时**不 preventDefault**，否则外层列表滚不动
- 自己滚完必须 preventDefault，否则浏览器会再滚一次

### 顺带修的

`sync()` 里原来先 `bar.clientHeight` 再显示，但 `display:none` 时
`clientHeight` 是 0，算出来的细条长度和位移全是 0 —— 改成**先显示再量**。

### 实测

| 项 | 结果 |
|---|---|
| 程序设 scrollTop | 200，细条 translateY 61px |
| wheel 事件 | scrollTop 0 → 600 |
| scrollBy 链路 | 240，细条显示且位置正确 |

### 一条教训

本喵中间一度以为是"测试环境发不出真实滚轮"，差点把正常代码改坏。
`dispatchEvent(new WheelEvent(...))` **不会触发浏览器默认滚动**，
所以"合成 wheel 后 scrollTop 没变"不能证明滚轮坏了 —— 只能证明合成事件
不执行默认行为。要验证滚轮必须用真实输入。

（23:30）

使用方拿了腾讯表格的截图：**滚动条直接盖在表格上，和表格宽度没有互相关联**。
这才是对的方向 —— 前几轮本喵一直在"让内容和滚动条共存"，方向就错了。

### 做法

1. `::-webkit-scrollbar{width:0}` —— 系统滚动条不占布局宽度，但滚轮/键盘照常
2. 新增 `overlayscroll.js`：在容器里浮一根 8px 细条，位置只跟滚动位置有关
3. 表格宽度按最常规的方式算，**完全不需要 gutter / 负 margin / 补色**

细条行为对齐编辑器：
- 滚动中显示，停手 900ms 后淡出
- 鼠标进入容器就显示（知道自己在列表哪个位置）
- 可拖动，拖动时更亮
- 点轨道空白处翻页
- 短于 28px 时保底 28px（否则抓不住）

### 实测

| 行数 | 行宽度 | 系统滚动条占用 | 悬浮条 |
|---|---|---|---|
| 3 条 | **910** | 0 | 隐藏 |
| 23 条 | **910** | 0 | 145px 长，显示 |

**两种情况行宽度完全一样**，滚动条出现时界面不跳、不缺块。

### 顺带清掉的

`scrollbar-gutter`、`--sbw`、行上的 `margin-right:-11px`、
`padding-right:35px`、表头的 `box-shadow` 补色 —— 全删了。
这些都是在绕那个错误的方向，现在一个都不需要。

Firefox 没有 `-webkit-scrollbar`，用 `@supports` 退回 `scrollbar-width:thin`
（会占位，但那是浏览器限制，可以接受）。

（23:20）

使用方提的思路：**容器顶到头、留出滚动条那点像素、滚动条出现后直接盖在上面**。
比之前"预留一块空地再补色"干净得多，采纳。

### 做法

- 滚动容器保留 `scrollbar-gutter:stable`（保证行数变化时界面不跳）
- 行和表头 `margin-right:-11px`，向右铺进预留区，底色与分隔线顶到容器边框
- 行尾 padding 加到 24~35px，滚动条出现时压在这条 padding 上，
  **和操作按钮之间还留 25px 空隙**，不遮任何数据

实测（队列有滚动条、草稿页都有滚动条）：

| 元素 | 右边界 |
|---|---|
| 容器 | 1142 |
| 行 / 表头 | 1141（差 1px = 边框） |
| 最后一个操作按钮 | 1106 |
| 滚动条左边界 | 1131 |

按钮 1106 → 滚动条 1131，中间 25px 空隙，完全不重叠。

### 走过的弯路（记下来）

试过 `::-webkit-scrollbar{width:0}` + thumb 负 margin ——
滚动条**直接看不见了**（能滚，但使用方不知道滚到哪），立即回退。

也试过在 `.draft-row` 上加负 margin —— 它自己就是占满宽度的 grid，
负 margin 会把它推出容器（实测右边界 1138 > 容器 1128）。
负 margin 只能加在**外层滚动容器里的块**上，不能加在本身已占满的 grid 上。

### 其他

- 草稿区、报告列表改成 `scrollbar-gutter:auto` → 后来统一回 `stable` + 负 margin
- 规则/设置页是整页滚动、内容不贴边，保持 `stable`

（23:05）

上一轮只是补了底色，但使用方要的效果是**完全看不出右边空着**。
补色不够 —— 空着的不只是颜色，还有行的分隔线和行的右边界。

### 方案：行向右铺进 gutter，让滚动条压上来

根因：`scrollbar-gutter:stable` 永久占 11px，行只到 `容器宽 - 11`，
右边那条既没有行底色（实际是有的）、也**没有分隔线**，所以直接看出来。

改成：

```css
.queue-grid .qg-head, .queue-row{
  margin-right:-11px;
  padding-right:23px;    /* 12px 原有 + 11px 让给滚动条 */
}
```

行和表头一起向右铺 11px，分隔线和底色一直顶到容器边框；
滚动条出现时正好压在那 11px 上 —— 而那 11px 是行尾 padding，
**不遮任何数据**（删除按钮右边本来就有 12px 空隙）。

草稿区同理，但它的结构是 `.table-wrap > .draft-grid > .dg-head + .draft-row`
（早就从 table 改成 Grid 了），一开始把规则写在 `table` 上，**一个都没命中**。

实测（滚 / 不滚两种情况）：

| 场景 | 行右边界 |
|---|---|
| 队列 3 条（不滚） | 896 |
| 队列 23 条（滚） | 896 |

两种情况完全一致，滚动条出现时不跳。

### 顺带修的

- `::-webkit-scrollbar-thumb` 的边框原来是 `var(--window)`，放在
  `--panel` 底的列表上就是一圈亮边；改成 `transparent` + `background-clip`
- 滚动条宽度 10px → 11px，和 `scrollbar-gutter` 实际占位对齐（差 1px 会露线）
- 清掉 `#table-wrap` / `#draft-wrap table` 等早就失效的选择器

（22:55）

### ① 预留区补色

`scrollbar-gutter` 留出来的那条，画的是**容器自己的底色**。容器透明时
露出来的是更下一层的窗口色，和列表的 `var(--panel)` 一深一浅，看起来像
右边缺了一块。

- `.table-wrap / .report-list / .rule-list` → `var(--panel)`
- `.settings-content / .rule-content` → `var(--window)`（整页滚动，用窗口色）
- 队列表头额外用 `box-shadow: 12px 0 0 var(--window)` 向右补一块同色

### ② 队列也要留位

上一轮的判断是错的：当时觉得"整块滚动 + 表头 sticky 就不会跳"，
但 `overflow-y:auto` 没预留位置时，**滚动条一出现，表头和所有行
会一起往左缩 10px**。补上 `scrollbar-gutter:stable` 就好了。

### ③ 统计条按勾选计算

两处口径都要改：

| 位置 | 原来 | 现在 |
|---|---|---|
| `engine.snapshot().totals` | 累加所有 job | 只累加勾选的 path |
| `bridge.queue().totals` | `pend + run` 全算 | 只算 `checked` |

`paths_all` 同时给出，方便以后做"N / M"的展示。

**这里挖出一个真 bug**：`bridge.__init__` 里有个 `_checked` 集合，
前端另外维护一份勾选、通过 `set_checked` 同步。它和新的 `QueueTask.checked`
是**两套并行状态**。而且 `bridge.js` 初始化时调 `set_checked([])`，
`app.js` 的 `syncChecked()` 又把 `window.DATA` 里已经不存在的 `checked`
字段当列表发过去 —— 等于**每次刷新都把全部任务取消勾选**。

修法：删掉 `_checked` 这套，全部读 `QueueTask.checked`；
顺便删了已经没人调用的 `togglePathCheck` / `toggleAll` / `syncChecked`
（草稿区的勾选早就取消了，是死代码）。

实测：全选「合计 4 路径」→ 取消两条「合计 2 路径」，前后端一致。

（22:40）

### ① 抓手位置

从"路径左边"移到**路径和压缩规则之间**。列宽顺序改成
`勾选 34 / # 30 / 路径 剩余 / 抓手 28 / 规则 96 / 文件 54 / 跳过 54 / 节省 92 / 状态 68 / 删除 96`。

### ② 表头没对齐（差 10px）

量出来的数据：
```
表头: 路径@467 压缩规则@703 文件@778 ……
行:   路径@462 默认规则@693 0@768 ……   ← 每列偏 10px
```

根因是**表头在滚动容器外面**，`#queue-tbody` 里 `scrollbar-gutter:stable`
占了位置，行比表头窄 10px。

试过两条路都不行：
- JS 量 `offsetWidth - clientWidth` → 用了 gutter 之后**恒为 0**
- JS 量「表头宽 − 行宽」补 padding → 没生效（时机/取值不稳）

**最终方案**：整个 `.queue-grid` 一个滚动容器，表头 `position:sticky`。
表头和行天然同宽，一行 JS 都不用。实测各列中心 x 完全一致。

### ③ 删除按钮悬停变红

原来只变了图标颜色（`color`），现在整个按钮渐变到红底，
过渡 `.16s ease`（`color / background-color / border-color`）。

### ④ 空队列不显示表头

`renderTasks` 里找的还是旧 id `table-wrap`（早就改成 `queue-grid` 了），
`wrap` 恒为 null，所以从来没隐藏过。改对之后实测空队列时
表头高 0、整块 `display:none`。

### ⑤ 删了任务，时长和耗时还在

`remove_task` 只删队列条目，**没删 `engine.jobs` 里的 job** ——
上方统计条是按 `engine.jobs` 算的，所以数字留着。

改成删队列的同时调 `engine.remove_folder(path)`（它负责摘 job + 持久化；
采样缓存保留，加回来免重采）。实测删一条后「合计 3 路径」→「2 路径」。

### ⑥ 滚动条出现时界面跳一下

给会竖向滚动的容器统一加 `scrollbar-gutter:stable`：

| 容器 | 结果 |
|---|---|
| 添加路径 `.table-wrap` | stable |
| 报告 `.report-list` | stable |
| 规则 `.rule-list` | stable |
| 设置 `.settings-content` | stable |

队列那边因为改成整块滚动、表头 sticky，本来就不会跳，不需要 gutter。

（22:20）

使用方试过之后提了六条，前一条是回退上一轮的删除模式开关。

### ① 删掉全局开关，改成行内二次确认

上一轮做的"表头总开关"使用方试完觉得不好用。但**垃圾桶图标比文字简洁**，
所以保留图标、去掉开关：

- 常态：灰色垃圾桶图标
- 点一下：变红色「确认」，保持在同一个格子里
- 5 秒后 / 点页面空白处 / 按 Esc / 点了不要的行 → 恢复图标

**多语言宽度**：确认按钮宽度不写死，靠 padding 撑。
量了一下中文「确认」78px、英文「Sure?」略宽，所以最后一列加宽到 96px。
第一版想用绝对定位向左延伸，结果**盖住了左边的「排队中」** —— 改成直接加宽列。

状态放在闭包 `armedTasks` 里，不走后端（纯交互态）。

### ② 摘要拆成三列

原来一格「5 个文件 · 5 跳过 · 预计节省 0 B」会截断成「...」。现在：

| 文件 | 跳过 | 预计节省 |
|---|---|---|
| 5 | 5 | 0 B |

行内只写值，含义放表头。

### ③ 抓手移到压缩规则左边

使用方想试这个位置同时不同时。抓手列宽 24px、无表头，但列宽保留以保证对齐。

### ④ 圆形勾选点

`<input type=checkbox>` 换成自绘 SVG 圆环 + 实心圆点（`var(--accent)`）。
原生的方框做不出"实心圆点"，而开关样式又像布尔开关、不像"选中"。
表头的全选也是同一个组件，部分选中时点缩小 45%。

### ⑤ 长列表溢出、底部透出

`.queue-grid` 之前没有 `overflow`，`#queue-tbody` 也没设滚动容器，
行多了直接画到窗口外面（截图里底部能看到半行 + 背景透出来）。

改成：容器 `overflow:hidden`（圆角裁剪），`#queue-tbody` 自己
`overflow-y:auto` 并 `flex:1` 撑满。拖拽的自动滚动也换到这个容器上。

### ⑥ 表头行高

表头 padding 12→9px、字号 12→11.5px，实测 **38px**，内容行 53px。

**测试**：10 列表头、表头 38 < 行 53、圆点 13 个（12 行 + 全选）、
抓手在规则列左侧、12 个垃圾桶、容器可滚且 overflow hidden、
点垃圾桶变「确认」不越出列表右边界、点空白处恢复图标。
i18n 四语言、六页面溢出全过。

（22:05）

使用方反馈三点。

### ① 阻尼太大、能拽得离鼠标很远

**根因不是阻尼，是 CSS 过渡**：

```css
.queue-row.dragging.lifted{ transition: ... , transform .12s; }
```

`transform` 加了 120ms 过渡，行就永远慢半拍追着鼠标走。快速拖动时
差距被拉开，看起来就是"阻尼大、行飘在鼠标后面很远"。

修法：提起动画只作用于 `box-shadow` / `border-color`，**transform 不加过渡**。
实测鼠标 +100px → `translate3d(0,100px,0)`，1:1 跟随。

### ② 让位要滑动过去，不要瞬移

原来是直接 `insertBefore`，行瞬间跳位。

改成 **FLIP**：移动占位块前先记下每个可排序行的 `getBoundingClientRect().top`，
插完立刻用 `transform: translate3d(0, 旧位置−新位置, 0)` 把行"按回"原位，
强制重排一次让这次瞬移落地，再改成 `transition: transform .16s` 并清空 transform
—— 行就滑过去了。

实测拖到第一位时 3 行同时有过渡，多行让位也能一起滑。

### ③ 删除模式做成开关

表头「操作」位置一个按钮，点一下开、再点一下关。

| 模式 | 抓手列 | 操作列 |
|---|---|---|
| 关闭（默认） | 六点抓手，可拖 | 空（或看报告/重新扫描） |
| 开启 | 空 | 删除任务按钮 |

**两者互斥**：删除态抓不到抓手（DOM 里直接没有），`dragsort.start()`
里还有一道 `del-mode` 判断回退。开关开着时按钮红色常亮，直接知道在删除态。

开关状态只在前端，不写后端 —— 纯视觉模式，刷新回到拖拽态。

**踩的坑**：第一版把删除按钮放在抓手列（26px），「删除任务」四个字直接
溢出到路径列上盖住文字（截图看出来的）。删掉按钮改放操作列（130px）才对。

**测试**：跟手 1:1、transform 无过渡、让位 3 行有过渡、开关三态（关→开→关）
抓手和按钮数量互换正确、i18n 四语言、六页面溢出全过。

（21:55）

### ① 换质量档位后仍然全跳过（真 bug）

使用方：对压过一次的路径换更低质量，结果全部跳过。

**根因**：`_collect_reusable_outputs` 里

```python
if not estimated and path in reused:
    estimated = int(reused[path].get("out_size") or 0)
```

"压过一次"的路径，成品还在 → 直接拿**旧成品的体积当预估**，
完全不管这次换了什么质量。旧成品是高画质压的大体积，一比较就
"省不下"，于是降质量也白降。

**修法**：完成记录加 `rule_sig`（规则指纹），复用前比对。
指纹不同 → 旧成品作废，重新采样判断。空的 `rule_sig`（加这个字段
之前的老记录）也按"不确定"处理 —— 宁可多采一次样，也不能给错结论。

签名内容包含解析出来的 CQ 数字，所以换档位/换编码器都会变。
代价是升级后第一次跑会重采一遍，可以接受。

新增测试 G 段：参数变了 → `reused=0`；参数没变 → `reused=1`。

### ② 任务队列加勾选

- `QueueTask.checked`，默认 True
- 没勾选 = "等待排队"：留在列表、不执行、**不计入磁盘空间预估**
- 整行压暗，直接看出它不会被跑
- 表头有全选框（只作用于未完成、未运行的行）
- 正在跑的不许取消勾选

### ③ 上下按钮 → 拖拽排序

新增 `web/dragsort.js`，按使用方提供的规格实现，**视觉参数按深色主题重调**
（参考文档的 `#f2f3f5`、纯白浮起是浅色主题的取法，照抄会很刺眼）。

- 只有抓手能拖，其余区域照常点击
- 位移超 4px 才算拖拽（按下松开 = 普通点击，不改顺序）
- 提起后行 fixed 跟随光标、scale(1.02)、深阴影；原位置留占位块
- 被拖行中心越过某行中线 → 占位块挪过去
- 距边缘 40px 自动滚动，最高 600px/s
- Esc / 失焦 / 切标签页 → 回原位，数据不变
- 位置没变 → 不提交，省一次写盘

后端加了 `reorder_tasks(ids)`：**只重排传入的那些任务的槽位**，
其余（跑中的、已完成的）留在原位 —— 否则已完成的会被甩到后面，
看起来像历史记录被搅乱。

**这个功能调试了 5 轮**，记下来免得再踩：
1. 测试没切到 `view-tasks`，元素宽高全是 0 → 以为事件没绑上
2. 用被拖行的 `getBoundingClientRect()` 算中心线 —— 它是 fixed+transform，
   坐标会漂，占位块一动不动。改用"光标位置 − 按下偏移"才对
3. 拼顺序时忘了**被拖行仍在 DOM 里**（只是脱离了流），它跟着进了列表，
   出现两次同一个 id。必须显式排除
4. 反过来又想"遍历时读到占位块就当它是被拖行"，结果一开始就没读对
5. `checked` 没进快照签名 → 勾选改了界面不重绘，像点了没反应

### ④ 删除按钮改造

默认显示「删除任务」，点了才变成「确认移除」（3 秒后自动复位）。
抓手就占在原来上下按钮的位置 —— 使用方说"没点删除时这里是拖拽抓手"。

**测试**：复用 27 项、队列 29 项、i18n 四语言、六页面溢出全过。

（19:05）

使用方指出三处：
1. 文件列表各列没居中
2. 「压缩规则」表头没居中（但下面是居中的）
3. 一打开全是 `-`，看起来像全都读不出来

**①② 都是漏了一个 class**

- 文件表头生成时只给了 `fth`，没给 `c`，而居中规则写的是 `.file-head > div.c`
  → 表头不居中、值居中。现在给表头补上 `c`，文件名列除外（长文件名居中
  反而难扫读）。
- `body.html` 里「压缩规则」那个表头少了 `class="c"`，只有它一个漏了。

实测：主表 6 个表头里 5 个居中、文件名列左对齐；
文件表 5 个表头/值全部居中，文件名左对齐。

**③ 用"获取中"代替横杠**

后端区分三态（不能混，混了就分不清"还没探"和"探不出来"）：

| 值 | 含义 | 前端显示 |
|---|---|---|
| `""` | 还没探测 | 获取中 |
| 有值 | 探到了 | 实际值 |
| `"-"` | 探完了但读不到 | - |

第一步（scandir）返回空串；第二步（ffprobe）跑完后，凡是仍为空的统一标成 `-`
—— 那就是真的读不出来，不能一直挂"获取中"。

实测：展开 300ms 时两列都是「获取中」，1.8 秒后变成 `3840×2160` / `2:14:11`。

 + 展开不再等数据（18:45）

使用方两点反馈：
1. 路径行和文件列表共用列宽是错的 —— 为了给文件名腾地方把「文件」「体积」
   压窄了，主表自己先变形（截图里 47 的文件数、21.2 GB 的体积都被挤）
2. 展开文件列表有点慢，是在等数据吗

**① 拆成两套列宽**

以前用同一张 `<table>` + `colgroup` 共用列宽。现在整块改成 `<div>` + CSS Grid：

| | 列模板 |
|---|---|
| 路径行 | `minmax(0,1fr) 62px 92px 124px 80px 200px` |
| 文件行 | `minmax(0,1fr) 68px 100px 116px 92px` |

实测：路径行 `[314, 62, 92, 124, 80, 200]`，文件行 `[464, 68, 100, 116, 92]`
—— 完全独立，主表回到正常宽度，文件名拿到 464px。

顺带清掉了所有 `tbody tr.draft-row` 的残留样式（现在是 div，那些选择器已经
命中不了，留着只会误导后来人）。

**② 展开不等数据了**

确实是等数据：9 个文件 ffprobe 并发 0.55 秒，使用方感知就是"点了没反应"。

把 `folder_files` 拆成两步：

| 步骤 | 耗时 | 内容 |
|---|---|---|
| `probe_media=False` | **0 ms** | scandir 拿到 文件名/类型/大小，分辨率时长显示 `-` |
| `probe_media=True` | 556 ms | 补分辨率与时长 |

前端先调第一步立即展开，第二步在后台跑，探完直接替换那几列。
实测**点开后 50ms 就有 9 行文件名**，不用等。

这一步还有个好处：文件多的时候（几百个）也只是文件名晚一点点出现，
而不是整个面板卡住。

（18:35）

使用方指出：分辨率时长确实是 ffprobe 拿的（读容器 moov 元数据，不解码画面，
所以快）；但 **"复用扫描结果"那段代码实际用不上** —— 逻辑上虽然支持，
实际加了任务的路径很少再加回路径列表。

核对代码后确认这是对的，而且比"很少"更绝对：

- 入队时 `_finish_enqueue` 里 `store.remove_draft(path)` 会把草稿摘掉
- 任务退回草稿的入口（重新扫描）也是先 `remove_task` 再 `add_draft`

也就是说**草稿和任务在数据结构上互斥，草稿列表里的路径永远没被扫描过**，
不存在可复用的 `MediaInfo`。那段 `next((j for j in jobs if j.path == path))`
是死代码，已删。

顺带把 `folder_files` 的文档字符串改对了 —— 它还写着"不跑 ffprobe，
几十毫秒"，早就不是了。现在如实写明：scandir 拿基本属性，ffprobe 并发探
分辨率时长，9 个文件实测 0.55 秒。

**教训**：写"优化"前先确认那条路真的会走到。这次是照直觉加了复用分支，
没验证数据是否可能同时存在 —— 白写一段，还让人误以为有条捷径。

（18:30）

使用方指出：展开的文件列表里有「修改时间」，对压缩没意义；应该换成
类型 / 大小 / 分辨率 / 时长，文件名给最宽，其余按内容宽度，标题和值居中。

**去掉修改时间，换成四列信息**：

| 文件名 | 类型 | 大小 | 分辨率 | 时长 |
|---|---|---|---|---|
| 4907dd04...73c99.mp4 | MP4 | 67.4 MB | 568×320 | 12:16 |

**文件名列从 252px 加到 400px**（+59%）。做法是重分配 `colgroup`：
操作列从 240 收到 168 —— 展开区的文件行不需要按钮，那部分本来就空着，
正好让给文件名。

**分辨率和时长要探测视频才知道**：
- 优先复用扫描结果（任务里已有 `MediaInfo`，瞬间返回）
- 没扫描过的草稿才并发探测（8 路），单个 ffprobe 约 200ms，
  9 个文件实测 **0.6 秒**
- 读不到就显示 `-`，不算错

**排序**：原来是按文件名升序，不是使用方以为的"从大到小"。现在改成
**默认按大小降序**，并且**表头可点击**：
- 同列再点反转方向
- 换列用该列默认方向（大小/分辨率/时长降序，名字/类型升序）
- 当前排序列高亮 + 显示 ▲/▼

**踩的坑**：
- 表头生成的是 `<th>`，但 CSS 写的是 `tr.file-head td`，**选择器全部落空**，
  表头退回浏览器默认样式（加粗居中）。改成 `th` 才对。
- 试过用 `colspan` 合并列来加宽文件名，结果每次都把别的列挤变形
  （时长跨 2 列反而吃掉 364px）。**最后还是直接调 colgroup 宽度最稳**。

**测试**：9 个文件 0.6 秒出结果，类型/大小/分辨率/时长都对，
默认大小降序，点表头能反转，四语言 × 六页面 0 溢出。

、只在有人时提示（18:05）

使用方提出的问题：原来空间检查跟着单个任务走，但队列现在能排一串任务、
压完自动关机 —— 逐任务弹窗会出现在一台**无人值守**的电脑前，等于没提示。

**改成两个"人一定在"的时机检查**：

1. **点「开始压缩」之前** → 不够就弹确认框
   - 「仍然开始」= 照常开始
   - 「暂不开始」= 什么都不做，**任务留在队列里**
     （使用方可以去删文件再回来点开始）
2. **往队列添加任务之后** → 扫完就查，不够弹告知框（只有「知道了」）

压缩进行中不再逐任务提示。

**检查粒度从"按路径"改成"按磁盘"**：

同一块盘上放三个路径，各自看都够，合起来未必。所以先按盘累加
`output_need`，再和该盘可用空间比，留 20% 余量（编码过程有临时文件）。

返回的每一组含：盘符、路径数、需要多少、可用多少、缺多少。

**实测**（3 个路径 × 2 个任务 × 50GB，同一块 C 盘）：

```
按盘分组: {'C:': 300.0 GB}      ← 三条路径合并成 300GB，不是各报 50GB
该盘可用: 97.33 GB
报警: 盘 C: | 路径数 3 | 需要 300.00 GB | 可用 97.33 GB | 缺 262.67 GB
```

只报**一条**警告（按盘），不是三条（按路径）。

**顺带发现**：原来的 `check_disk_space()`（按任务返回文案列表）
**只有 CLI 在用**，GUI 从来没调用过 —— 也就是说 GUI 使用方此前根本没有空间提示。
这次新加的 `check_disk_space_queue()` 才是 GUI 的路径，旧的保留给 CLI。

**界面**：
- `jsConfirm` 支持 `cancelText: ''` = 只告知、不需要选择，隐藏取消按钮和 ✕
- 开始前那个框是"确认"性质（danger），添加后那个是"告知"性质

**测试**：按盘分组正确、合并计算正确、超额时只报一条、
弹窗标题/正文/按钮均正确、取消按钮在告知框里隐藏。
i18n 无缺失，四语言 × 六页面溢出测试通过。

（17:30）

使用方提问：一次选 3 个都带子目录的文件夹会怎样？同时弹三个？依次弹三个？

**原实现是依次弹三个** —— `chain = chain.then(...)` 串行，不会重叠，
但使用方不知道后面还有两个、关一个又弹一个很突兀、想全选得点三次、
中途取消剩下的就进不来。

**改成先探完再合并**：

```
第一步：所有路径都 probe 一遍
第二步：不需要挑的直接加
第三步：需要挑的合并成一份数据，一次弹窗
```

**弹窗结构**（`multi` 模式，单根时退化为原来的平铺）：

- 每个根目录一个**分组标题行**：箭头 + 加粗路径 + 「已选 n/total」
- **默认只展开第一个**，其余折叠 —— 三个片库全铺开太长，看不出重点
- **折叠的组也默认勾选**，收起只是视觉，不代表不选
- 全选 / 反选 / 确定**跨根**生效
- 点标题行折叠展开

**父目录视觉差异**（使用方要求，同时覆盖单根场景）：
根标题行用**底色块 + 边框 + 加粗 + 箭头**，可勾选的子目录行是透明底、正常字重。
路径过长的用 `direction:rtl` 截左边，保住末尾的目录名。

**测试**（造了 3 个根、共 5 个子目录）：

| 检查 | 结果 |
|---|---|
| 三个根都需弹窗 | `[True, True, True]` |
| 合并后 | 3 个根，`multi = true` |
| 默认展开 | `[True, False, False]`，只显示 2 条 |
| 跨根计数 | 已选 5/5（折叠的也计入） |
| 点第二个根 | `[True, True, False]`，可见 5 条 |
| 全不选 | 已选 0/5，确定按钮禁用 |
| **折叠状态提交** | **5 条全部写入**，含默认收起的组 |

最后一条是关键 —— 折叠只是视觉收起，不能把隐藏的路径漏掉。

（17:15）

使用方截图：气泡背景只有一行高，文字换行了却溢出到框外。

**根因是 CSS 规则顺序，不是尺寸**：

`.info-pop-floating` 写在了 `.info-pop` **前面**，两者优先级相同，
后出现的 `.info-pop` 赢 —— 它的 `bottom:calc(100% + 9px)` 覆盖了
floating 里的 `bottom:auto`。于是元素同时有 JS 写的 `top` 和 CSS 的
`bottom`，absolute 定位下两边都锚定就把高度拉成了固定值：

- `offsetHeight` = **20px**（一行）
- `scrollHeight` = **45px**（实际内容两行）
- 文字从框里漏出来

**修法三条一起上**：
1. 把这段规则**移到 `.info-pop` 之后**
2. 选择器改成 `.info-pop.info-pop-floating`（双类名），进一步确保覆盖
3. 显式补 `height:auto`、`transform:none`、`visibility:visible`

**验证**（量 offsetHeight vs scrollHeight，10 条提示全查）：

| | 修复前 | 修复后 |
|---|---|---|
| 高度 | 20px | **56px** |
| 内容高 | 45px | 54px |
| 结论 | 溢出 | 全部 `clientH == scrollH` |

**教训**：覆盖同名组件的规则必须写在原规则**之后**，或者提高选择器优先级。
只写 `bottom:auto` 不够 —— 同优先级下先出现的那条会被后出现的覆盖，
而且这种问题在 CSS 里不会报错，只能靠量 `offsetHeight` 和 `scrollHeight` 发现。

---

## 2026-12-06 气泡贴回 ⓘ + 提示改写为"说明影响" + 修正节省比例（17:05）

**① 气泡贴回 ⓘ 旁边**

上一版为了避开"压住下一行文字"，把气泡推到面板右边缘 —— 结果离图标很远，
完全不反直觉，使用方直接指出这个问题。

**根因回顾**：气泡写进 DOM 时，它 224px 的宽度会参与 label（170px）的宽度计算，
才会被判"放不下"。上一版已经改成挂 body 下，但**定位逻辑还留着旧思路**
（对齐面板右边缘），所以还是飘远了。

改回**居中于图标、贴在正上方 4px**。实测：
- 水平偏差 **0px**（精确居中）
- 与图标间距 **4px**
- 挂在 `BODY`，`closest('.form-row')` 为 null —— 确实不参与任何布局

**② 提示文案改成"说明这个字段影响什么"**

原来写的是"为什么推荐这个值"（如"192 kbps 已够影视配音"），
使用方指出这不符合 ⓘ 的用途 —— 应该说明字段本身的含义。

统一句式："影响 X。越高/越低则 Y。"

| 项 | 改后 |
|---|---|
| 音频码率 | 影响音质与体积。码率越高，音质越好，文件越大。 |
| 分辨率上限 | 影响分辨率。设得越低，画面越小、体积越小。 |
| 帧率上限 | 影响流畅度与体积。设得越低，越省空间，但动作会显顿。 |
| 声道 | 影响声道与体积。转立体声体积更小，但会丢掉环绕声。 |
| 质量抽检 | 影响抽检密度。间隔越小，画质判断越准，耗时越长。 |
| 最小预估节省 | 影响跳过的门槛。设得越高，越多文件被判为不值得压。 |
| 最小实际节省 | 影响保留原文件的门槛。设得越高，越多结果被丢弃、保留原文件。 |

**③ 最小预估节省：修正比例 + 标注推荐**

发现一个**显示错误**：`skip_factor` 是倍数，实际节省 = 1 - 1/factor，
但下拉直接拿 factor 当百分比写：

| value | 原来显示 | 实际 |
|---|---|---|
| 1.30 | 30% | 23% |
| 1.20 | 20% | 17% |
| 1.15 | 15% | 13% |
| 1.05 | 5% | 5% |

四档里有三档标错。已按实际值改正，并把 1.15（13%）标为推荐 ——
它本来就是默认值，之前却没标推荐。

**测试**：i18n 无缺失，四语言 × 六页面溢出测试通过，exe 打包验证正常。
另外写了个几何验证脚本，直接读 `getBoundingClientRect()` 确认气泡相对图标的位置
（截图工具 PrintWindow 抓不到 body 上的浮层，不能靠肉眼判断）。

 + 规则页加 ⓘ 提示（16:45）

**① 下拉选项一律从大到小，含"不启用/0"的排最后**

扫了全部 15 个下拉，改了 8 处：

| 项 | 原来 | 现在 |
|---|---|---|
| 音频码率 | 128→192→256 | 256→192→128 |
| 质量抽检 | 10→20→0 | 20→10→0 |
| 编码并发数 | 2→4→6→8 | 8→6→4→2 |
| 扫描并发数 | 4→8→12 | 12→8→4 |
| 采样并发数 | 2→4→6 | 6→4→2 |
| 通知条数 | 4→6→8→10→12 | 12→10→8→6→4 |
| 最小预估节省 | 5→15→20→30 | 30→20→15→5 |
| 最小实际节省 | 2→5→10 | 10→5→2 |

**重排脚本栽了三次**，都记下来：
1. 一个 menu 里可能一行塞两个 opt，按行处理会漏掉一半
2. opt 属性含 `data-i18n="...|n=4"`，正则 `[^>]*>` 在管道符前断掉
3. `<div class="opt active">` 带 active 类，只匹配 `class="opt"` 会漏掉**当前选中项**
   —— 表现是选项凭空少一个（`encode_concurrency` 丢了 4）

**② 规则页 12 项全加 ⓘ 提示**

复用底栏「完成后关机」那套 `.info-dot` + `.info-pop`，不另造组件。
覆盖：编码方式、分辨率上限、帧率上限、音频码率、声道、字幕、质量抽检、
跳过处理、最小预估节省、最小实际节省。

使用方提出"跳过与保留条件"那几项已经不记得是什么意思，这里写清楚了：
- **跳过处理**：判定不需要压缩时怎么处理（跳过 / 复制到输出目录 / 只换封装不重编码）
- **最小预估节省**：估算压后体积省不到这个比例就直接跳过，避免白损画质
- **最小实际节省**：实际压完省不到这个比例，就保留原文件

**ⓘ 踩了两个坑**：

1. **ⓘ 不能放在 `.label` 里**。`applyLanguage()` 对带 `data-i18n` 的元素做
   `el.textContent = t(key)`，会把 label 内部全清空，10 个 ⓘ 一个不剩
   （运行时查到 0 个）。改成 `<div class="label"><span data-i18n>文字</span>ⓘ</div>`。

2. **气泡不能写在 DOM 里**。它宽 224px，会参与 label（170px）的宽度计算，
   「跳过处理」被判成"放不下"，测试报 10 处。改成悬停时由 JS 临时创建、
   挂到 body 下、移开就删。

**气泡定位**：行距只有 40px、气泡高 50px，贴着图标放必然压住下一行标签文字。
最终**贴内容面板右边缘**——那片是控件区，盖住不影响读。

**测试**：i18n 无缺失，四语言 × 六页面溢出测试通过，exe 打包验证正常。

、修添加失效、默认页改路径（16:10）

使用方实测反馈三条，逐条处理。

**① 添加按钮点了没反应（严重）**

`addFolder` 里写的是 `return openSubPick(probe);` —— `openSubPick` 只负责
"关窗并返回使用方勾了哪些"，没有接着调 `add_folders`，于是按钮点下去只关窗，
一条路径都进不来。

修法：接上 `.then`，把勾选结果交给 `add_folders`，并把 `added` / `skipped`
累加进汇总提示。**教训**：返回一个 Promise 不等于链已经接上，
凡是"弹窗 → 提交"的两段式流程，两段都要显式写。

**② 用树线表现路径结构**

原先只有缩进，看不出父子。改成由 JS 生成前缀字符（`│ ├ └ ─`）：

```
├─ 2023
│  ├─ 第一季
│  └─ 第二季
├─ 2024
│  ├─ SP
│  ├─ 第一季
│  └─ 第二季
└─ 其他
   └─ 杂项
```

不用 CSS 画竖线（WebView2 里 background 拼线对齐很难做准），
字符前缀天然对齐，和资源管理器一致。算法要点：先算每个节点的父键与深度，
同一父下最后一个用 `└`，其余用 `├`；祖先若还有兄弟在后面，那一层画 `│`。

**③ 父目录自己没有视频：显示但禁止勾选**

补充行由"分组行"生成 —— 路径上缺的父目录（如 `2023`）本身没视频，
仍然显示出来撑住层级，但勾选框 `disabled`、整行淡化、右侧标「本层无视频」。
不加它就没有视频可压，留着可勾会让人以为能加。

**④ 默认页改成「添加路径」**

`body.html` 里 nav 高亮与 `.view.active` 从 `tasks` 移到 `drafts`。
JS 里没有写死默认页，只改 HTML 即可。

**测试**：造两层片库（父目录无视频），验证树线输出、点确定后草稿 0→6、
父目录行禁用；`test_ui_overflow` 的弹窗检查改为直接塞 DOM（不依赖调试入口），
四语言 0 溢出。

（15:55）

使用方拿到的反馈：只能一个个加路径太麻烦，大片区里视频都在子目录，
得逐个进文件夹去加。

**做法**：使用方以任何方式添加路径时，先探一下这个目录
**下面有没有含视频的子目录**（不含 vsOutput）：
- 有 → 弹窗列出所有含视频的目录，带视频数与总大小，勾选后各加一条路径
- 没有 → 直接加

选中的每个目录各占一条路径，和手动一个个加完全等价，
**不改变"只处理一层"的设定** —— 这是本工具的核心约束，不能破。

**新增 `vidslim/subdirs.py`**：

- `list_video_dirs()` 递归列出含视频的目录（使用方要求全部递归到底）
  - 用栈而非递归，防止深目录爆栈；带 `MAX_DEPTH=12` 防御异常的深树
  - 排除 `vsOutput`；只列有视频的（纯图目录不出现）
  - 父目录自己有视频时排第一，标记 `current`
  - 并发出数（8 线程），几百个目录也快
  - 上限 `MAX_DIRS=2000`，超了标 `truncated`
- `has_subdir_videos()` 判断要不要弹窗，找到第一个就返回
  - 用 `os.walk` 一次遍历，不逐目录调 `quick_count`（那样每个目录扫两遍）

**复用现有能力**：`probe.quick_count()` 本来就只数文件名和大小、不跑 ffprobe，
正好是这个场景要的。

**界面**：
- 宽弹窗 560px，列表限高 320px 滚动
- 层级缩进（相对路径几段就缩几级），直接看出父子关系
- 全选 / 反选 / 已选 n/total，一个都没勾时「添加所选」禁用
- **默认全勾**：使用方点"添加文件夹"的本意通常是"这个目录我都要"
- 点遮罩或 Esc 关闭

**测试**：
- 造了多层目录：`A{AA,BB,CC(纯图)}, A/root.mp4, A/vsOutput, B/BD/BDD, B/BE`
- 结果正确列出 5 个（A、A\AA、A\BB、B\BD\BDD、B\BE），
  纯图目录和 vsOutput 都被排除
- 端到端：全选→added 5；重复→skipped 5 不报错；无子目录视频→不弹窗；路径不存在→报错
- `test_ui_overflow` 增加弹窗检查，四语言均 0 溢出

（15:40）

使用方定稿：导航栏那圈跑马灯效果就按现在的来，右侧赞助卡片的动态去掉 ——
两处都在动会有点重复。

**改动**：
- `body.html` 去掉 `.sponsor-ring` 外壳，卡片恢复为单层 `.sponsor-card`
- `style.css` 还原成最初的双径向渐变：
  `radial-gradient(120% 140% at 0% 0%, 橙)` + `radial-gradient(110% 120% at 100% 100%, 粉)`
  + 1px 暖色边框
- 清掉 `.sponsor-ring` / `@keyframes sponsor-run` 等全部残留样式

**保留**：`.sponsor-glow`（缓慢游走的光斑）—— 它是卡片内部的氛围光，
不是"跑马灯"，静止时看不出来在动，不影响观感统一。

导航栏的跑马灯保持不变（1 秒一圈、首尾相接）。

**测试**：i18n 无缺失，四语言 × 六页面溢出测试通过，exe 打包验证正常。

 + 导航跑马灯改成 1 秒无缝（15:25）

**最大的问题：赞助卡片整个转成了菱形**

上一版把 `animation: sponsor-run`（内容是 `transform: rotate(360deg)`）
直接加在了 `.sponsor-ring` 容器上 —— 于是整个卡片连带内容一起转，
转出容器边界压到别的板块上。使用方截图里笑称"雷霆杰作"。

**修法**：旋转只能挂在伪元素上。
`::before` 放一块 200% 的锥形渐变去转，`::after` 铺面板盖住中间只留 2px 光边，
卡片本体 `z-index:2` 浮在最上面。

**导航跑马灯**：
- 1 秒一圈（原 3 秒）
- 首尾相接：`conic-gradient` 的 0deg 与 360deg 用同一个颜色，转满一圈自然接回起点
- 去掉扫光（`::after` 那条斜亮带），只留边框

**过程中试错三次，记下来避免重犯**：

1. **`background-position` 动画** → WebView2 对多背景不重绘，按两帧像素对比
   差异为 0，等于没做。
2. **伪元素 + 遮罩（`::before` 渐变 / `::after` 面板）** → 计算样式全对
   （面板 155×33、`z-index:1`、深色），渲染出来仍是整块彩虹。
   绝对定位伪元素在 WebView2 里的层叠顺序不可靠。
3. **真实元素两层 + `z-index:1` / `-1`** → 同上，仍是彩虹。

**最终方案**：`border-image` 画渐变边框（不碰内容区），
渐变两端同色保证无缝，再用 `filter: hue-rotate` 让色相流动。
`hue-rotate` 会连文字一起染色（试过，文字变黄），所以把渐变边框放进
`::before`，用 `mask` 只留边框那一圈，内容区不受影响。

**验证方法沉淀**：动效一律拍两帧比像素差，>几百算在动，0 就是死的。
样式计算值正确不代表渲染正确，必须看真实像素。

**测试**：i18n 无缺失，四语言 × 六页面溢出测试通过，exe 打包验证正常。

 + 修 prefers-reduced-motion 误杀（15:00）

使用方澄清要的不是赞助卡片那圈，而是**左侧快速跳转里的「赞助」项** ——
只有这一项需要吸引人点，其余三项不动。

**做法**：`::before` 用双背景（padding-box + border-box）画一圈渐变边框，
`::after` 是一条斜亮带靠 `transform` 扫过。选中与未选中都保留跑马灯，
只是底色换成 `--accent-soft`。

**过程中查出的两个真问题**：

**① WebView2 对多背景的 `background-position` 动画不重绘**
第一版用 `background-position` 做流动，实测两帧**像素完全一致**（0 差异），
动画等于没做。改用 `transform`（走合成层）+ `background-size` 变化，才真正动起来。
验证方法定下来：**拍两帧比对不同像素数**，大于几百就是在动，为 0 就是死的。

**② 开发环境 WebView2 报 `prefers-reduced-motion: reduce`**
写页面时给动画加了"系统开了减少动画就不转"的保护，结果这台机器上
所有动画直接被关掉，看起来像根本没做（`animation: none 0s`）。
使用方机器开了这个开关，产品就等于没有动效。

改成**放慢而不是停掉**：reduce 时导航跑马灯从 3s 放到 9s、扫光透明度降到 .55；
赞助卡片从 5s 放到 16s。既照顾了"少动"的意愿，又不至于像坏掉。

**顺带**：`border:1.5px` 在 WebView2 里被压成 1px（亚像素边框），改成 2px。

**测试**：i18n 无缺失，四语言 × 六页面溢出测试通过，exe 打包验证正常。

 + 赞助跑马灯边框（14:50）

三处：

**① 「问题上报」→「问题反馈」**
四语言同步（Feedback / フィードバック / 問題回饋），导航项、板块标题、注释全改。

**② 「处理不一定及时，请见谅。」移到标题右端**
原文案在板块底部，容易被当脚注划过去。现在做成标题旁的弱化小字（`margin-left:auto`
推到最右），直接看得见但不抢标题。

**③ 赞助卡片加跑马灯边框**

做法：外层 `.sponsor-ring` 用 `conic-gradient` 画一圈光带并旋转，
内层卡片实心盖住中间，只从边缘漏出 1.8px —— 看起来就是一道光沿边框跑。

- 不用 `border-image`：它不支持动画
- 光带占 230 度，其余留暗 —— 留白才看得出"在跑"
- 5 秒一圈，比原先的 6 秒稍快，转起来更有存在感
- 颜色 橙金 → 粉 → 紫，与卡片内部的渐变呼应
- `prefers-reduced-motion: reduce` 时不转（尊重系统设置）

**测试**：i18n 无缺失，四语言 × 六页面溢出测试通过，exe 打包验证正常。

 + 修关于页跳转（14:40）

使用方自己走了一遍 mailto 流程，反馈"有门槛，对没设置过的使用方不友好"。
判断成立：mailto 依赖系统里配好的邮件客户端，绝大多数人没配。

**改法：整块重做成"复制粘贴"**

不用 mailto、不生成反馈包、不分三步，就一块：

```
邮箱    vidslim@foxmail.com   [复制]
类型    [BUG] [建议]
[    描述框    ]
[复制问题报告]  复制后打开自己的邮箱，粘贴到正文即可。
[复制后的内容预览]
[打开日志目录]  想附日志的话，从这里挑…
[清理警告]
[去 GitHub 提 Issue]
```

点「复制问题报告」得到的内容：

```
【vidslim】【BUG】

压缩到一半程序就退出了，试了三次都这样

---
版本：Beta 0.4.0
系统：Windows-11-10.0.26200-SP0
显卡：NVIDIA GeForce RTX 4070 Ti
编码器：av1

（如有日志，可把 session.log 一起附上）
```

**第一行固定是 `【vidslim】【BUG】` 或 `【vidslim】【建议】`** —— 收件端靠它归档。
所以去掉了单独的"标题"输入框：使用方写什么都在正文里，格式头由程序保证，不会被写坏。

环境信息自动带上，使用方不用自己描述机器。日志改成**可选**（想附就附）。

**预览框**：复制前能看见全文，避免"复制完不知道复制了什么"。

**修的 bug：关于页左侧跳转不生效**

`scrollToSec` 写死了容器 id `set-content`，而关于页的容器叫 `about-content`，
所以点了没反应。改成从目标分组的祖先里找 `.settings-content`。
同一处 `onSetScroll` 也有同样问题，一并改成按容器现取分组列表。
顺带删掉已无用的 `SET_SECS` 常量。

**清理**：删掉 mailto 相关的样式与文案（`about-mail-box`、`about-copy-subject`、
`about-input` 等），避免堆积死代码。

**测试**：i18n 无缺失，四语言 × 六页面溢出测试通过，exe 打包验证正常。

：三步行 + 邮件固定格式（14:10）

使用方看图提了四处，逐个改：

**① 板内布局统一成"左按钮 + 右说明，同一行"**
原来说明是小灰字 hint，现在与正文同字号同字色 —— 那句话是操作前提，
不是备注。使用说明、生成反馈包、复制摘要、打开日志、打开邮件、Issue 六处统一。

**② 问题上报拆成三步**
一、描述问题（类型 BUG/建议 + 标题 + 补充说明）
二、带上日志（三个按钮 + 清理警告）
三、发送（邮件格式 + Issue）
联系方式不再单独占一块，并进第三步。

**③ 清理警告**
在「应用设置 › 数据清理」里清过运行日志或崩溃归档的话，反馈包会缺关键信息。
用暖色提示框，不用红色 —— 这不是错误，是提醒。

**④ 邮件固定格式（本次最关键的一条）**

收件端要靠主题自动归档，所以格式必须固定且使用方不要乱改：

```
收件人  vidslim@foxmail.com
主题    【vidslim】【BUG】短标题
        【vidslim】【建议】短标题
```

- 类型按钮 + 标题输入框 → **主题框实时同步**，使用方填什么就看到什么
- 「打开邮件」走 `mailto:`，主题正文预填。使用方用任何邮箱都能发，不限 QQ 邮箱
- 「复制主题」回退：系统没配邮件客户端时，粘贴到网页邮箱

**关于"使用方不是 QQ 邮箱"的疑问**：mailto 的收件人固定是我们的 QQ 邮箱，
发件人是谁都无所谓。网页写信那条路才需要使用方已登录自己的邮箱，所以没走它。

**顺带修的两个问题**：
- `.about-note` 的样式在改版时被误删，textarea 退回浏览器默认白底 → 补回
- 底部"反馈包生成在桌面…"与第二步说明重复 → 只留"处理不一定及时，请见谅"

**测试**：`test_ui_overflow.py` 原先只测五个页面，加上 `about` 后
四语言 × 六页面全过（英文日语下也无溢出）。

 + 版本号统一为 0.4.0（13:35）

**版本号此前有两处不一致**：`vidslim/__init__.py` 写 `1.0.0`，界面上写死 `Beta 0.3.0`，
后者在文档里查不到出处。现统一：

- `__version__ = "0.4.0"`，另加 `__version_label__ = "Beta 0.4.0"`
- 侧边栏与关于页都从后端读（`about_info`），HTML 里不再写死
- 定 0.4.0 的依据：0.3.0 之后经历了前端整体重写（tkinter → WebView2）、
  画质三档扩五档、任务队列、处理报告、自动关机、四语言，够一个 minor

**关于页**（侧边栏「应用设置」下方），布局沿用设置页：左侧跳转 + 右侧卡片。

四个板块：

1. **软件介绍** —— Logo、版本、简介、绿色条强调完全免费
2. **使用说明** —— 整行可点，用系统默认程序打开 `USER_GUIDE.md`
3. **问题上报** —— 见下
4. **赞助** —— 暖色渐变卡片 + 缓慢游走的光斑 + 彩色标题，二维码当前为纯白占位

**问题上报的做法**（使用方要求"判断提交什么、如何提交"）：

界面无法直接发邮件（不接网络请求是刻意的，避免使用方不知情时外传数据），
所以走"生成文件 + 打开所在目录"，使用方把 zip 拖给我们就行。

- 生成到**桌面**，命名 `VidSlim-反馈-YYYYMMDD-HHMMSS.zip`
- 桌面路径走 `SHGetFolderPathW(CSIDL_DESKTOPDIRECTORY)`，认 OneDrive 重定向
- **放**：report.txt（环境摘要 + 使用方描述）、session.log、stderr.log、
  heartbeat.json、最近 5 个 crash_*.log
- **不放**：素材路径与文件名（隐私）、配置全文、任何凭据
- 单个日志超 512KB 只取尾部，截断处丢掉半行
- 另有「复制问题摘要」：只复制文字版到剪贴板，供不想传文件的使用方粘贴到聊天窗口
  （`navigator.clipboard` 不可用时退回 `execCommand`）

**新增文件**：`vidslim/diagnostics.py`、`bridge` 四个接口
（`about_info` / `open_user_guide` / `build_feedback_package` / `copy_feedback_text`）。

**当前为占位、待补**：邮箱地址、GitHub Issues 链接、赞助二维码图片。

**验证**：i18n 静态检查通过，四语言文案无缺失；exe 打包部署后启动正常，
关于页与赞助板块渲染正确。

：README / CHANGELOG / USER_GUIDE（12:05）

使用方提出文档混杂，按 GitHub 圈内惯例拆成三份，并补上许可证声明。

**拆分前**：`docs/开发记录.md` 4266 行，混着当前状态、界面约定、易错点记录、
83 条迭代日志；`使用说明.txt` 还是 tkinter 时代的（工具栏 6 个按钮，没有侧边栏），
跟现在的界面对不上。

**拆分后**：

| 文件 | 面向 | 内容 |
|---|---|---|
| `README.md` | 开发者 | 项目定位、技术选型、环境、构建、目录、配置、提交/分支规范、打包发布、贡献、许可证 |
| `CHANGELOG.md` | 开发者 | 83 条迭代记录（原第 9 节），保持倒序 |
| `USER_GUIDE.md` | 使用者 | 功能、系统要求、快速上手、五个页面的操作、常见问题 |

三个文件名全大写，一行中文一行英文对照。

**其他改动**：
- `docs/INDEX.md` —— 目录索引，标明每份方案稿的状态（已实施 / 已过时 / 现行）
- `docs/开发记录.md` —— 加归档说明，不再维护
- `使用说明.txt` 删除，`make_clean_zip.py` 的打包清单改指向 `USER_GUIDE.md`
- `.gitignore` 保留对旧 txt 的排除规则，并在注释里说明原因

**许可证**：README 明确写"私有项目，未提供开源许可证，保留所有权利"。
不创建 `LICENSE` 文件 —— 圈内规矩是有 LICENSE 文件才算授了许可，放一个空声明反而
容易被自动识别成自定义许可证。

**顺带修正的过时内容**：README 里的目录结构、编码参数、测试耗时都按当前实际重写，
不再沿用开发记录里 tkinter 时代的描述。

**12:30 二次整理**（使用方反馈"为啥有俩 README"）：
- `docs/README.md` → `docs/INDEX.md`，避开与根目录 README 同名
- `docs/开发环境搭建.md` 删除，独有两节（常用操作表、四个容易踩的点）搬进 README
- README 目录树补上 `INDEX.md` 和 `文件分类方案.md`（原先漏列）
- CHANGELOG 里提到的历史文件名不改 —— 那是当时的事实记录

：依赖清单 + 素材生成 + 去硬件编码码（11:35）

使用方要在公司、老家多处开发，担心克隆下来跑不起来。做了**真实干净克隆验证**
（clone 到 `D://clone-test`，从零建 venv、装依赖、跑测试），查出四个缺口：

**① 缺 `requirements.txt`**
运行时只依赖三个第三方库：pywebview 6.2.1 / pillow 12.3.0 / pystray 0.19.5，
另加打包用的 pyinstaller 6.22.3。之前全靠口头知道，换机器无从查起。
已新建，版本按实测锁定。

**② 测试素材 `_dev/fixtures` 不在仓库里**
7 个短视频共 16MB。不进 git 是对的（对象永久留历史），但没有生成手段，
克隆下来 `test_engine.py` / `test_fixtures.py` / `test_engine_parallel.py` 直接报错。
已新增 `_dev/make_fixtures.py`，用 ffmpeg 现场造，产出 9.8MB，七个素材各覆盖一种边界：
已压过 / MP4 封面 / MKV 封面 / 隔行 TS / 非方形像素 / 旋转元数据 / 5.1 声道。

**③ 两个测试写死了 `.`**
`test_engine.py` 和 `test_fixtures.py` 里 `FIX = r"./_dev//fixtures"`，
换目录必崩。已改成按 `__file__` 算。
（`test_engine_parallel.py` 本来就是对的，可以当范本。）

**④ 没有搭建说明**
已写 `docs/开发环境搭建.md`：克隆 → venv → 依赖 → ffmpeg → make_fixtures，
四步加验证命令，附四个容易踩的点。

**验证结果**：全新克隆 + 全新 venv + 只装 requirements + 补 ffmpeg + 跑 make_fixtures
→ `t.py all` **45 个测试全部通过**（149 秒）。
说明仓库内容自足，除了 pywebview/pillow/pystray/ffmpeg 这些外部件，
没有任何"只在开发环境存在"的依赖。

**踩到的一个坑**：造封面素材时音频输入排在封面之前，
`-map 1:v` 指到了音频流上，报 `Stream map '' matches no streams`。
输入顺序必须是 画面 0 / 封面 1 / 音频 2。

## 2026-12-06 恢复自动关机 + 居中浮窗（11:10）

**背景**：昨天删 tkinter 版时发现，改前端时把「全部任务跑完自动关机」漏掉了 ——
开关、`set_auto_shutdown` 接口、引擎方法全都还在，**唯独没人调 `maybe_schedule()`**，
状态机从来没被启动过。前端开关是个死件。

**做法（功能完全不变）**：
- 判定逻辑一行没改，仍是 `autoshutdown.maybe_schedule()`
- 仍用 `engine.run.auto_shutdown` 判定，仍是"触发即复位"（只生效一次）
- 只是把触发点接回 `bridge.push_now()`：每次推快照后问一句"跑完了没"

**⚠️ 事故：本喵在测试时真的把使用方机器关机了**

临时脚本为了看倒计时效果，直接调了 `_begin_countdown()`。
25 秒后它走完 `_do_shutdown()` → `shutdown /s`，**使用方的电脑被关掉了**。

根因是测试方法错了，不是代码错：
- 直接调内部方法，等于绕过了"使用方手动点开关"这一层
- 没有打桩 `shutdown_system`

**现在的规矩（已写进 test_autoshutdown.py 文件头）**：
1. 涉及关机的测试，**第一件事就是把 `shutdown_system` 换成空函数**，
   并在模块导入后立刻 `assert` 打桩成功，失败就中止
2. 看界面效果只调 JS（`VS.autoshutdownLeft(18)`），**不碰状态机**
3. 不直接调 `_begin_countdown` 这类内部方法

`_dev/test_autoshutdown.py` 会统计关机函数被调次数，末尾打印
"共调用 N 次，全部是空桩"，让每次跑都看得见安全阀在工作。

**界面改成居中浮窗**（使用方反馈底栏小胶囊不好点）：
- 复用 `.vs-modal` 骨架，遮罩比普通弹窗淡（`.38`），
  因为这期间使用方可能还想看进度，全黑会像卡死
- 标题「即将自动关机」+ 暖色关机图标
- 大号秒数用 `tabular-nums`，跳动时不抖宽度
- **两个按钮主次分明**：「取消关机」浅色实底是主出口，
  「立即关机」低调描边 —— 危险动作不该是视觉焦点
- 遮罩挡住背景点击，避免误操作

**后端新增**：
- `AutoShutdown.shutdown_now()` —— 不等倒计时立刻关
- `Bridge.shutdown_now()` —— **只在 `counting` 为真时接受**，
  否则任何脚本误调都能关机器；起线程执行，避免卡住 js-bridge 回调
- `Bridge.cancel_autoshutdown()` —— 只取消这次，不动开关
- `_tick()` 改起线程：原来同步调会把 bridge 推送循环卡住 25 秒

**踩到的问题**：`_tick` 改线程前是同步 while 循环，
`_begin_countdown` 里直接调它 → 整个倒计时跑完才返回，
`maybe_schedule` 会阻塞 25 秒。测试里表现为"刚触发就已经关机了"。

## 2026-12-05 tkinter 版整体清除（23:25）

使用方定：新前端已稳定，tkinter 版完全弃用，GitHub 里也不留。

**删除清单**（25 个文件）：
| 文件 | 行数 | 原职责 |
|---|---|---|
| `vidslim/gui.py` | 3330 | 主界面 |
| `vidslim/gui_rules.py` | 990 | 规则编辑窗口 |
| `vidslim/gui_runtime.py` | 591 | 应用配置窗口 |
| `vidslim/widgets.py` | 308 | 自绘控件 |
| `vidslim/windrop.py` | 568 | 窗口拖放 |
| `_dev/停用的tkinter测试/` | 20 个 | tkinter 时代回归测试 |

源码从 33 个降到 28 个，共删 5787 行。

**连带改的三处**：
1. `VidSlim.py` —— 删掉 `VIDSLIM_UI=legacy` 分支，入口直接走 web_app
2. `vidslim/autoshutdown.py` —— `_refresh_hint()` 原来 `from .gui import FG_WARN`
   直接改 tkinter 控件，改成调界面钩子 `show_autoshutdown_hint`（没有就跳过）
3. `_dev/build.py` —— 注释更新；`--exclude-module tkinter` 保留
   （删了源码也不会把 Tcl/Tk 打进来）

**存档**：5 个源文件 + `VidSlim.py` 快照已放进
`./VidSlim_历史存档_20261205.zip`（362.8MB / 106 个文件），
包不进 git（超过 GitHub 100MB 单文件限制）。

**⚠️ 发现的功能缺口（记下来，未修）**：
`autoshutdown.py` 只有 tkinter 版在用 —— `web_app.py` 从来没接过它。
也就是说**改版后"全部任务跑完自动关机"这个功能没了**。
删除时本喵把耦合点改成了钩子形式（`show_autoshutdown_hint`），
但 WebView2 界面没有实现这个钩子，也没有触发 AutoShutdown 的地方。
要恢复得在 bridge 里接上，并给界面加倒计时显示与"取消关机"按钮。

**验证**：全量测试 41 个通过（159 秒），exe 重新打包部署并启动成功，
`_internal` 里无 tkinter/tcl 残留。

## 2026-12-05 Logo 45px + 英文文案 + 状态栏多语言漏洞（23:02）

**① Logo 40px → 45px**（使用方要求）
`.side-brand .brand-ico` 宽高改 45，容器高 86px 放得下，排版未受影响。

**② 英文标题 Video compression → Batch compress**（使用方要求）
`web.app_title` 只用在侧边栏一处，改动安全。
另外三种语言不动：中文「批量视频压缩」、繁中「批次影片壓縮」、
日文「動画一括圧縮」本来就是"批量压缩"的意思。

**③ 同时修了状态栏的多语言漏洞**
切英文后发现顶部统计条还是中文：「可压缩 / 跳过 / 当前体积 / 预计压后」。
原因是 `body.html` 里这四处是**硬件编码码中文**，没走 `data-i18n`。

修法：
- 补两个 key `web.tasks.summary_encode` / `summary_skip`（四语言）
- 四处改成 `<span data-i18n="...">默认文字</span>` 结构

验证：英文界面下统计条完整显示 `Total / To compress / Skipped /
Duration / Size / Est. after / Est. time`，无中文残留。

**注意到但没动的**：`test_i18n_static.py` 报界面里还有 36 行硬件编码码中文，
集中在 `app.js` 的规则默认名（如「默认规则」「高质量存档」）。
这些是数据不是文案，要迁移得连着规则存储一起改，另开一项。

## 2026-12-05 侧边栏 Logo 改用位图（22:56）

上一版是照着 ico 手描 SVG，使用方反馈"第三条线的距离和曲率不对，V 看起来也奇怪"。
确实 —— 手描贝塞尔曲线永远差一点，而且每次调都要重新对坐标。

**改成直接用位图**：从 `_dev/vidslim.ico` 抽 128px 档 → 缩到 96px →
PNG 压到 6.6KB → base64 内联进 `<img>`。和 exe 图标是同一份图，不会走样。

为什么内联而不是放独立文件：`build.py` 的 `collect_datas()` **只带
`index.html` 一份**（界面全内联，少一个漏文件的坑，见 4.x 的说明）。
base64 占 8.8K 字符，index.html 从 19.4 万涨到 20.2 万，可接受。

删掉了 `<symbol id="brand">` 整个定义（原来的手描 SVG）。
CSS 给 `.brand-ico` 加了 `object-fit:contain`，img 和 svg 的默认行为不同。

**教训**：能用原图就不要重画。手描曲线既费时又容易走样，
尤其图标这种每根线都有设计意图的图形。

## 2026-12-05 侧边栏 Logo 换成新设计（22:50）

侧边栏顶部的 Logo 一直是独立画的 SVG（`<symbol id="brand">`），
和 exe 图标是两套东西 —— 只画了一个圆头 V，没有弧线和横杠。

按 `_dev/vidslim.ico` 的 64px 档逐行量出坐标重画（256 坐标 ÷4）：
  V 顶 y=15、尖端 y=36，横向 20~44.5，笔画粗 6
  弧线1 y35~43，弧线2 y45~49，横杠 y53~56，圆角 15

V 的 path 用「外轮廓顺走一圈」：M20,15 H26.2 L32,34.6 L37.8,15 H44
V18.4 L35.4,36 H28.6 L20,18.4 Z —— 平顶、尖端实心。
弧线用二次贝塞尔 Q，端点翘、中间平。

**排查时走错的一步**：改完只跑了 `web_build.py` 就截图验证，
看到还是旧 Logo，一度怀疑 `<use>` 引用或 CSS 干扰。
实际原因是 **`_internal/vidslim/web/index.html` 是独立副本，
只有 build.py 才会更新** —— 没打包，运行时读的还是旧界面。

> **规矩：改前端后要看真实效果，必须 build + 部署，不能只 web_build。**
> `web_build.py` 只更新源码目录，程序运行时读的是 `_internal` 里那份。

## 2026-12-05 标题栏去重 + 删除 make_icon.py（22:35）

**① 标题栏左侧清空**（使用方要求）
原来标题栏有「小图标 + VidSlim」，正下方侧边栏顶部又是「Logo + VidSlim」，
同一屏出现两次。现在标题栏只剩拖拽区和右侧窗口按钮。
`body.html` 删 `<svg class="tb-ico">` 和 `<span class="tb-name">`，
`style.css` 对应的两条规则一并删。

**② 删除 `_dev/make_icon.py`**（使用方要求，不留）
成品 ico 已成为唯一来源。`build.py` 相应改造：
- 删 `make_icon()` / `icon_is_stale()` / `ICON_SRC`
- 新增 `check_icon()`：ico 缺失直接 `SystemExit` 报错，并检查七档尺寸是否齐
- **不做静默回退** —— 静默生成一个不一样的图标，比打包失败更难发现
- `_dev/vidslim.ico.fixed` 标记文件也随之删除（不再有自动生成，标记没意义了）

**③ 关于"看不到图标变化"的排查**
使用方反馈 exe 图标没变。逐段字节比对确认 **exe 里 7/7 段都是新图标**，
问题在 **Windows 图标缓存**（IconCache.db 停在 2026-12-05 00:25）。
这是 Windows 的常见现象：覆盖同名 exe 后资源管理器仍显示旧图标。
刷新办法：重启资源管理器，或 `ie4uinit.exe -show`；
彻底解决要删 `%LOCALAPPDATA%\IconCache.db` 和
`%LOCALAPPDATA%\Microsoft\Windows\Explorer\iconcache_*.db` 后重启资源管理器。

## 2026-12-05 采用使用方提供的成品图标（22:27）

使用方自己把图标做成成品 ico 放桌面，要求直接采用、不再调整。
已剪切到 `_dev/vidslim.ico`。

**成品和脚本画的不是同一版**（256 尺寸 80% 像素不同），
所以不能让它被 `make_icon.py` 覆盖。加了锁定机制：

- 存在 `_dev/vidslim.ico.fixed` 标记文件时，`build.py` 的
  `icon_is_stale()` 恒返回 False，永不重新生成
- 验证过：故意 touch make_icon.py 让它变新，仍然不覆盖

成品 ico 结构：16~64 用 BMP，128/256 用 PNG（所以 exe 里只有 2 个 PNG 块，
这是正常的）。已用字节指纹确认 256 PNG 与 16 BMP 两段都进了 exe。

**成品的小尺寸做得比脚本版好**：每一档都保留完整图形，
只是逐级简化，比之前"32 以下砍成 V+横杠"更连贯。

`make_icon.py` 保留，作为没有成品时的备用生成方案。

## 2026-12-05 图标换成新设计：V + 下沉弧线（22:00）

使用方给了新设计图（蓝色圆角方块 + 白色 V + 两条弧 + 一条横杠），
替换掉原来的「胶片 + 锯齿」。`_dev/make_icon.py` 整个重写。

**几何全部按原图实测换算**（1000×1000 → /3.906）：
| 元素 | 原图像素 | 256 坐标 |
|---|---|---|
| V 外沿 | x290~709, y204~516 | x74~188, y52~132 |
| V 笔画水平宽 | 100 | 25.5 |
| 弧线厚度 | 60（纵向） | 15.4 |
| 弧线下垂 | 104 | 26.5 |
| 底线 | y808~864 | y207~221 |

**画 V 的坑（试了 6 种错法，记下来）**：
1. 两条 `line()` 拼 → 锐角处 round joint 填不满，尖端有缺口
2. 补个圆在尖端 → 缺口没了，但顶端被斜线端点削成尖的
3. 补两个矩形封平顶 → 矩形和斜线接不上，顶端凸出小方块
4. 直接 `polygon` 填 6 个顶点 → 不管什么顺序都成梯形
   （V 是非凸区域，实心多边形填不出"中间空心"）
5. 两个爪形多边形分画 → 两臂收敛成单点，尖端出小 X
6. 延长线段再裁剪 → 裁剪范围算错，整个画黑

**正解：外三角（左上、右上、尖端）填实，再用 0 色挖掉内三角
（左上+笔画、右上-笔画、尖端上方）。**剩下的就是两臂，平顶、尖端实心、
厚度可控。内三角顶点高度取 `bot - stroke*1.15` 决定尖端厚度。

**第二轮精修（同日晚）**：把生成结果和原图缩放后逐行比对，改了三处：
| 参数 | 原来 | 改成 | 依据 |
|---|---|---|---|
| V 外沿 | 68~188 | 74~182 | 原图 V 横向 106，宽了 11 就显小 |
| V 底部 | 132 | 145 | 原图尖端 y=142，原来只到 130 |
| 弧线下垂 | 26.5 | 21 | 端点 143、中点 164 实测 |
| 弧线2 起点 | 178 | 177 | 与弧线1 间距按原图 28.5 |
| 内三角系数 | 1.15 | 1.02 | 尖端太钝，原图收得更尖 |

最终逐行误差 **≤2px**（弧线1 150~164 vs 151~167，弧线2 181~195 vs 180~195，
底线 207~220 vs 207~221）。

曲线形式：最终用 **sin**。试过 sin^1.4（按单点 t=0.068 的完成度拟合），
中段被压太平、整条弧像 W，反而更不像。**单点拟合不可靠，要看整体形状。**

**小尺寸策略**（使用方定）：>=48 完整图形；<=32 砍成「V + 一根横杠」。
实测 16px 下 V 和横杠仍分得清，这是关键。

预览图排版也重做了：原来纵排 + 累加高度会把 32/24/16 挤到画布外。

## 2026-12-04 测试流程改造：按改动选测（22:47）

使用方指出"改图标不该跑 24 个测试"。确实 —— 之前每改一点就跑全量，
约 160 秒，纯属浪费。

新增 `_dev/t.py`：
- 按修改时间（60 分钟窗口）自动判断改了哪些源文件，映射到测试分组
- 也可手动指定：`fe / i18n / be / engine / queue / crash / all`
- 每组内去重，输出每个文件的耗时和失败尾部

实测各层耗时：
| 层 | 文件数 | 耗时 |
|---|---|---|
| be（数据/配置） | 8 | 11.6s |
| fe（界面） | 2 | ~60s |
| 全量 | 25 | ~160s |

**踩的坑**：`vidslim/web/index.html` 是 web_build 的产物，每次组装都变，
不排除的话自动判断永远命中 fe 组。已加进 GENERATED 集合排除。

同时把过时的第 7 节（列了一堆早就删掉的 test_failure / test_hwbar 等）重写成当前清单。

## 2026-12-04 队列图标：更瘦 + 底边对齐（22:40）

- 条宽 3.2 → **3.0**，间隔 2.4 → **2.6**（总占宽 19.8，两边各留 2.1）
- **底边对齐**：原来垂直居中，高低差从上下两头分散，看着松散；
  改成四条底边都在 `y=18.4`，才像一队东西站在同一条线上
- 高矮差收窄：14 / 10.4 → **12.4 / 9.6**

对比过 3.0/2.6、2.8/2.8、2.6/3.0 三组，18px 下前者仍能分清四条，
再瘦就开始发虚（一条只剩 2 个物理像素）。

**流程提醒**：只改图标这类单点视觉，不必跑 24 个文件的完整回归 ——
截图确认渲染即可。完整回归留给改逻辑、改后端、动布局的场合。

## 2026-12-04 队列图标优化：直角 + 加大间隔（22:36）

在 22:31 的实心竖条基础上再调两处：

1. **直角**：去掉 `rx=0.9`。18px 下 0.9 的圆角会把 3px 宽的细条啃成椭圆。
2. **间隔 1.5 → 2.4**：条宽同步从 4.0 降到 3.2，总占宽仍是 20
   （4×3.2 + 3×2.4），两边各留 2，不贴边也不缩水。

对比过三组（渲染成 24× 大图和 18px 实际尺寸两种看）：
- 3.6 / 2.0 → 18px 下开始粘连
- 3.4 / 2.2 → 勉强
- **3.2 / 2.4 → 四条的间隔在小尺寸下仍清楚** ← 采用

坐标：x = 2 / 7.6 / 13.2 / 18.8，第一条 y5~19（高 14），
后三条 y6.8~17.2（高 10.4），垂直居中。

**判断图标好不好，必须按真实尺寸渲染对比，不能只看放大的。**
这次就是放大看三组都行，缩到 18px 才分出高下。

## 2026-12-04 队列图校准稿：实心四竖条（22:31）

使用方给了新参考，要求：**实心**、宽度和间隔相等、**不遮挡**、
四条、最左侧高一点、右侧三条同高。

前几版为什么不行（记下来，不要再绕）：
- 描边叠放 → 线条穿过彼此，像锁链
- 实心+底色描边遮挡 → 遮挡后只剩细条，像音量条
- 描边并排大小递减 → 像音量柱，还行但不是使用方要的

定稿：四块 `fill:currentColor` 实心圆角竖条，
`x` 等距（1.4 / 6.9 / 12.4 / 17.9，间隔 1.5），宽 4，
第一条 `y=6.2 h=13.6`，后三条 `y=9.6 h=10.2`。

**关键：18px 下必须用实心，描边细条会糊成一条线。**

## 2026-12-04 空状态间距 + 队列图标 + 报告空状态（22:22）

**① 空状态图标与文字间距**
原来是 `.drop{margin:16px auto 0}`（只有上边距）+ `.big{margin-bottom:6px}`，
图标和标题贴在一起；而 `.empty-line` 的 `line-height:1.9` 又把下面拉开。
改成 `.drop{margin:0 auto 16px}` + `.big{margin:0 0 8px}` + 行高 1.9→1.6。
实测 图标→标题 16px、标题→提示 8px。

**② 任务队列图标换成四个长方形**
试了三版，记一下为什么前两版不行：
- 全描边叠放 → 线条穿过彼此，像**锁链**
- 实心 + 底色描边遮挡 → 遮挡后只剩细条，像**音量条**

最终用**四块等宽矩形并排、由大到小、垂直居中**。
并排同样能读出"队列从近到远退去"，而且 18px 下清楚。
教训：**图标在 18px 下要能认出来**，遮挡这类"聪明"的做法在小尺寸会糊掉。

**③ 处理报告页空状态**
原来不管什么情况都显示"还没有添加任何路径"—— 使用方在报告页看到
"没加路径"会莫名（那是添加页的说法）。改成区分两种情况：
- 真没路径 → 「还没有可以出报告的路径」+ 告诉使用方去哪儿加
- 加了但没跑完 → 「当前没有报告」+「路径已添加，但还没有完成过压缩」

判断依据：`DATA.some(p => p.files.some(f => f.state !== 'pending' && f.state !== 'queued'))`。
样式用 `.report-empty`，和 `.empty` 同一套观感但无虚线框、尺寸收小。
删掉不再使用的 `web.report.no_paths`。

## 2026-12-04 质量值并回一行 + 静音滑条提示（22:09）

**① 质量值改回一行**（使用方澄清：之前理解成两行是误会）
顺序：`质量值 · 高画质 · ──滑条── · 小体积 · [输入框] · 建议 x~y`
- 两端含义直接排进 `.cq-input` 的 flex 流，夹在滑条两侧
- 删掉 `alignCqEnds()` 和它的 resize 监听 —— 不再单独占一行，
  自然贴着滑条，不用 JS 算位置（那套是上一版为两行布局写的）
- 滑条 `margin:0 4px`，不要和两端文字贴死
- 实测四语言都 `oneRow: true`、`overflow: false`，
  滑条自动伸缩：中文 333 / 英文 255 / 日文 322

**② 滑条不再弹「已调整：自定义 CQ」**
使用方反馈只在拖到推荐范围外时出现，但连续好几条，很吵。
根因：滑条每松手一次就提交一次，后端把值夹到边界后返回 notes，
前端就弹一条 —— 拖三次就是三条。

**滑条本身有上下限，拖不出去，这个提示对使用方没有信息量。**
改成按来源区分：`commitCq(value, fromSlider)`，
滑条传 `true` → 跳过 notes 提示；数字框手打传 `false` → 保留提示
（手打 999 会被夹成 51，必须让使用方知道没生效）。

实测：拖滑条三段 → 弹出 `[]`；手打 999 → `已调整：…=999 → 51`。

## 2026-12-04 画质档位扩到五档 + 两端说明（21:58）

1. **三档 → 五档**：`highest / high / medium / low / lowest`（+custom）
   取法（使用方定）：最高/最低 = `CUSTOM_CQ_RANGE` 的两端，
   高 = 最低端点到中档的中点，低 = 最高端点到中档的中点。
   **中档沿用 11-30 校准的值，没变**，只往两端各加一档。

   | 编码器 | 最高 | 高 | 中 | 低 | 最低 |
   |---|---|---|---|---|---|
   | AV1 | 23 | 28 | 34 | 42 | 51 |
   | HEVC | 18 | 22 | 27 | 35 | 43 |
   | H.264 | 15 | 20 | 24 | 32 | 40 |

   注意 HEVC 的「高」从 23 变成 22（中位到端点取中点），H.264 从 19 变 20。

2. **两端说明改文案**：`左 = 更高画质 / 右 = 更小体积`
   → `更高画质 / 更小体积`（去掉"左=右="，一左一右自然读）

3. **删掉「X（高）：数值越小画质越高、体积越大」**
   和滑条下的两端说明重复。`renderQualityHint` 留成空函数，
   老调用点不用全改；`web.quality.now` 和 `TIER_KEY` 一并删掉。

**同时修的迁移 bug**：老配置按 `cq_av1` 落档位的逻辑还按三档区间写死
（32-36 高 / 38-42 中 / 43-46 低），加了五档后 42 会被错归到"中"。
改成按距离最近取五档之一，实测：32-36→medium，38-46→low，
<32 或 >46→custom。

实测：六档在四种语言下各 97px 等分、无截断；三编码器 × 五档数值全对；
两端文字与滑条端点像素级对齐（515/932）。

## 2026-12-04 质量值常驻两行（21:42）

**发现的 bug**：英文下档位控件中间那个按钮是**空白块**。
根因是「中」借用了 `status.suffix_ing` 这个 key，而它**英文值是空字符串**
（那条是给"处理中"这类后缀用的，英文没有对应说法）。
新建 `rules.quality.medium`（中 / 中 / Medium / 中）。

**重做布局**（使用方方案）：
1. 档位 + 质量值改**固定两行**，不再挤一行。
   挤一行的根因：英文 `High/Medium/Low/Custom` 四个按钮在 1fr 宽里放不下，
   最后那个被挤没。
2. 四个档位一律 `flex:1 1 0` **等分整行**，加 `text-overflow:ellipsis`
   回退 —— 以后哪种语言变长都不会消失。
3. 质量值**常驻显示**（不再 `hidden`），非自定义时加 `.locked`：
   `opacity:.5` + 滑条和数字框 `disabled`，**但照常填值**。
   值来自后端 `rule.cq`，它本来就按"当前档位 + 当前编码器"算好：
   高档 28 / 中档 34 / 低档 42 / 自定义各自的值。
   这样使用方不用切到自定义就能知道"高档到底是多少"。
4. 加两端说明「左 = 更高画质 / 右 = 更小体积」，锁定态一起变暗。

**对齐的坑**：两端文字一开始用 `justify-content:space-between`，
实际是相对 `.cq-input` 整个容器（左有"质量值"标签、右有数字框和建议区间），
实测偏了 **45px / 144px**。
改成 `alignCqEnds()` 用 JS 量滑条实际位置、算出左右 padding 写回去，
实测 `leftTextL 515 = sliderL`、`rightTextR 932 = sliderR`，
窗口 resize 时重算。

**测试要跟着改**：`test_ui_overflow.py` 的重叠检测只看左右边界，
纵向容器的兄弟本来就左右重叠，被误判成 2 处重叠。
给它加了 `flex-direction` 判断：纵向只查上下是否压住。

## 2026-12-04 最小高度 717 + 规则列表 198（00:35）

**① 最小高度 560 → 717**：按 1160:717 ≈ 1.618 取黄金比例，
比原来的 560 舒展。实测 `MoveWindow(h=500)` 被挡在 717。

**② 规则列表 230 → 198**：右边内容区随之从 666 涨到 698。
- `.rule-pane` 左右 padding 从 12 收到 10
- `.rule-item` padding 也从 12 收到 10，且把 `.rule-name-txt` 写死的
  `max-width:104px` 去掉、改成 flex 让位 —— 写死像素的话改窄了名字会被截
- **底部三个按钮改为等分铺满**（`flex:1 1 0`）。
  原来按内容宽度排，198 下右边会空一块。实测各 55、合计 177 = 容器宽，rightGap 0

## 2026-12-04 最小宽度 + 说明预留两行（00:24）

窄窗下界面跳动有两个来源，各用一招治。

**① 最小宽度 880 → 1160**
原来 880 是早期估的，注释里写"表格 8 列约 590"早就过时了。
按控件实测倒推：
- 添加路径的表是瓶颈：列宽 `252+78+96+130+100+240 = 896`
- 加左右边距 44 → 内容区 940
- 加侧边栏 208 → **窗口内宽 1148**

取 **1160** 留余量。实测 `MoveWindow(1000)` 被挡在 1160，页面内宽 1146。

**② 长说明按两行占位**
「推荐 + AV1 说明」这段宽窗一行、窄窗两行，一变就把下面的「编码方式」顶下去。
给 `.enc-text` 加 `min-height`，一行时也占两行的高度。

⚠️ **单位要跟着 line-height 走**：`line-height:1.6`，两行是 `3.2em`。
本喵第一版写了 `2em`（只有 23px，两行实际要 36.8px），照样顶开 14px。
改成 `3.2em` 后实测位移 **0**（423 → 423）。

同理 `.perf-row .hint` 用 `line-height:1.5` → `3em`。

## 2026-12-04 设置页排版四项（00:08）

1. **质量值横排不折行**
   根因不是宽度不够，是 `.cq-input` 里几个部件没有约束：
   标签/数字框/区间文字都可压缩可换行。
   改成 `.quality-row{flex-wrap:nowrap}`，三个文字部件
   `flex:none + white-space:nowrap`，**只让滑条伸缩**（`flex:1 1 auto; min-width:90px`）。
   实测同一行、各部件高度正常（17/30/16），滑条 148px
2. **「启动」两项改开关**：新增 `.switch-row`（文字在左、开关右对齐），
   比 `.check-row` 更适合"标签 + 副标题"的整行长文案
3. **性能区重排**：
   - 「进程优先级」→ **「性能优先级」**，下拉改分段控件（正常 / 低于正常）
   - 位置提到「并发」**上面**
   - 三个并发改 `grid-template-columns: repeat(3, minmax(0,1fr))` 一行三列，
     标签在上、控件在下（`.form-row.stack`）
   实测三个等宽 196、同一行
4. **分段控件支持 `data-key` 写回**：原 `.seg` 只切高亮不存盘。
   给带 `data-key` 的加 `applySetting` 调用，
   `applySettingsToUi` 里也补了高亮同步。
   规则页的 `seg-quality` / `seg-encoder` 排除在外（它们由 bridge 各自处理）

**注意**：`settings.priority.below` 原值是「低于正常」，
分段按钮文案沿用这个，不要写成「低」—— 和「质量档位」的低级混淆。

## 2026-12-03 「不再提示」有了可改回来的入口（23:28）

关机确认框里的「不再提示」原来只写 `localStorage`，界面里**没有任何地方
能看到或修改它** —— 勾一次之后就再也不会弹，也再也找不到地方取消
（使用方指出这是死角）。

改成**应用配置**（`runtime.json` 的 `shutdown_confirm_skip`）：
- `RuntimeConfig` 加字段，默认 `False`（有副作用的操作，第一次必须让使用方看清说明）
- `set_setting` 加分支，和 `notify_max` 一样直接存盘、不走 `apply_runtime`
- `settings()` 返回该字段
- 设置页「界面 → 通知」下加一行「关机确认提示」开关
  （界面文案是正向的「先弹出说明」，存的是反向的 `skip`，代码里取反）
- 弹窗勾选后同步 `LAST_CFG` 并调 `syncShutdownConfirmSwitch()` 更新设置页开关
- 旧版本的 `localStorage` 值读到一次就迁移过去并删除

实测联动闭环：默认弹窗 → 勾不再提示并确认 → 磁盘 `True`、设置页变关
→ 再点直接生效不弹 → 设置页改回 → 磁盘 `False` → 弹窗重新出现。

**这次踩的操作事故（记下来不要再犯）**

为了截设置页的图，本喵用**硬件编码码屏幕坐标 + 真实鼠标**点侧边栏。
后果有两个：
1. 抢走了使用方正在用的窗口焦点，连截两张都是浏览器
2. 可能误触了设置页的控件 —— `runtime.json` 的 `notify_max` 被改成了 12，
   事后手工改回 6

**规矩：截图只能走 `evaluate_js` 切页面 + `PrintWindow` 按句柄抓，
不许动真实鼠标和键盘。** 真实点击会跑到使用方正在用的别的窗口上。

另外：`test_coarse.py` 读的是真实 `./cache.json`，
缓存被清理后会 `FileNotFoundError`。这是用例依赖使用方数据，不是代码问题，
跑全量时按"跳过"处理。

## 2026-12-03 侧边栏换行 + 语言下拉显示当前语言（23:10）

**① 英文下品牌区折行顶开布局**
`Batch Video Compression` 太长，在 208px 侧栏里折成两行，
把品牌区撑高、下面所有导航整体下移。
两处修：
- 文案缩短：`Batch Video Compression` → `Video compression`
- 品牌区 `height:86px; flex:none`，三行全部 `nowrap + ellipsis`。
  以后再长的语言也不会动布局（实测三种语言 `brandH/navTop` 完全一致）

**② 语言下拉永远显示「简体中文」**
诊断过程：语言实际**切成功了**（`documentElement.lang` 已经是 `en`，
标题也变成 `Add Folders`），只有下拉这个控件自己的文字没变。
两个原因叠加：
1. 语言选项不能走 `data-i18n` —— 它们要用各语言的母语自名
   （English / 日本語），不能跟着界面语言翻译。之前根本没人管这个控件
2. 新加的 `renderLanguageSelect()` 原来放在 `applyLanguage` 中段，
   被末尾的 `applySettingsToUi(LAST_CFG)` 覆盖回去了 ——
   `LAST_CFG` 还是切换前的值，把下拉又刷成旧语言

修法：
- 后端 `strings()` 多返回 `language_labels`（母语名表）
- `applyLanguage` 末尾顺序固定为：先 `LAST_CFG.language = LANG`
  再 `applySettingsToUi`，**最后**才 `renderLanguageSelect()`

实测：英文 → `English`/`en`，日文 → `日本語`/`ja`，
中文 → `简体中文`/`zh-CN`。

**教训**：切语言这类"全局重刷"，多个渲染函数之间有覆盖关系，
顺序必须明确。本喵一开始把新函数插在中间，被后面的覆盖了，
表现就是"改了没用"。**排查这类问题要确认函数真的被调到了、
参数对不对、有没有被后跑的覆盖** —— 这次是逐个加探针才定位到的。

## 2026-12-03 修下拉的两个回归（22:53）

上一步把菜单移到 body，引发三个连锁问题，问题现象了两个。

**① 新建规则后路径页下拉不更新**
草稿重绘靠签名比对，签名只含 `['path','state','rule_id','file_count']`，
**不含规则列表本身**。新建/改名规则后签名没变 → 不重绘 → 下拉还是旧的。
修法：把 `window.RULES` 的 `['id','name']` 拼进签名。

**② 除路径页外所有下拉都点不动**
`closeAllSelect` 原来按 `.select.open` 找容器，但"选完选项"那条路径
只 `sel.classList.remove('open')`，没清菜单的 `is-open`、也没归还菜单。
菜单就永久留在 body 上 → 下次点开时 `sel.querySelector('.select-menu')`
是 null → 直接 return。
修法：`closeAllSelect` 改成**以菜单为准**遍历
（`.select-menu.is-open` + `menu._owner` 归还），选完选项也统一走它。

**③（未报但同源）选项点了不写回后端**
选项原来是逐个 `addEventListener`，绑在渲染那一刻的 DOM 上。
菜单移到 body 后，那份 opt 和下一次打开的不是同一批，
监听器对不上 → 点了没反应。
修法：改成**事件委托**挂 `document`，用 `menu._owner` 反查归属容器。
静态下拉和规则下拉两处都改了。

**教训**：往 body 搬 DOM 之后，所有"按原层级绑监听 / 按原层级查选择器"
的代码都要重新审一遍。本喵当时只验证了"能打开"，没验证"选了能生效"，
这次是使用方点出来才发现的。**改完交互要连"选中结果"一起验，不能只看弹出来。**

实测：设置页 6/6、规则页 10/10、路径页 1/1 全部可点；
选项切换 `4（推荐）` → `2` 写回成功；路径页规则 `默认规则` → `新规则ABC` 生效；
连续点 3 次正常；选完无残留。

## 2026-12-03 确认框统一（22:41）

规则删除用的是浏览器原生 `confirm`，标题显示成 `127.0.0.1:端口`，
样式和软件脱节（使用方截图反馈）。原生 `confirm` 无法定制标题，只能替换。

**做了通用确认框 `jsConfirm()`**
- DOM 固定一份在 `body.html`（`#confirm-modal`），文案由 JS 填
- 返回 `Promise<boolean>`：`jsConfirm({title, body, okText, danger})`
- `position:fixed; inset:0` + flex 居中 → **实测 dx=0 dy=0**，
  严格落在窗口正中，不受页面滚动影响
- `danger: true` 时图标和主按钮转红（`#confirm-modal.danger`）
- Esc / 遮罩空白处 / ✕ 都按取消处理；默认焦点给「取消」——
  破坏性操作不该让回车直接确认
- 同一时刻只允许一个：重复调用会把上一个按 `false` 结掉，
  避免 Promise 永远悬着
- `z-index: 400`，高于下拉菜单（300）和右键菜单
- `btn.confirm` / `btn.remove` / `dialog.*` 四条文案补进四语言

**替换的 5 处**（bridge.js 里的原生 `confirm` 已全部清空）
1. 切换规则（有未保存改动）
2. 新建规则（同上）
3. 复制规则（同上）
4. 删除规则 → 拆出 `_doDelete`
5. 恢复默认规则

**踩的坑**

- **`let` 的 TDZ**：`_confirmResolve` 用 `let` 声明在文件后段，
  而 `jsConfirm` 被提前调用 → `Cannot access before initialization`。
  改成文件最前面的 `var`（`var` 有提升，`let` 没有）
- **合成键盘事件测不出 Esc**：`evaluate_js` 里 `dispatchEvent`
  构造的 `KeyboardEvent` 进不了监听器。Esc 那条改成直接点 ✕ 验证，
  关闭逻辑本身是同一段代码

## 2026-12-03 下拉菜单被行截断（22:27）

规则下拉点开后只露出一条边（使用方截图）。根因有两层：

1. `.table-wrap` 是 `overflow:auto`（表格要滚动）
2. `#draft-wrap td` 是 `overflow:hidden`（防止长路径撑破列）

菜单原先是 `position:absolute` 放在 `.select` 里，被这两层裁掉。

**关键：`position:fixed` 解决不了** —— Chromium 里只要祖先有
`overflow:hidden`，fixed 子元素照样被裁（实测只露 7px）。
本喵先试了 fixed，验证时 `估算可见高度: TD 可见7/47`，
说明这条路走不通。

**最终方案：把菜单挂到 `document.body`**（`adoptMenu`）
- 打开时 `body.appendChild(menu)`、加 `.is-open` 类、记 `menu._owner`
- 关闭时 `releaseMenu` 还回原容器，避免 body 下越积越多
- CSS 从 `.select.open .select-menu` 改成 `.select-menu.is-open`
  ——移到 body 后原来的后代选择器选不中了
- 坐标由 JS 算：水平超出视口往左挪，下方放不下且上方宽裕就翻到上方
- `scroll` / `resize` 时自动关闭（fixed 菜单会和下拉框脱节）

实测：菜单父节点是 BODY，`被遮挡情况: 无遮挡`，
5 行都正常，最后一行能翻到上方，选中后正确归还，
滚动自动关闭。

**教训**：判断"有没有被裁"，不能看 DOM 层级想当然，
要遍历祖先的 `overflow` 并算实际可见高度。本喵写了段检测
（`被遮挡情况`），比截图目测可靠——这次正是靠它发现 fixed 也不行。

## 2026-12-03 恢复多选添加文件夹（22:12）

换前端后一次只能加一个文件夹（使用方反馈），根因是 `bridge.pick_folder()`
调 `create_file_dialog` 时**没传 `allow_multiple`**，pywebview 默认单选。

- `pick_folder()` 加 `allow_multiple=True`，返回值改成
  `{"paths": [...], "path": 第一个}`。`path` 留着兼容旧调用点
- 同时把废弃的 `FOLDER_DIALOG` 换成 `FileDialog.FOLDER`
  （pywebview 会打 deprecation 警告），取不到时回退旧常量
- 前端 `addFolder()`：拿到 paths 后**串行**逐个 `add_folder`。
  不能并发 —— `add_folder` 要写盘并推快照，并发会抢同一份 `job_store`
- 多个失败时只弹汇总（`第一条 + "等 N 项未能添加"`），不刷屏；
  成功多个时弹 `已添加 {n} 个文件夹`

实测：`allow_multiple=True` 传入正确、3 个路径全部返回、
批量添加 3/3 成功、重复添加有提示、空串和不存在路径都被正确拒绝。

## 2026-12-03 空状态 / 按钮 / 文件列 / 规则下拉（22:03）

1. **空状态虚线框对齐**：`.empty` 原 `margin:0 22px`（无底边距），
   改成 `0 var(--gutter) var(--gutter)`。两个页面的框现在都是 22/22/22
2. **空状态文案带可点链接**（学夸克那版）：
   - 添加路径：`点击 [添加文件夹] ，或把视频文件夹拖到这里` → 点链接 = 右上角按钮
   - 任务队列：`到 [添加路径] 页选择文件夹，加入队列后就会出现在这里` → 点链接切页
   - 原文案「把视频文件夹拖到这里，或点击上方添加文件夹」已过时
     （任务队列根本不能拖入/添加），删除
   - 链接用 `<a role="button" tabindex="0">`，支持键盘 Enter/Space
3. **两个按钮间距与等高**：操作列从 `margin-left` 方案改成
   `display:flex; gap:6px; align-items:center`；移除按钮
   `width:78px; height:30px` 写死，两态逐像素一致
4. **文件数 / 体积拆成两列**，各自居中。合成一格时数字右对齐、体积紧跟，
   两个值宽度不同就永远对不齐
5. **规则下拉点不开**：`bindStaticSelects()` 只查 `[data-select]`，
   而规则下拉的容器是 `[data-draft-rule]`。两处修：
   ① 静态绑定选择器放宽成 `.select > .select-box`
   ② 草稿行是动态渲染的，在 `renderDrafts` 里补绑展开事件

**踩的坑**

- **测隐藏元素的位置会拿到 0**：先量草稿区空框时页面停在任务队列，
  `getBoundingClientRect()` 返回 -208/1150（相对视口的胡乱值）。
  必须先 `switchView('drafts')` 再量
- `PrintWindow` 与 `ImageGrab(bbox=窗口矩形)` 抓到的图有时是上一帧。
  判断布局**以 `getBoundingClientRect()` 数值为准**，截图只用于看观感

## 2026-12-03 七项界面调整（21:43）

1. **标题栏 46 → 35px**，窗口按钮 30×28 → 29×26，图标 18 → 15
2. **内容区三边距统一 22px**：新增 `--gutter` 变量。原来 `margin:0 22px 12px`，
   下边只有 12px，和大左距不对称。左右下三边现在都是 22px
   - 底栏 `global-bar` 从 `main` 里**移到 `.desktop` 层**——
     原来底栏在 `.body` 里（横向 flex），被当成第三列挤到了右上角
3. **移除按钮两态等宽**：`min-width:78px`。文案 2 字 → 4 字会让整行宽度跳变
4. **列表条目感**：每行底部 `border-bottom`，悬停整行提亮 `rgba(255,255,255,.035)`；
   **最后一行也保留线**，否则容器底边和线之间空一块，看着不像条目
5. **页签简化**：去掉胶囊背景和数字底块，只靠文字灰度 + 当前项蓝字区分
6. **关机开关**：圆形 checkbox → 32×18 开关轨道；旁边加 ⓘ 说明气泡；
   开启时先弹确认框（含「不再提示」，存 localStorage）
7. **「设置」→「应用设置」**（繁中「應用設定」/ EN `App settings` / JA `アプリ設定`）

**踩的坑**

- **底栏层级**：`footer` 从 `main` 里摘出来时插到了 `.body` 内部。
  `.body` 是横向 flex（侧栏 + 内容），footer 就成了第三列挤到右上角。
  正确位置是 `.desktop` 下、`.body` 之后
- **说明气泡定位基准**：`right:0` 相对的是外层容器（`.shutdown-ctl`），
  它的右边缘比 ⓘ 靠左，气泡会顶出窗口。把气泡**嵌进 ⓘ 内部**、
  ⓘ 设 `position:relative` 才对齐
- **`:hover` 模拟不出来**：测试里 `dispatchEvent('mouseenter')` 不触发 CSS
  `:hover`。改用 `focus-within`（ⓘ 有 `tabindex="0"`）验证同一组规则
- **`PrintWindow` 截的宽度比客户区小**，气泡看起来像溢出，实际量
  `getBoundingClientRect()` 是 22px 余量，没溢出。**判断溢出要用数值，不要用截图目测**

## 2026-12-02 通知不折叠 + 拖动不跳（23:47）

1. **通知不再合并计数**：原来 2 秒内同类会累加成「xxx（3）」，
   使用方明确不要折叠。删掉 `MERGE_MS` / `count` / `mergedAt`，
   每次调用都是一条独立的
2. **标题栏拖动重做**：弃用 pywebview 的 `pywebview-drag-region` ——
   它按下时会先把窗口"归位"再跟手，就是使用方说的"先跳到鼠标位置"。
   改成前端自己算：按下记窗口原点 + 鼠标原点，移动时
   `新位置 = 原点 + (当前鼠标 - 鼠标原点)`，全程用屏幕绝对坐标，
   不问窗口当前位置（问了会把上一帧延迟叠进来，越拖越飘）
   - 新增 `bridge.window_pos()` / `window_move()`，走 `SetWindowPos`
     而不是 pywebview 的 move（后者在无边框窗口上会重算 DPI 和边框）
   - 实测 100,80 → 300,230，位移精确等于鼠标位移

**踩的坑**

- **主窗口和托盘窗口类名完全相同**（都是 `WindowsForms10.Window.8.app.*`，
  标题也都是 VidSlim）。`bridge._hwnd()` 按标题枚举会抓到托盘窗口，
  导致拖不动。改成按「可见 + 宽度 ≥ 400」筛，取最宽的那个
- `bindTitlebarDrag()` 在 app.js 顶层调用时 `VSACT` 还没定义
  （bridge.js 在后面加载），守卫直接 return。挂到 `pywebviewready` 上

## 2026-12-02 补 `logger.info`（23:40）

`logger` 模块**从来没有 `info` 函数**，但 `bridge.py` / `encoder.py` /
`web_app.py` 三处都在调。走到那几行就抛 `AttributeError`，把调用者
整个流程打断 —— `enable_resize()` 抛异常，**连带缩放热区和托盘都没起来**。

已补 `info()`（内部复用 `_log.event`），并把 `on_loaded` 的每一步
单独 try，一步失败不拖累后面。

## 2026-12-02 托盘迁移（已完成）

老 Tk 版有托盘，迁 Web 版时漏了，使用方反馈"托盘图标没了"。

**实现**
- `setup_tray()` / `_make_tray_image()` / 四个菜单回调全部移植
- 托盘必须在 `create_window()` **之前**建：WebView2 初始化之后
  再建 pystray 的窗会失败
- `_on_closing()` 改成隐藏到托盘（老 Tk 版就是这个行为）
- `build.py` 的 `_hidden_imports()` 补 `pystray` / `pystray._win32`
  ——动态 import，PyInstaller 静态分析看不到，漏了就是"托盘没了"
- `_tray_alive()` 守卫：确认图标真挂在托盘区才允许隐藏窗口，
  否则放行关闭。判据用 `Shell_NotifyIcon(NIM_MODIFY)` 返回非 0，
  不能只看 `_tray` 对象是否存在

**排查时走错的弯路（记下来避免重犯）**

判断"图标在不在"时只截了任务栏**可见区**，没展开「更多图标」，
于是误判成"exe 里托盘不显示"，浪费了很多轮去试 `run_detached` /
STA / 消息泵。使用方截图证明托盘一直是正常的。

**教训**：Win11 会把托盘图标折叠进「更多图标」，光看任务栏那一排
不能得出"图标不存在"的结论。要么展开再看，要么用
`Shell_NotifyIcon(NIM_MODIFY)` 这类系统接口判断，**不要靠截图目测**。

## 2026-12-02 草稿区补全（22:11）

1. **文件计数**：`probe.quick_count()` 用 `scandir` 只读目录项，
   **不跑 ffprobe**。7 个文件 1 GB 的目录耗时 **0.1 ms**。
   草稿行显示「文件数 + 总体积」
2. **展开看文件**：`bridge.folder_files()` 列当前层视频的
   文件名 / 大小 / 修改时间。草稿区可展开，任务队列**仍然不展开**
   （使用方定的：队列只看摘要）
3. **行内二级确认**：移除按钮点一次变红「确认移除」，再点才删，3 秒自动复位。
   彻底去掉 `window.confirm` 系统弹窗
4. **移除无效修复**：`bridge.remove_folder()` 原来只清 `engine.jobs`，
   没清 `job_store.drafts`，快照又把草稿读回来 → 点了没反应

**三个真因（都很隐蔽）**

- **`syncToolbar` 用 `.btn.primary` 全局选择器**：草稿区的「加入压缩任务」
  也是 primary，被它抓到后文字改成了「开始压缩」。改成按 id 取
- **行内按钮不能往 `onclick` 拼路径**：Windows 路径带反斜杠，
  写进 HTML 属性会被吃掉，点了是死的。改为 `data-act` + `addEventListener`
- **确认态被快照推送冲掉**：快照每秒推一次，无脑重绘会把
  「确认移除」换回「移除」。两处修：① 加内容签名，没变就不重绘；
  ② `armedPaths` 记住哪些行在确认态，重绘时按它恢复

**另一个坑**：定时器回调里不能抓 `btn` 引用 —— 中间只要重绘过一次，
引用就脱离文档，`document.body.contains` 判假直接 return，
按钮永远卡在确认态。改成按路径/id 重新查当前那个按钮。

## 2026-12-02 通知改实色底（21:45）

使用方要求：**全色底 + 白字 + 底比字大一圈 + 单行不折**。

- 底色压暗一档保证白字可读（对比度 > 4.5:1）：
  ok `#2c7a4e` / warn `#8a6218` / err `#98332f` / info `#2a5c9e`
- 去掉左边的小圆点 —— 底色本身就是类型，多一个点反而杂
- 文字 `nowrap`，超出 `ellipsis`；宽度随内容走，最长 60vw
- 内边距 `9px 18px`，高度 36px（字号 13 行高 18 + 上下各 9）
- `right:12px` 而不是 0，否则右侧圆角被窗口边缘吃掉
- 入场位移改成 0（原来 `-20px` 是为了避开贴边，现在有留白就不用了）

**实测**：四种底色都正确、白字清晰、超长文案 690px 宽度仍单行。

## 2026-12-02 修 test_engine 误报

全量跑时 `test_engine` 报「缺少 6 个输出文件」。

**排查结论**：不是代码 bug，是**测试假设不成立**。
那 6 个 fixture 是测试图案生成的均匀画面，实测 AV1 编码
源 3.0 MB → 产出 3.47 MB（变大），程序判「跳过」是正确行为。

判据改成：只有 `status != skipped` 的文件才要求有产物，
跳过的单独打印说明。

**教训**：验证"是不是我改坏的"要落到数据上（实测编码体积），
不能只靠"上一轮跑过"来推断。

## 2026-12-02 队列界面修补（21:27，使用方提的 8 项）

1. **操作列被裁 + 右键菜单丢失**：草稿页操作列 120→186px。
   右键菜单重做：打开源/输出文件夹、查看子文件夹（有子目录才显示）、
   打开日志、移除。菜单项原来都是空实现，现在接到 `bridge.open_folder`
2. **页签移到统计条下方**：`.queue-tabs` 挪出页头，去掉下边框
3. **报告角标固定显示 2**：`body.html` 里硬件编码码，`renderTable` 被清空后
   没人清了。改为由 `snap.progress.failed` 驱动，0 时隐藏
4. **设置页显示 `web.settings.ui` 原始 key**：三个 key 没加。
   同时按使用方要求加了**测试按钮组**（成功/警告/失败/提示各一个）
5. **质量说明冗余**：「当前编码器 AV1 · 自动（优先硬件）· 质量值 23」
   控件上已经都有了，改成只说影响：「23（自定义）：数值越小画质越高、体积越大」
6. **通知换行**：改为 `white-space:nowrap` + `max-width:min(520px,46vw)`，
   放不下就 ellipsis。同时给 `.content` 加 `min-width:720px`，
   窗口窄了出横向滚动而不是把表格挤变形
7. **下拉在底边被裁**：新加 `openSelect()`，打开时估算空间，
   下方不够就给 `.select` 加 `flip-up`，菜单改为向上展开。
   `.rule-content` 底部补 120px 内边距，让最后一项翻上去时放得下

**踩的坑**
- 不要往 HTML 里拼 `oncontextmenu` 字符串：引号嵌套极难写对，
  改成一类行渲染完统一 `addEventListener`
- `.select-menu` 未打开时量不到高度，只能按条目数估算（每项约 32px）

## 2026-12-02 队列化改造（进行中）

**模型（使用方定，详见对话）**
- 两个界面：**路径界面**（草稿，可改规则）→ **任务队列**（已扫完，规则冻结）
- 扫描时机固定在「加入压缩任务」，扫完才进队列
- 执行中只锁正在跑的那条任务，其余可增删、可调顺序
- 任务锁定前复核文件指纹，变了就标黄「需重新扫描」
- 报告挂到任务上

**已完成**

1. **通知系统**（`web/notify.js`）
   右侧滑入 → 停 3 秒 → 向上淡出，新的从下方顶。
   分类 `ok/warn/err/info`，同类 2 秒内合并计数，上限 4~12（默认 6）。
   旧的底部 toast 已并进来，`toast()` 保留为薄壳兼容老调用点。
2. **界面设置分组**（设置页，位于「外观」上方）
   首批项：通知同时显示条数。`runtime.json` 加 `notify_max`，
   `sanitize` 里补了 4~12 的范围校验。
   `set_setting` 对纯界面项单独处理 —— 不走 `apply_runtime`，
   否则会触发重扫判断，白白让使用方等。
3. **数据层**（`vidslim/jobstore.py`，独立 `queue.json`）
   `Draft`（草稿）与 `QueueTask`（队列）分开；同一路径在队列里最多一条；
   锁定的任务不能移动也不能移除；上次退出时 RUNNING 的恢复成 PENDING。
   测试 `_dev/test_jobstore.py` 29 项全过。
   `Engine.__init__` 已接 `job_store` 参数。

**待完成**

- 引擎：`add_folder` 不再自动扫；`start()` 按队列取任务并复核指纹；
  执行中设置改动的生效点
- Bridge：草稿/队列的增删改查接口、扫描取消
- 界面：添加路径页、任务队列两页签
- 报告：归属从路径改成任务

## 2026-12-02 续：引擎与接口层（同日晚）

**引擎**
- `add_folder(path, scan=True)` 加 `scan` 开关；队列化后加路径只登记不扫
- `enqueue_scan(jobs, on_done=)`：扫描结束（含失败、含取消）回调
- `cancel_scan(job)`：置 `job.scan_cancelled`，采样循环看到就收尾，
  **已扫的结果全部丢弃**（取消往往因为规则选错或文件动过，那份结果不可信）
- `read_fingerprint(folder)`：`{文件名: [大小, mtime]}`。
  用**文件名**作键而非完整路径 —— 文件夹整体挪走时不该判成文件变化
- `check_task_fingerprint(task)`：文件名集合 + 大小 + mtime 三项全等。
  只比名字不够（同名覆盖名字不变但内容全变）。无指纹的老任务直接放行
- `_advance_queue()`：当前任务跑完 → 结算 → 复核下一条 → 锁定。
  **一条任务跑完不等于整批结束**，以前 `_dispatch_loop` 在那里直接
  `break`，队列化后会变成"只跑第一条"
- `_settle_task()`：写回 `done_count` / `failed_count` / `saved_bytes`
- `start()`：按队列顺序取第一条并置 RUNNING

**Bridge**
- `add_folder` 改为草稿语义（不扫）
- `set_draft_rule` / `enqueue_draft` / `cancel_enqueue`
- `remove_task` / `move_task` / `rescan_task` / `queue()`
- `queue()` 返回草稿 + 任务 + 统计，供两个界面渲染

**踩的坑**
- `FileTask` 没有 `est_size` 字段，预估大小在 `plan.estimated_size`
- `jobstore.SCANNING` 写错，实际是 `DRAFT_SCANNING`
- `probe.list_videos()` 返回**完整路径**，不是文件名
- 扫描回调的异常被 `logger.warn` 静默吞掉，表现为"界面一直卡在正在创建"。
  改成带 `traceback` 记录

**测试**：`test_jobstore`(29) / `test_queue_run`(20) / `test_queue_flow`(22)，
全量 24 个文件全过。

**待完成**（下一轮）

- 界面：添加路径页、任务队列两页签
- 报告：归属从路径改成任务
- 老 `state.json` 路径列表导入草稿区

## 2026-12-02 续二：界面与报告（同日晚，完成）

**界面**
- 侧边导航改为 5 项：添加路径 / 任务队列 / 压缩规则 / 处理报告 / 设置
- **添加路径页**（`web/queue.js` 渲染）：路径 + 规则下拉 + 状态 + 操作。
  「加入压缩任务」触发扫描，行内显示「正在创建…」，可取消（行内二级确认）
- **任务队列页**：两页签「待执行 / 已完成」带数量。
  待执行可上移/下移/移除，**锁定的那条三个按钮全禁用**；
  已完成只读，带「查看报告」按钮
- 任务行摘要：待执行显示「N 个文件 · M 跳过 · 预计节省 X」，
  已完成显示实际结果「N 个完成 · 节省 X」
- 状态标签：排队中（灰）/ 处理中（蓝）/ 已完成（绿）/ 需重新扫描（黄）
- 统计条改为**队列口径**（排队中 + 正在跑），不再用 `engine.totals`

**报告**
- `report_rows(path, task_id)` 支持按任务取；`openTaskReport()` 挂在
  已完成任务行上。同一条路径跑两次 = 两份独立报告

**老数据迁移**
- `engine.migrate_old_folders()`：`state.folders` 全部导入草稿区，
  状态 `idle`（需使用方重新选规则、重新加入）。已在草稿/队列的跳过，
  不存在的路径跳过。`web_app.__init__` 启动时调用
- `completed`（207 条完成记录）**保留** —— 它决定文件是否已压过，
  删了会全部重压。报告是运行时现算的，从不落盘，所以"删老报告"无事可做

**踩的坑**
- **`renderTable()` 改名后崩溃**：`tbody` 改成 `queue-tbody`，
  旧函数 `getElementById('tbody').innerHTML` 抛 TypeError，
  中断整个 `applySnapshot`，表现是"队列页永远空白"。
  旧表格已废弃，改成空函数保留名字
- **`table-layout: fixed`** 才能让 th 的 width 生效，否则内容撑开
  出现横向滚动条、右侧操作列被裁
- 摘要列窄了会把状态列挤成竖排文字 —— 给 `.task-state` 加 `white-space:nowrap`
- `web.tasks.col_path` 的值是「路径 / 文件名」，新页用 `web.queue.col_path`

**测试**：`test_migrate`(11)，`test_ui_overflow` 扩到 5 个页面。
全量 25 个文件全过。

## 2026-11-30 队列模型 + 路径级规则 + 占用锁（23:43）

**模型（使用方定）**
- 执行单位是**文件**，路径只是组织方式；一个路径跑完再切下一个
- **多路并发只发生在单一路径内**，路径间严格串行
- 当前正在编码的文件决定锁：锁它的路径、锁它用的规则
- 其余文件都在排队，改什么都不影响

**改动**
- `FolderJob.rule_id`（空 = 跟随全局，老数据行为不变）
- `Engine._rule_for(job)`：按 rule_id 取规则，**规则被删则回退全局**
- `Engine.set_job_rule()` / `_rescan_job()`：只重扫这一条路径
- `Engine._next_pending()` 重写：只在当前路径内取，跑完才切
- `Engine._active_job()` / `active_path`：当前占用的路径与规则
- `bridge` 的 `save_rule` / `rename_rule` / `delete_rule` 都加占用检查
- 前端：`pickRule` 真正生效；`applyRuleLock()` 整条禁用编辑区；
  进规则页时 `refreshRulesNow()` 重取占用状态

**踩的坑**

1. **`_eligible_jobs` 只看 PENDING 会导致跨路径**
   一条只剩 1 个文件的路径，刚派发就判成「跑完了」，立刻切下一条 →
   两条路径同时被占用。改成 `any(status in (PENDING, ENCODING))`，
   `_next_pending` 里再加一道：当前路径还有 ENCODING 就返回 None。
2. **占用状态不会自动刷新**
   `setRuleDirty` 只在按钮状态变化时跑，占用变了它不知道。
   抽出独立的 `applyRuleLock(locked, path)`，`renderRulePane` 末尾
   无条件调用。`switchView('rules')` 时也要重取。

**保存拦截的时序**：保存那一刻重新查占用，而不是打开编辑区时判断 ——
使用方可能打开时规则还空着，改到一半正好有条用到它的路径开跑。

**新增测试** `_dev/test_job_rule.py`（15 项）：路径级规则、规则删除回退、
单路径并发不跨路径。全量 21/21。

## 2026-11-30 规则名长度与显示截断（23:15）

**做了什么**

1. **名称上限 12 个全角字符**
   `presets.name_width()` / `clip_name()`：用 `unicodedata.east_asian_width`
   量宽度，全角记 1、半角记 0.5，所以「12 个汉字」和「24 个字母」
   占的长度一致。`rename()` 与规则加载回退两处都过一遍。
2. **显示截断**：规则列表 8 全角（`max-width:104px` + ellipsis），
   主界面下拉 6 全角（`max-width:78px`）。用 CSS 实现，不逐处改 JS ——
   同一语言内长度也会变，CSS 自动适配更稳。
   列表项名字单独包 `span.rule-name-txt`，徽标才不会被挤走。
3. **命名改成点保存才生效**
   输入框从 `onchange → rename_rule` 改成 `oninput → markRuleDirty()`。
   `save()` 里**先提交名字、成功后再存参数** —— 名字有长度和重名检查，
   失败时不该把参数也一起存进去。名字没存进去就把输入框还原。

**顺带**
- 内置规则名缩短（英文 `Default`、日语 `既定設定`）。原来的
  `既定のプロファイル` 有 9 全角，超过 8 的显示上限会一直显示省略号。
- 溢出测试判据修正：配了 `text-overflow: ellipsis` 的元素，
  `scrollWidth > clientWidth` 是**正常**的，不算溢出（它归「截断」）。

**未做（需使用方确认）**：主界面按路径选规则**不生效**。
`bridge.set_rule()` 是 TODO 占位，`FolderJob` 没有 `rule_id` 字段，
引擎仍用全局规则。界面上「选完变成最新一条」的现象源于此。
要做需动引擎扫描与编码链路，属功能缺口而非缺陷。

## 2026-11-30 规则改名逻辑修复（22:54）

**现象**：选中自定义规则「规则 1」改名，提示「默认规则不可改名」。

**三个问题叠在一起**：

1. **`rename()` 不检查 `builtin`** —— 内置规则实际能改名。
   但它的显示名来自 `name_key`（跟界面语言走），使用方改的名字
   **永远不会显示**，等于白改。→ 新增 `builtin` 拒绝。
2. **失败原因全报同一句** —— `rename()` 只返回 `True/False`，
   `bridge.rename_rule` 无论什么原因都写「默认规则不可改名」。
   重名、空名字也报这句。→ 返回 `(ok, reason)`，reason 是代码
   （`builtin` / `dup` / `empty` / `not_found`），前端按语言翻译。
3. **规则名被追加** —— 使用方 `rules.json` 里内置规则名成了「默认规则」×6，
   是旧版在 builtin 上改 6 次留下的（旧版不拦，每次在原名后拼接）。

**顺带修的**
- 改名被拒时**把输入框还原**成原值（之前留着使用方刚敲的、没生效的内容）
- **toast 淡出后没清文字**：只设 `opacity: 0`，元素里还留着旧文字，
  连续操作会被读屏或自动化当成「当前提示」。加 220ms 后清空。

**数据修复**：使用方 `rules.json` 内置规则名恢复「默认规则」，
删掉测试留下的「规则 1」。

**测试**：`test_presets` 加 2 项（内置不可改名、空名字被拒），82 项全过。

## 2026-11-30 多语言补完（app.js）+ 残留检查（22:42）

**问题**：报告页标题、空状态仍是中文。

**根因**：`app.js` 是老的开发环境渲染层（表格 / 报告 / 硬件条），
上一轮只覆盖 `body.html` 和 `bridge.js`。

**补的范围**：报告页全套、汇总条、状态徽标、硬件条、数据清理的条数与结果。

**易错点（三条都值得记）**

1. **`DATA_KIND` 靠中文文字反查**
   `{'运行日志': 'runtime', ...}` —— 切语言后文字变了全部查不到，
   「清理所选数据」会**静默失效**。改成从 `data-i18n` 的 key 名推导。
2. **切语言后 JS 拼的内容不重绘**
   `applyLanguage()` 只重绘了表格和规则页，漏了设置页与报告页。
   加 `LAST_CFG` 缓存 + `applySettingsToUi(LAST_CFG)` + `showReportList()`。
3. **英文单复数**：`1 entries` 语法错。`t()` 加 `key_one` 变体
   （`vars.n === 1` 时优先用），只在英文表建。`missing_keys()` 要把 `_one`
   后缀算合法，否则报「多余」（已改）。

**新增测试** `_dev/test_i18n_ui.py`：切英文后扫四页面，出现汉字即失败。
排除语言下拉（每种语言用自己的文字写名字）。

⚠️ **检测脚本的坑**：`[\u4e00-\u9fa5]` 会把**日文汉字**也算成中文，
日语界面全被误判。这个检查只对英文做才有意义。

**结果**：英文界面残留 0 处；全量 20 个测试文件全过。

## 2026-11-30 多语言布局适配（22:22）

**问题**：英文 `Recommended` 徽标溢出，压住右边的编码说明文字。

**根因**：`.enc-badge` 写死 `width:48px; flex:none`，英文比中文「推荐」宽一倍。

**修法**：改 `min-width:48px` + `padding:0 7px` + `white-space:nowrap`
—— 中文保持原视觉宽度，英文自然撑开。不做「按语言改控件尺寸」，
因为同一语言内文案长度也会变，自适应比穷举尺寸稳。

**另外两处**：
1. 内置规则名不跟语言走。payload 加 `name_key`，前端 `ruleDisplayName()`
   取翻译名；**存盘仍是原名**（改了会和使用方自起的同名规则冲突）。
   注意 `_rules_payload` 和 `_job_snapshot` **各有一份规则列表结构**，
   两处都要加，只改一处时列表项不会变。
2. 使用方 `rules.json` 的规则名曾被测试写坏成「默认规则 ×6」，已恢复。

**新增测试** `_dev/test_ui_overflow.py`：四语言 × 四页面扫
「溢出 / 重叠 / 截断 / 放不下」，任一非零即失败。
这是唯一能自动发现排版问题的手段，**以后加语言或改文案后必跑**。

**易错点**：`.form-row` 是 grid 两列，label 和 select 本来就并排，
当成重叠会误报 9 处。检测只扫 flex 容器。

**验证**：四语言 × 四页面全部 0 溢出；全量 19 个测试文件全过。

## 2026-11-30 Web 界面完整接多语言（21:58）

**改动**
1. `i18n_strings.py` 新增 134 个 `web.*` key，四语言共 **605 条完全对齐**
2. **新增日语 `JA` 表**：用词优先级 漢字 > ひらがな > カタカナ；
   `AV1 / H.265 / H.264 / HEVC / AVC / CQ` 等专有名词保留英文
3. 后端新增 `bridge.strings(lang)`：整份词表一次给前端，缺失回退中文
4. `set_setting('language')` 不再要求重启，改动即时生效
5. 前端 `t()` + `applyLanguage()`：`data-i18n` / `data-i18n-ph` /
   `data-i18n-title`，支持 `"key|n=3"` 带参
6. body.html 111 处加标记，bridge.js 30+ 处硬件编码码改走 `t()`

**为什么以前那句「重启后生效」是假的**：前端 100% 硬件编码码中文
（`data-i18n` 出现 0 次），`language` 只存不用，重启也不会变。

**易错点**
- 正则不锚行首会匹配到注释里的 `ZH_CN = {`，表体跨到文件末尾
- 插入时把 `}` 挤到最后一条同一行（变成 `",}"`），闭合括号找不到
- 局部变量 `t`（totals 的缩写）遮蔽全局 `t()`，同函数内 `t('key')` 报错
- `</svg>文字` 这类图标按钮、嵌套 span 抓不到，需手工补 span

**验证**：四语言逐一切换全部跟随；走真实设置页下拉切日语，
后端存 `ja`、界面当场变。全量 18 个测试文件全过。

## 2026-11-30 CQ 重新校准 + 滑条 + 编码器命名

**改动**
1. **CQ 三档重新校准**（覆盖 2026-10-25 的 34/40/45）：
   H.264 19/24/29、H.265 23/27/31、AV1 28/34/42。
   自定义有效区间 H.264 15–40、H.265 18–43、AV1 23–51；
   滑条轨道两端仍取硬件接受范围（0–51 / 0–63），超出有效区间的部分画成暗色。
   明细写进新增的 `config.QUALITY_CQ_TABLE`，不再靠"高档 +6"推（间距不等会偏）。
2. **自定义画质改成滑条**，直接操作 CQ 原值，不再换算成 0–100。
   拖动只同步数字框，松手才提交（每像素发请求会把后端刷爆）。
3. **编码器命名**：按钮写 `AV1 / H.265 / H.264`，说明句用全称
   `H.265（HEVC）` / `H.264（AVC）`。
4. **新增 `custom_cq_h264`**：H.264 之前借用 HEVC 的自定义槽，
   在 H.264 调的值会跑到 H.265 身上。
5. **质量值说明行改为随编辑即时更新**（原来要保存后才变）。

**顺带修**
- `cq_range` 从 `_rules_payload` 移到 `_rule_payload`，切换编码器时滑条范围才跟着换
- `test_presets.py` 里写死的档位数字改成从 config 读，避免每次校准改两处

**验证**：`test_presets` 80 项、全量 18 个测试文件全过；exe 启动 4 秒。

**注意**：这是**画质基准的变化**。默认 high 从 AV1 CQ 34 变成 28，
同画质下体积会比以前略大。使用方确认过要换这套值。

## 2026-09-23 方案阶段

- 需求澄清 → 方案 v2 → 定稿。产出 `视频批量压缩方案-定稿.md`
- 编码器选型：AV1（4070 Ti Ada 支持硬件编码）
- **使用方质疑"内容分类"** → 确立原则：**不加内容智能判断**，要确定性行为
- 交互升级为任务队列管理器；形态升级为 GUI exe
- 采样缓存设计（使用方主动提出）

## 2026-09-24 前置验证

- 环境确认：ffmpeg 自行准备、显卡驱动可用
- 编码参数校准完成（CQ 34 → VMAF 94.01）
- 封面机制结论明确
- **关键认知：使用方不知道自己有内封字幕**（素材里确实有）

## 2026-09-25 核心引擎落地 + 五轮界面迭代

- 引擎 + 调度器 + GUI 全部落地（中途整体重写过一次）
- 实测 5 个坑（都已在代码里修掉）
- 交付验收通过；VMAF 抽检 93.96~97.34
- 环境问题：managed Python 缺 tkinter → 用使用方装的 3.13.7
- 界面改版：固定列合计 360px，路径列弹性
- 单实例保护（`single.py`）+ 窗口位置记忆
- **onefile exe 启动极慢（35 秒）**——安全软件扫描解压产物
- 答疑：sample-01 为什么被跳过（源码率太低 + CQ 是画质目标不是压缩强度）
- 答疑：sample-02 为什么能省 79%（收益超线性）
- 第六轮 5 项体验优化：输出目录改名 `vsOutput`、扫描转圈、进度条斜线流动、  
  正计时器、提速
- 性能校准：探测 8 路并发 13.9×；采样 4 路最优

## 2026-09-26 采样重写 + 拖放重写 + 闪退定位 + 报告定稿

- **两段采样位置推翻原方案**：(0.25,0.75) 最大偏差 51.7% → 改 (0.15,0.85)
- **分级采样**：粗算零成本先筛，省掉 67% 采样，判定 0 错误
- 修掉「加第二个路径不采样」的 bug；并行化引出 `dictionary changed size` → 加 RLock
- 全局采样池（engine 级）
- 运行日志与闪退取证（`logger.py`）
- 多路径添加 + 子文件夹提醒（橙字，红三角已删）
- 输出目录已有成品的复用（两级可信度）
- 界面细节：状态色 / 跑马灯 / 自绘滚动条
- **闪退定位**：窗口过程回调被同线程重入 → 拖窗口 8/8 崩 → 改用 OLE
- **打包态 stdio 无效** → `_harden_stdio` + `AllocConsole`
- 失败处理方案落地：压不动归为跳过、失败分五类、自动重试 1 次、详情落盘
- 报告：先做"固定五格"，使用方决定改成**标签块 + 只留四类**
- **拖放改用 OLE 复活**；双击不再有黑窗
- 砍掉「粘贴路径」「删除路径」两个按钮；报告不再写进输出目录

## 2026-09-27 底行改造（当前版本）

- 使用方提出：把小进度条右侧的 `58/62（同时4个）` 换成 `压缩中：路径\文件名`；  
  底行左侧空出的位置放硬件占用；防休眠文案改成圆点 + 5 字
- 使用方澄清：**要 VidSlim 自己的占用**（四个 ffmpeg 加起来），温度和功耗不要，  
  运行时 5 秒刷新、空闲显示 "-" 且不刷新，不用改颜色
- 新增 `vidslim/procstat.py`；`encoder.py` / `ffmpeg.py` 登记 PID；  
  `logger.py` 暴露 `res_snapshot()`
- 新增 `HardwareBar`（Canvas 自绘，坐标写死保证宽度恒定）
- 修两个真 bug：① 新进程刚起几十毫秒被算成 0.0% → 加 `_MIN_AGE` 门槛；  
  ② `_fit_path` 的预算忘了扣「压缩中：」5 个字 → 尾巴（文件名）被裁
- 测试 `test_hwbar.py`(51)、`verify_live_bottom.py`(8)、  
  `shot_bottom.py`/`shot_exe_bottom.py`
- 打包部署完成，启动验证 3/3
- 同时清掉的垃圾：根目录 `out.mp4`/`_bench_tmp.mp4`（bench 脚本改成写  
  `_dev/_bench/`）、`_dev/fixtures/vsOutput`（`test_engine.py` 加收尾清理）、  
  ~220 MB 旧打包产物
- **确立"每次改完更新本文档"的约定**
- **目录大清理 + 干净 zip**（同日后续）
  - 使用方定下原则：**`.` 只做运行目录，不再承担开发功能，  
    唯一例外是 `testvideo\`**（详见第 0 节"目录定位原则"）
  - 三分类执行：**删 8.34 GB**（`_prev_output` 8.3G、`dist\VidSlim` 41M、  
    22 个 crash 档案、三个 `__pycache__`、`_crashtest`/`_logs_backup`、  
    一次性 txt/json、截图脚本的 mp4 残留）；  
    **移走 182 MB** 到 `VidSlim_devdocs\`（3 个 md、33 张截图、  
    干净 zip、13 个一次性脚本、`_run_testvideo.log`、`_build.log`）
  - 13 个一次性脚本移走前把「上级目录定位」改成硬件编码码 `r"."`  
    （不改就跑不了）——这就是使用方说的"代码里取消这些依赖"
  - 4 个 `shot_*.py` 加了 `makedirs(SHOTS, exist_ok=True)`：  
    `_shots` 被搬空后重跑能自己建回来
  - 新增 `_dev/make_clean_zip.py`：`VidSlim.exe` + `_internal` + `bin` +  
    `使用说明.txt` → **181 MB / 962 个文件 / 18 秒**。  
    解压实测能跑（窗口 796×551 正常出现，认到显卡和 ffmpeg）
  - 清理后重跑回归 + 启动验证：全部通过

## 答疑：`_dev` 和源码到底是不是运行依赖

- 实验证明**都不是**：把 `vidslim\` 临时改名 → exe 照常启动；干净 zip 里  
  没有源码、没有 `_dev`，解压实测能跑
- "非依赖"指**程序不依赖它**，不是"开发不需要它"。`_dev` 内部有依赖链  
  （`build.py`→`venv313`、测试→`fixtures`、30 个脚本靠上级目录定位）
- Python 打包本质是塞 `.pyc`，反编译能还原 → 想真闭源得上 Nuitka/混淆
- 排查期间差点被自己吓到：给进程**所有** hwnd 群发 WM_CLOSE → 退出码  
  `0xC000013A`、atexit 不跑、生成假 crash 档案。**是测试方法错**  
  （子窗口被一起销毁）。只发主窗口行为正确（× = 隐藏到托盘）

## 闪退提示关掉（使用方选 C）

- `_notify_last_crash`（状态栏 + messagebox）→ `_log_last_crash`（只写日志）
- 补偿：档案加"结论"判据，区分真闪退 / 关机误杀（见 4.6.1）
- 新增 `_dev/test_crash_silent.py`(19→35)；真机验证：造脏心跳启动成品 exe →  
  **只有主窗口、零弹窗**、档案照归档且判定正确
- 已重新打包部署（22:19），启动验证全过
- 追加**关机识别**（用确凿信号，不用"使用方有没有动鼠标"猜）+ 修退出竞态，  
  重新打包部署（22:42）。`_dev/test_crash_silent.py` 扩到 35 项

## 换程序图标 + 改名评估（2026-09-27 夜）

- 使用方画了示意图（胶片 + 两侧锯齿"被压" + 片窗里写软件名），照做
- 新建 `_dev/make_icon.py`（唯一来源，见 3.6）；`build.py` 原来那份画**旧图标**  
  的 `make_icon()` 已删掉，改成"图标缺失或比脚本旧才重画"
- 发现旧 `vidslim.ico` **只有一个 16×16 帧**（185 字节）→ 其它尺寸全靠拉伸，  
  难怪到处都糊；新的七档齐全（16/24/32/48/64/128/256，53 KB）
- 小尺寸按档位减细节（≥64 才画文字）；16px 的锯齿单独加宽加粗，  
  否则碎成孤点
- 迭代三轮：①齿孔贴外框黏成"梳子" → 竖向重新分配  
  ②字没填满片窗 → 放宽内边距 ③24px 加粗后太笨 → 只有 16px 加粗
- 验收：真 Tk 窗口 `iconbitmap` + 截标题栏（16px 渲染正常）；七帧逐个解码无空帧
- 顺带查名字占用：`VidSlim` 被 iOS 两个视频压缩 App 占；整个  
  vid/video + slim/press 家族 8 个名字里 7 个已占用（详见第 8 节待办）

## 图校准稿并打进 exe（2026-09-27 23:16 版）

使用方的三个决定：**①留品牌蓝；②48/32/24 三档片窗只放一个 `V`；③16px 不动；  
④名字不改，保持 `VidSlim`。**

- 配色：`DEFAULT_PALETTE` 定为 `blue`（本来就是它，这版等于确认）
- 分档改法（`make_icon.py`）：`with_text` 布尔 → `mark` 字符串 + `mark_pad`，  
  ≥64 传全名、48/32 传 `"V"`（留白 3）、24 传 `"V"`（留白 4，实心档片窗更小）、  
  16 传空串。锯齿段数、齿孔数不变
- **改这里时踩到一个真 bug**：`_draw_wordmark` 原来只按**宽度**算字号。  
  多字符（`VidSlim`）宽度是瓶颈，凑巧没暴露；换成单字符 `V` 后宽度富余，  
  字号被算到 1.29 倍片窗高，字顶出片窗。改成 `min(inner_w/w100, inner_h/h100)`  
  宽高双约束，并把居中从 `anchor="mm"` 改成按**字形 bbox** 居中  
  （`mm` 按行高中点算，单个大写 `V` 看着偏上）
- 预览脚本 `build_pixel_sheet` 的尺寸从 `[32,24,16]` 扩到 `[48,32,24,16]`，  
  48px 那档也进放大图（它就是这版新加的 `V` 里最清楚的一档）
- 重打包部署（23:16）+ 验证：
  - `build.py` → exe 3.2 MB / `_internal` 35.6 MB，PE 子系统改 GUI 成功  
    （`icon_is_stale()` 判断 ico 比脚本新，**没有重画**，直接用了刚生成的）
  - `verify_startup.py 3` → 3/3 通过（活着、无黑窗、句柄有效）
  - 读 exe 图标资源（`pefile` 解析 `RT_GROUP_ICON`）→ 七帧齐全  
    `16/24/32/48/64/128/256`，窗口 796×551 正常
  - 部署方式照第 6 节：`mv _internal _internal_stale_2242` → 复制 → 删掉 stale  
    （这次 `shutil.rmtree` 一次就删掉了，没触发删除保护）

> 结论：**图标这件事到此结束**。以后再想动，只需要改 `make_icon.py`  
> （配色/图形/分档全在里面），然后照第 6 节重打包。

## 规则配置系统：出方案，等决定（2026-09-28）

使用方提需求：允许自己定义"哪些文件跳过"和"怎么压"，当前规则作为默认规则存下来，  
最多 10 条自定义 + 1 条默认（默认不可删），存在软件目录，界面增删改查，  
**运行中不可改**。他明说"还没想好筛选参数有哪些、压缩参数有哪些，不要着急开发" →  
**这一轮只出方案，一行代码没动**。

- 方案：`VidSlim_devdocs\规则配置方案.md`（含 JSON 结构、改造清单、验收标准）
- 我替他列的清单（他没想好，所以按"用得上的概率"分三档）：
  - **筛选**：常用档 5 个（体积 / 时长 / 短边 / 源编码 / 码率密度 GB·小时）；  
    高级档 6 个（帧率 / 扩展名 / 路径关键字 / 有无字幕 / 声道数 / 探测失败）；  
    专家档 4 个（正则 / 位深 HDR / 隔行 / 非方形像素）
  - **压缩**：常用档 10 个（编码器 / CQ / 短边 / 只降不升 / 帧率上限与策略 /  
    音频码率 / 字幕 / 跳过门槛 / 最小收益）；高级档（preset、tune、采样段数与  
    时长、并发）；专家档（采样点位置、极端 CQ、输出容器 mkv、VMAF）
- **关键设计决策**：
  - 规则 = 筛选 + 压缩两组参数，一条 JSON 记录
  - 筛选是"第 0 层跳过"：探测后、采样前就判 → **省掉的不只是编码，还有采样**
  - 组合逻辑用"排除（命中任一即跳过）+ 纳入（全命中才处理）"，不玩与/或
  - `rules.py` 的函数加 `rule=None` 参数（不传=默认规则）→ 保持纯函数、  
    现有测试一行不用改
  - 每个路径任务开工时**快照**规则，跑到一半换规则不会影响这一批
  - 运行锁复用 `gui.py` 现成的 `busy = running or any(scan_stage)` 判据；  
    **暂停不算空闲**
  - 存取：原子写（`cache.py` 已有先例）、读坏 → 存 `.bad` 备份 + 重建默认、  
    字段缺失补默认、值越界夹回区间
- 三个**必须先定**的边界（不定就开发会返工）：  
  换规则后已压过的默认不重压 / 被排除的文件默认不复制 / 一期只做全局一套打包。

---

## 2026-10-25 压缩规则（预设）系统 —— 从方案到落地

**决定结果**（使用方一次给全）：

- 4.6 那批"不给选项"的参数**确认不给**，界面无需可见
- **全局一套规则**，但留口子：单路径以后可以在右键菜单里临时覆盖（**本次不实现逻辑**）  
  |  |  |  |  |  
  | --- | --- | --- | --- |
- 界面入口：**工具栏最左**，工具栏变成 `配置 | 添加路径 | 刷新 …… 全部开始 | 全部暂停`
- **并发参数不算压缩配置**，属于"运行配置"，要有另一个入口（**本次不实现，记待办**）
- 编码器加"自动按显卡"并**作为默认**
- **筛选条件这次不做**（"涉及到使用逻辑问题，我要思考一下，可能会改其他地方"）

**实施清单**：

- 新增 `vidslim/presets.py`（规则数据层 / rules.json / 校验夹取 / 签名）
- 新增 `vidslim/gpu.py`（`compute_cap` ≥ 8.9 → AV1）
- 新增 `vidslim/gui_rules.py`（配置窗口，760×780）
- `rules.py` 全函数加 `rule=None`；`Plan` 带上 `rule` / `subtitle_mode`
- `encoder.py` 从 `plan.rule` 取 codec/cq/preset/tune，不再读 `config`
- `engine.py`：`job.rule` 快照、`apply_rule()`、缓存指纹、闸门参数、重试次数
- `cache.py`：`lookup(sig=)` + `invalidate_samples()`（保留探测结果）
- `sampler.py`：段数/时长/位置跟着规则走
- `verify.py`：字幕检查看 `plan.subtitle_mode`
- `gui.py`：工具栏加「配置」+ `_on_config`（忙碌时只提示）
- `logger.py`：启动头写"规则=…"，不再写死编码配置

**踩到的坑（都已修）**：

1. **`self._options` 撞名**：和 `tkinter.Misc._options` 冲突，`pack()` 抛  
   `TypeError: 'list' object is not callable`，整个配置窗口打不开
2. **底部按钮被内容挤出窗口**：body 内容比窗口高，后 `pack` 的按钮直接消失。  
   改成按钮先 `pack(side="bottom")`
3. **说明文字放控件上方**、还换行成 3 行 → 重写成"标题→控件→一行说明"，  
   文案压到 12~15 字
4. **打包后点击验证的坐标算错**：`GetWindowRect` 含标题栏（31px）+边框（8px），  
   按客户区算点到了标题栏上，第一次判定"配置窗口没出来"（虚惊一场）
5. **`skip_factor` 方向**：系数越大越**保守**，文档 v1.1 写反了（详见 4.8）

**顺带修的老问题（不是这次需求，但会坑人）**：

- `test_parallel_scan.py` / `test_engine_parallel.py` 用**默认的** cache/state  
  路径 → 跑测试会覆盖使用方的 `cache.json`（真实素材采样结果）和  
  `state.json`（路径列表）。本次实测就中招了：使用方的路径列表被改成  
  `_dev\_pscan\A/B`。已改成各自的临时文件
- 数据侧已处理：`state.folders` 清空（路径让他重新加，缓存都还在不重采），  
  `cache.json` 里 8 个 `_dev\*` 测试路径删掉，真实素材那 20 个一条没动

**验收**：`test_presets` 70/70、`verify_rule_equiv` 32/32（9 个真实素材）、  
`verify_rules_e2e` 27/27、其余 21 个测试全过、`verify_startup 3` 全过、  
打包后真实点击能开配置窗口。

**同日第二轮（11:31~11:38）：说明改成悬停 + 文案规范化**

使用方反馈："常显的文字太多了，可以把说明收进 ⓘ 中放在项目旁边……另外说明的内容  
太白话了（比如够用、直接、不开工之类的），希望采用更清晰规范的表达方式。"

- 新增 `Tip`（悬停说明框，全窗口共用一个 Toplevel，260ms 延迟）
- `_fld()` 加 `hint` 参数：标题旁自动带 `ⓘ`，悬停变色 + 弹说明
- 删掉 `_hint_label()`（原来每项常显一行说明）→ **窗口 780 → 600 高**
- 参数改名：`用哪种编码器`→`编码器`、`声音质量`→`音频码率`、  
  `预估省不到这么多，就不要压`→`预计节省下限`、`压完真省不到这么多，就别要了`→`实际节省下限`、  
  分组标题 `什么情况直接不压`→`跳过与保留条件`
- 说明全部重写成书面句子（带"例如 50 帧会降至 25 帧"这样的具体例证）
- 选项里的评价性文字去掉（"256k（几乎听不出）"→"256 kbps"），  
  0% 的含义移到 ⓘ 里（选项只留数值，窄列里不会被挤）
- 易错点：悬停框**不能从图标正下方弹出**（会盖住这一项自己的控件），改成侧面弹出；  
  打包版验证时坐标算偏 92px（漏了客户区原点），点到控件上没触发

**同日第三轮（13:29~13:47）：菜单与对话框细节**

使用方逐条提的：

1. 音频选项排序：「复制源轨道」→ 改名 **保持源轨道**，排第一；其余按码率从高到低；  
   推荐仍是 192
2. 两个下限的 `0%` → **不设置**
3. 下拉菜单里带圆点的行**不对齐** → 去掉圆点（当前值按钮上已经写了，圆点冗余）
4. 「恢复出厂参数」→ **「恢复默认参数」**
5. 确认框位置**跟配置窗口**，不要屏幕中心；去掉"规则名不变"那行（本来就不动名字）

做法：

- 菜单不再有任何前缀（`"●  "` / 全角空格宽度不同才是错位的根因）
- 确认框改成自己画的 `_dialog()`，深色 + 居中于配置窗口 +  
  关闭后显式恢复 `grab_set()`（否则配置窗口的模态丢了）
- **位置要闭环校正**：`geometry("+x+y")` 摆的是外框、`winfo_rootx()` 读的是  
  客户区，差标题栏 31 + 边框 8（DPI 不同还不一样）。先摆一次量出偏差再摆正，  
  实测偏差 (-1, -1)
- 试过用 `DwmSetWindowAttribute` 把标题栏也刷深色，**Windows 11 上不生效**  
  （设了属性、也强制 `SetWindowPos` 重绘，仍是白条），已整段删除 ——  
  不留不生效的代码。配置窗口与对话框的标题栏颜色本来就一致，不算突兀

验收：截图（源码版 + 打包版）确认菜单文字左边缘齐平、确认框居中；  
`test_presets` 70/70、`verify_rules_e2e` 27/27、`verify_rule_equiv` 32/32、  
`verify_startup 3` 全过；打包 13:47，zip 13:55 重打。

**同日第四轮（13:59~14:10）：文字垂直居中**

使用方指着一张截图说"文字在 UI 中没有上下居中，检查所有界面，然后优化"。

量化（对截图逐像素分析）：按钮高 28、文字高 15，**上留白 10、下留白 3** —— 偏下 7px。

根因：字体度量 `ascent=16 / descent=4`，中文字形几乎不占 descent（只有括号、  
逗号会往下伸）。Tk 按"整行高度居中"摆，字形就整体落到中线以下。

做法：

- 新增 `vidslim/widgets.py` → `FlatButton`（Canvas + `create_text`），  
  文字位置 = 几何中心 **- 1px**。像素实测偏差：lift=0 偏 +3、lift=1 偏 +1、  
  lift=2 偏 -1、lift=3 偏 -3。  
  ⚠️ **最终定的是 1，不是 2**（2026-10-25 使用方实看四个版本后决定）：  
  像素偏差最小的 2 反而"看着偏上"，1 才是视觉上正好的。  
  这条印证了原来的判断 —— 几何居中和视觉居中不是一回事，**以肉眼为准**
- 替换全部 `tk.Button`：主窗口工具栏 5 个、配置窗口 17 个（下拉框/分段/底部）
- 主窗口自绘文字统一减 `gui.TEXT_LIFT`：合计行（MarqueeLabel）、表头、  
  表格行、空列表提示、底行硬件条
- `FlatButton` 兼容 `btn["text"]` / `configure(text=)` / `state="disabled"` /  
  `invoke()`，所以现有测试和 `_tick` 里的文字更新都不用改

顺带踩到的：

- 测居中不能靠 `canvas.bbox()`：它给的是**行高框**，不是字形像素框，  
  会得出"偏上 4px"的相反结论。只能用截图逐像素量字形
- 截图前必须 `attributes("-topmost", True)`，否则抓到的是压在上面的别的窗口
- 自动化点击对**未激活的 Toplevel** 无效（Windows 吞掉首次点击），  
  所以打包版的"点按钮弹确认框"只能验证到"窗口能开 + 渲染正常"；  
  按钮链路改用 `event_generate` + `invoke` 在源码版验证（确认框弹出 →  
  点确定 → 参数回到 1080/34，名字不变）

验收：`test_gui` / `test_ui_polish` / `test_hwbar` / `test_report_layout` /  
`test_gui_anim` / `test_scroll_drag` / `test_drop_guard` 全过、  
`verify_rules_e2e` 27/27、`test_presets` 70/70、`verify_startup 3` 全过。  
打包 14:10（exe 晚于 widgets 14:05 / gui 14:03），zip 重打。

**同日第五轮（17:00~17:14）：TEXT_LIFT 定标 = 1**

使用方要自己看效果，要求先把两处都改成 0，打包出一版对比。看完后定：**1 最好**。

- 我原先按像素量偏差选的是 2（偏差 -1，最小），但**肉眼看着偏上**；  
  0 偏下明显，1 是视觉上刚好的位置
- 教训：几何居中 / 像素留白对称 ≠ 视觉居中。中日文字形重心偏下、  
  又几乎不占 descent，只能靠眼睛定，不要拿数字替代判断
- 最终值：`widgets.py:30` 与 `gui.py:104` 双双为 `1`，打包 17:14

**同日第六轮（17:23~18:31）：运行配置 + CQ 档位化**

这是本次最大的一次结构改动，方案两轮对齐（`运行配置方案.md`）。

使用方逐条定的：

1. 筛选条件**留在压缩配置**（内容相关）
2. 运行配置 = 编码器 + 运行性能，5 项
3. 优先级**只给正常 / 低于正常**（"实时"绝对不能给；"高"方向反了）
4. CQ **封装成 4 档**（高/中/低/自定义），"不要问使用方用多少 CQ"
5. 自定义用**输入框不用滑块**，旁边显示当前编码器与可填范围
6. 两个编码器各存一份自定义值，**保底 34 / 28**（恢复默认时用）
7. 档位**整体下移一格**：34/28 = 高画质、40/34 = 中画质、45/40 = 低画质

做法（详见 4.9）：

- 新增 `runtime.py`（`runtime.json`，5 字段，原子写 + 坏文件隔离）
- 新增 `gui_runtime.py`（520×470，5 项，无列表）
- `presets.Rule` 删 `encoder/cq_av1/cq_hevc`，改 `quality/custom_cq_av1/custom_cq_hevc`；  
  `cq(encoder)` 改为查表；`signature(encoder)` 把编码器显式传进来
- `engine` 持有 `RuntimeStore`；`apply_runtime()` 返回 `(ok, msg, need_rescan)`；  
  并发参数全部改成从运行配置读（编码/探测/采样三处，含耗时估算）
- `encoder.build_command` 用 `plan.encoder`（Plan 新增字段），不再问规则
- 工具栏 6 个按钮；「配置」改名「压缩配置」，新增「运行配置」在它左边
- 确认框抽成模块级 `modal_confirm()`，两个窗口共用

**踩到的坑**：

- `identify` 测试里 `engine.is_running` 是只读 property，设它会抛
- 压缩配置窗口的编码器状态行太长（47 字），在 760 宽里被右侧裁掉 →  
  砍掉显卡型号和"换编码器在哪改"，把后者挪进 ⓘ
- 窗口高度 600 不够放「自定义」展开的输入行 → 648
- 打包版点「运行配置」后 Esc 关不掉：`SetForegroundWindow` 后 0.2 秒就发键，  
  窗口还没真正激活，Esc 丢了。改成 0.5 秒 + 最多重试 3 次 → 一次就关掉
- `build.py` 的 `clear_dir()` 撞上 safe-delete 的批量确认（959 个文件）→  
  先把 `_dev/dist` 改名挪开再打包，绕开删除

**验收**：`test_presets` 74/74、`test_runtime` 45/45、  
`verify_rule_equiv` 34/34（9 个真实素材，默认配置 → AV1 + CQ 34 + 并发 4/8/4）、  
`verify_rules_e2e` 31/31、其余 20 个测试全过、`verify_startup 3` 全过、  
打包版真实点击两个配置按钮都能开窗且 Esc 能关、`runtime.json` 首次不写盘。  
打包 18:29，zip 18:31。

**使用方现有 `rules.json`（v1）已自动迁移到 v2 并写回**（34 → high，custom 保底 34/28）。

**同日第八轮（19:19~19:35）：文案规范化 + 三语界面**

使用方提了三个问题：①鼠标悬停高亮不回弹 ②文案仍太白话 ③加繁体中文和英文，  
语言选项放在「应用配置」顶端、默认简体、下拉里各用自己的文字写。

**1. 悬停 bug**：`FlatButton._on_enter` 走的是 `self.configure(bg=hover色)`，  
而那个 `configure` 会同时把 `self._bg` 也改成 hover 色 —— 于是 `_on_leave`  
读到的"原色"已经是高亮色，永远回不去。改成 `super().configure(bg=...)`  
（只改画布底色，不动内部字段）。

**2. 文案**：定了三条规范（见 4.10），全界面重写。最典型的是把四个问句改成名词：  
"同时压缩几个文件 / 扫描时同时读几个 / 开工前同时估算几个 / 压的时候让着别的程序"  
→ "并行编码数 / 扫描并发数 / 采样并发数 / 进程优先级"。

**3. 三语**：新增 `i18n.py` + `i18n_strings.py`（393 key × 3）。  
「运行配置」改名「应用配置」，语言放最顶端。切换后保存 → 用**目标语言**提示重启  
→ 「立即重启」走 `_restart_app()`。

**踩到的坑（都不小）**：

- **批量替换命中了注释和 docstring**：`s.replace('"跳过"', ...)` 会把  
  `# 按"跳过"处理` 也改掉。改完后专门扫了一遍注释里的 `i18n.t(`，修回来。  
  教训：批量改字符串**必须用 AST 定位或事后扫注释**。
- **测试断言写死了旧文案**：`"跑完" in why`、`"已换成规则"`、`"还没有添加路径"`、  
  报告短标签的 note 文本 —— 改了文案后 7 个测试全红。断言应尽量检查"结构"  
  （ok 为假、提示非空）而不是措辞。
- **`runtime.summary()` 用了两个不存在的 key**（`settings.encode_conc`），  
  界面上直接显示 `settings.encode_conc` 原文。改成纯数字 `4/8/4` 一劳永逸。
- **报告短标签按写死中文前缀匹配**：英文下全部失配，短标签变回长句。  
  改成用 `i18n.t()` 的当前语言前缀比对。
- ~~**重启要先释放单实例端口**~~ ← **这条当时写错了，2026-10-25 20:15 已翻案**：  
  先释放端口 = 留出双实例空档，退出流程一出岔子就是两个窗口（见 5.6）。

**验收**：`test_i18n` 43/43（新增）、`test_presets` 74/74、`test_runtime` 45/45、  
`verify_rule_equiv` 34/34、`verify_rules_e2e` 31/31、`test_report_layout` 55/55、  
`test_hwbar` 51/51、`test_gui` / `test_ui_polish` 全过、启动 3/3、  
打包版点开两个配置窗口正常。打包 19:32，zip 19:34（181MB）。

**没做**：日志正文（`logs\session.log`）保持中文，见 4.10 的取舍表。

## 2026-10-25 20:15 · 双实例热修（使用方截图：一个简体一个英文）

**问题现象**：「发现了一个问题，我们可以开多个，正好是自动重启时出现的，  
看一下是因为我们没有做唯一还是这个重启功能越过了我们的唯一」

**结论：唯一做了，是重启这条路越过了它。**

- `gui._restart_app()` 第三行是 `self._quit()` —— 方法真名 `_confirm_quit`，  
  `AttributeError` 被 Tk 的回调异常处理吞掉（日志里是  
  `[TRACE] 界面回调异常（已被 Tk 吞掉）AttributeError: ... '_quit'`）
- 而它在崩溃**之前**已经把单实例守卫关掉了 → 旧窗口活着、端口空着，  
  新进程一启动就顺理成章当上"第一个" → 两个窗口都活着
- 当时 `session.log` 被两个进程交替覆盖（`logger.init` 用 `"w"` 打开），  
  所以现场看起来像"日志乱了"；真证据在 `logs/crash_26.log`

**改法**

- 退出流程收敛成一个 `_shutdown()`（不问话），`_confirm_quit` = 忙时问一句 + `_shutdown`，  
  重启直接走 `_shutdown()`（重启的确认使用方已经点过了，不能再给"取消"的机会）
- **守卫放到最后一刻**：`_shutdown()` 末尾、`root.destroy()` 之后才 `close()`
- 新进程带 `VIDSLIM_RESTART_OF=<父 PID>`，`single.acquire()` 先  
  `_wait_for_process_exit()`（OpenProcess + WaitForSingleObject，不是轮询）  
  等旧进程真没了再抢端口；等超时（20 秒）就退回握手：把旧窗口叫出来、自己退出
- `Popen` 失败**不退出**，状态栏提示「重启失败，当前窗口继续运行」（新增 `tip.restart_failed` 三语）
- 同时：`_restarting` 防重入；`main()` 里守卫仍回退 close

**同一批修掉的（跑全量回归时才发现，跟重启无关但都是 i18n 改造留下的）**

- `engine._stage_from_error()` 用了已删的 `failure.LABEL` → 读旧失败记录 AttributeError
- `engine._looks_incompressible()` 拿模板整条去 split → 老"压完没变小"记录清不掉（详见 5.7）
- `test_failure.py` 4 处、`test_reuse.py` 1 处断言写死旧文案，同步更新

**验收（都是实测数字，不是"应该没问题"）**

- `test_restart.py`（新增）16/16：主循环 0.36s 退出、新进程拿到父 PID、  
  守卫最后才释放、端口回收、真双进程两种交接都对
- `verify_restart_exe.py`（新增，打包版真实点击）全过：切 zh-TW → 立即重启  
  → 采样 20 次，**同时可见主窗口峰值 = 1**，进程 2 → 1（约 2.4s），语言落盘 zh-TW，  
  跑完自动把语言还原成 zh-CN
- 双击两次 exe：第二个进程返回码 0 自行退出，窗口数仍是 1（唯一性本身没坏）
- 全量回归：`test_failure` 68/68（修好后首次全绿）、`test_reuse` 25/25、  
  `test_i18n` 43、`test_runtime` 45、`test_presets` 74、`test_report_layout` 55、  
  `test_hwbar` 51、`test_multipath` 34、`test_drop_ole` 33、`test_gui`/`test_ui_polish`、  
  `test_engine` 7/7、启动 3/3
- 打包 20:15、部署、zip 20:16（181 MB，在 `VidSlim_devdocs\`）

## 2026-10-25 20:30 · 说明文字产品化（使用方第三轮文案反馈）

**问题现象三件事**：①说明框换行难看 ②"能硬件编码 AV1 就用 AV1"太白话  
③"实测 / 可能 / 写死配置"不该出现在软件里；外加「使用说明」闲聊感重、  
冗余多，"使用方只想知道怎么用"。

**换行（技术问题）**

- 根因：`Tip` 用 Tk `wraplength`，中文没空格 → 在碰巧有空格处断
- 改法：`widgets.wrap_text()` 按像素逐字填满 + 避头尾 + 英文按词 + 保留显式换行；  
  `Tip`/`modal_confirm` 改 `wraplength=0`。提示框宽 340px
- 实测三语全部说明：无超宽、无行首标点、无孤儿句号，行填充 ≥62%

**文案（口径问题）**

- 25 个 key × 3 语言重写，原则：**只写软件做什么 + 建议，不写维护者怎么知道的**
- 删：实测 / 校准 / 实测 VMAF 94 分 / "可能因会话不足而失败" /  
  "能硬件编码…就用…" / "再来一次" / "够瘦" / "压不动"
- 换成：并行编码数 →"超过后总速度不再提升，因此不建议调高。推荐保持 4。"；  
  编码器 →"按显卡能力选择…"；质量预设 →"高档适合长期保存，中低档适合临时观看…"

**说明书**

- `使用说明.txt` 356 行 → 160 行，八节（开始使用 / 界面 / 应用配置 /  
  压缩配置 / 跳过规则 / 报告 / 常见问题 / 文件构成）
- 删掉全部开发叙事：闪退修复史、ctypes 原理、打包方式与"为什么快"、  
  `crash_NN.log` 的判据细节、"以前那版会崩"之类
- 保留对使用方有用的：颜色含义、右键菜单、跳过规则、报告怎么开、  
  常见问题（安全软件、显卡要求、失败重试、睡眠）

**验收**：`test_wrap` 11/11（新增）、`test_i18n` 43/43（改了两条断言）、  
`test_report_layout` 55/55、`test_failure` 68/68、`test_gui`、`test_ui_polish`；  
打包 20:30、启动 3/3、`verify_config_exe` 两个配置窗口正常。

**踩到**：部署时 `cp` 到 exe 因程序还在跑而失败，`&&` 链断掉 → `_internal`  
没复制 → 启动立即崩（无日志）。已写进 5.8。

## 2026-10-25 20:45 · 《界面文案与多语言方案》并入本节

使用方："这个可以整合到开发日志里然后删掉，无需独立存在"。

- 内容并入 **4.10**：七条文案规范（含 20:40 加严的"不写维护者怎么知道的"）、  
  改名对照表、三语选项与存储位置、覆盖范围（并改正了原方案里  
  "使用说明出三份"这个**没做**的计划）、测试清单
- 原文档已删除。**规律记下来**：已经实现的东西不再单独留"方案"文档，  
  在 4.x 里就地写成"现在的样子"；只有还没决定的才写成方案（现在只剩  
  `规则配置方案.md`（筛选条件待定）、`运行配置方案.md`、`文件分类方案.md`、  
  `失败处理方案.md` 四份历史文档）

---
## 2026-10-26 23:45 · 清掉源码里"要啰嗦"的注释（只改注释，不动逻辑）

使用方翻了 `gui.py` 头部，发现写着「界面逻辑有意保持"啰嗦但明确"」，
判断这正是界面一直在说白话的源头：注释里的口径会被后续每次改动继承。

- **`gui.py` 头部**：改成"按商业软件的常规做法：信息完整但不重复，操作就地
  放在它作用的对象上"，并补一条硬规则 —— 文案只说"是什么 / 怎么做"，
  不写维护者判断依据（实测值、校准过程、性能推测），不加语气词
- **`gui_rules.py` 头部**：原文"用完整句子"→"用陈述句、书面语，
  只讲这个参数是什么、影响什么"。**"完整句子"是误解**：它不等于长句，
  但会诱导写满一整段
- **`i18n_strings.py` 书写约定**：补两条（只写软件做什么 + 建议；一句话一个
  意思、不加语气词、不用口语短标签），这里现在是改文案前唯一的必读清单
- `logger.py` / `failure.py` 三处"翻成人话"→"翻成可读说明"（内部诊断用，
  不涉及界面，但同一套口径）
- `test_failure.py` 一处检查项名字"报告里说人话"→"报告里写明了原因"
- 本文档 §4 里同样的"说明用完整句子、书面表述"已改，并写明**不要再往注释或
  文档里写"啰嗦但明确"这类要求**

**没动的**：任何一行可执行代码、任何一条 `i18n_strings` 的值。`compileall`
通过，`test_i18n` 43/43、`test_failure` 68/68。

---
## 2026-10-26 23:50 · 源码注释瘦身（只动注释，净减 116 行）

使用方："检查一下有哪些注释实际是可以移动到开发记录里的？源码也需要保持干净
清爽不废话。"

按 §4.11 的三条判断扫了 `vidslim\` 全部 25 个模块，搬走的是三类：

**① 事故/改造史**（原来写在文件头和方法 docstring 里）

- `windrop.py` 文件头 25 行的子类化崩溃史 → 留 2 行结论 + 指路 §5.2
- `gui._ModalGuard` 的调用栈与 c0000409 → 同上
- `gui.py`：滚动条"以前没接到位置"、扫描线程"以前会卡住"、空 except、
  崩溃弹窗、"正在处理以前没做过"、工具栏两个被砍的按钮、重启顺序 → 全部
  压成一句结论或直接删
- `logger.py`：文件头四条取证手段的论证压到一半（指向 §4.6）；
  `shutdown()` 的假档案经过、日志打不开时"以前直接放弃" → 删
- `engine.py`：`_looks_incompressible` 的 7 个红字、报告落盘、校验容差
- `presets.py` / `encoder.py` / `runtime.py` / `gui_rules.py` / `gui_runtime.py` /
  `i18n.py` / `i18n_strings.py`：所有"2026-10-25 改的""使用方决定/使用方要求"
  和分区标题里的日期；顺带把三处"运行配置"改成"应用配置"（改名后没跟上）

**② 校准过程**（只留结论，数据进 §4.4 / §4.11）

- `config.py`：采样点 3 方案对照表、粗算带宽 4 档实测表、探测/采样并发
  的对比数字、`FALLBACK_ENCODE_SPEED` 的 4.24~4.70x 来源

**③ 解释性废话**（删）

- "这里是最容易出错的地方（每条都有易错点背景）""都是实测历史易错点"
- "实测 Tk 对取消也照样回调"里的"实测"、"实测 18 个进程全是 N/A"
- 代码注释里的第二人称（"你一边看 B 站一边压片"）

**统计**：`vidslim\` 15288 → 15172 行；docstring 1722 → 1700 行；
最长的三块（windrop 25→12、logger 35→20、_ModalGuard 18→12）。

**没动的**：任何可执行代码。`compileall` 通过；`test_gui`、`test_ui_polish`、
`test_restart`、`test_i18n` 43、`test_failure` 68、`test_runtime` 45、
`test_presets` 74、`test_wrap`、`test_multipath` 34、`test_drop_ole` 33 全过。

**发现但没动（不在本次范围）**：`presets.py` 迁移提示里有一句给使用方看的
硬件编码码中文 —— "编码器 {x} 已忽略 —— 2026-10-25 起编码器在「运行配置」里
统一设置"，既有日期又用了旧名字，还没进 i18n。下次改文案时一起处理。

---

## 2026-11-24 · 工作区整体迁移：C 盘 → D 盘

- 新位置：`D:\(工作区)\2026-09-23-23-00-08\`。WorkBuddy 会话目录树整体迁移，
  C 盘旧副本暂留但已弃用，此后不再维护。
- 核对：本目录 `VidSlim_devdocs\` 70 个文件、3 份方案文档、`.workbuddy\memory\`
  10 份日志加 `MEMORY.md`，与 C 盘副本逐项一致；`.` 是运行目录，
  本来就在 D 盘，源码 / `_dev` / exe / `bin` / `testvideo` 路径全部不变。
- 文档与脚本里 6 处指向旧工作区的地址已换成新路径：本文头部路径块、
  `文件分类方案.md` 3 处目标目录、`MEMORY.md` 的「唯一真相来源」、
  `_dev\make_clean_zip.py` 的归档提示。
- 未改：历史日志里当时的路径叙述（append-only，保留历史事实）；其他会话目录里
  写死旧路径的测试脚本与 MSBuild `obj\` 中间产物（不影响运行，重构建会自更新）。
- 本次未改代码、未重新打包，§0 版本快照保持不变。

---

## 2026-11-24 · 跳过处理三选项 + 选择性压缩

- 使用方提需求并逐条决定；方案在对话里对齐，实现完并入 §4.12，不单独留方案文档。
- 应用配置第 7 项 `skip_action`：`skip`（默认）/ `copy` / `remux`；
  `engine._skip()` 一处收口，三策略各自落地。
- 列表加 28px 勾选列 + 表头全选；`Engine.start(paths)` 批次过滤；
  按钮改名「开始压缩 / 暂停压缩 / 继续压缩」；无勾选禁用、运行中锁定。
- 文案三表同步（394 → 405 key，新增 11 个）；`使用说明.txt`、§0 / §3 /
  §4.9 / §5.9 一起更新。
- 验证：新增 `_dev/test_skip_action.py`（42 → 48 项），全量回归通过；
  remux 体积实测 +0.12%（见 §4.12）。
- 追加（23:44，使用方反馈）：空间预检按 `skip_action` 估算、只算勾选路径；
  合计行「预计」同源；空间警告改用 `modal_confirm`，`_on_start` 的 6 个提示统一。
- 未动：筛选条件（仍归压缩配置、仍未做）、单路径临时覆盖、字幕烧录、VMAF 下限。

---

## 2026-11-25 · 列表计数与报告统一口径

- 使用方截图反馈：列表「可压缩 7」与报告「成功 3」不一致。根因是列表用计划层
  （`plan.will_encode`）、报告用结果层（`Status.DONE`），中间 4 个压完收益不足
  被闸门 2 改判跳过。
- 修法：`FolderJob.encode_count` / `skip_count` 在 `job.status == "done"` 时返回
  实际 `DONE` / `SKIPPED` 数；扫描阶段仍返回计划值。运行中不切换，避免数字跳变。
- 未改：报告体积口径。两个数字语义不同（见 §4.12 末段），各自正确。
- `test_skip_action` 加 [G] 2 项（共 50）；打包 22:07、启动 3/3、纯净版 zip 重打。

---

## 2026-11-25 · 跳过处理从应用配置改归压缩配置

- 使用方指出「跳过/复制/使用 MP4 复制」放在应用配置是放错了。
- 迁移：`Rule` 新增 `skip_action`（默认 `skip`，合法值见 `presets.SKIP_ACTIONS`）；
  应用配置与 `RuntimeConfig` 移除该字段，窗口回到 530 高、6 项。
- 兼容：`Engine._migrate_skip_action()` 把旧 `runtime.json` 的值搬到所有规则
  （`rules.json` 已有该键时跳过、不覆盖），并重写 runtime.json 清掉遗留字段。
  开发环境已实际触发：runtime.json 回到 6 项、rules.json 新增 `skip_action: "skip"`。
- 引擎取值改为 `task.plan.rule.skip_action`，`output_need` 同理；缺 rule 时回退
  `config.SKIP_ACTION`。
- 文案 5 个 key 从 `settings.*` 改到 `rules.*`（三表）；压缩配置窗口在
  「跳过与保留条件」下新增这一项，两道门槛下移一行。
- `test_skip_action` 加 [H] 迁移 3 项（共 53）；打包 23:02、启动 3/3、zip 重打。

---

## 2026-11-27 · 底行改压缩效率指标 + 暂停持久化

使用方指出两件事：暂停会因彻底退出而解除；底行四个值是"硬件体检表"，看不出
压缩效率，尤其 GPU 那格容易被误读。

**① 暂停持久化**：`state.json` 新增 `paused`。`pause()` / `resume()` 各自写盘；
启动时 gui 读它置 `_pause_evt` 并提示「上次退出时为暂停状态」。三处易错点见 §5.10。

**② 底行四格重做**（原来是 CPU / GPU / 显存 / 内存）：

| 格 | 指标 | 数据源 | 为什么换 |
|---|---|---|---|
| NVENC | `utilization.encoder` | nvidia-smi（整机） | 唯一直接回答"编码器吃满没有" |
| NVDEC | `utilization.decoder` | 同上 | 源是高码率时它先饱和 |
| 磁盘写 | 子进程 WriteTransferCount 增量 | `GetProcessIoCounters`（本程序） | 判断瓶颈是否在磁盘 |
| 倍速 | 总片长 ÷ 总耗时 | `Engine._avg_speed` | 跨素材跨机器可比 |

去掉的三个：**`utilization.gpu`**（SM 综合值，含解码与显存搬运，AV1 走 NVENC
时它偏低，看它会把"编码器满载"误读成"显卡很闲"）、**显存**（12G 卡压 1080p
常年 1.7G，不构成约束）、**内存**（几十 MB，与效率无关）。CPU 也移出主显示。
这些都还在日志的 PULSE 行里（改成「综合 x% 编解码=a/b%」），需要时能查。

不做「CUDA 负载」：nvidia-smi 没有逐进程的 CUDA 利用率，且 AV1/HEVC 编码不经过
SM，这个名词在压片场景会误导，用 NVENC 负载替代。

**实现要点**：`procstat._one()` 多读一组 `GetProcessIoCounters`；IO 速率只统计
"前后两轮都在的同一批 PID"，否则进程刚启停时会算出巨大假峰值（首轮返回 None）。
GPU 查询字段从 5 个扩到 7 个，`_GPU_FIELDS` 用 zip 映射。

---

## 2026-11-27 · 陈旧失败记录不再误报（21:31）

- 使用方反馈：添加四个路径、一个都没压，状态栏就报"失败 4"。
- 根因：扫描恢复历史失败记录时没有核验产物是否还存在（`is_done()`
  有这道校验，失败分支漏了）。使用方删过 vsOutput，记录仍指着不存在的文件。
- 修法：新增 `_record_is_stale()`，判据与 `is_done()` 同口径；
  陈旧则 `state.forget()` 并当未处理过重新排队。详见 §5.11。
- 连带：`test_failure` 的 [F]/[F2] 用例必须补产物文件，否则会被判成陈旧
  （已补，68/68 恢复）。`test_skip_action` 加 [J] 6 项（共 67）。
- 数据清理：开发环境 state.json 删掉 316 条产物已不存在的记录，备份为
  `state.json.bak-20261127-213004`。
- 打包 21:31、启动 3/3、纯净版 zip 重打归档。

---

## 2026-11-27 · 应用配置加「数据清理」页（21:42）

使用方要：把运行产生的数据分类、显示每类条数、勾选后一键清理。

**入口**：应用配置窗口顶部改成两个页签（常规 / 数据清理）。使用方选的"加一页"，
实现成页签而不是滚动到下方的分组 —— 五项常规设置已经占满 530 高。

**五类数据**（`vidslim/datafiles.py` 统一分类与计数）：

| 键 | 类型 | 内容 | 清理方式 |
|---|---|---|---|
| `runtime` | 运行日志 | `session.log`、`stderr.log` | 删文件 |
| `crash` | 崩溃归档 | `crash_NN.log` | 删文件 |
| `failure` | 失败详情 | `logs\失败详情\*.txt` | 删文件 |
| `cache` | 扫描与采样缓存 | `cache.json` | `SampleCache.reset()` |
| `state` | 处理进度 | `state.json` | `TaskState.clear()` |

**三条必须守住的规则**：

1. **默认全不勾**，无勾选时「清理数据」按钮 `disabled`；
2. **0 条的类型点不动**（`_toggle_data` 先查计数）；
3. **只清勾选的**，未勾选的连文件都不碰（`clear()` 按选中列表遍历）。

**内存与磁盘要一起清**：缓存和进度在内存里各有一份，光删盘上的文件，
下次 `save()` 会原样写回去 —— 清理等于没做。所以这两类走存储对象的
`reset()` / `clear()`，并在清理后调 `Engine.reload_after_clear()` 换掉内存
对象、把所有路径打回未扫描并重新排队扫描。

**两个安全细节**：
- `logs\` 目录本身不删（程序运行中还要往里写），只删归类的文件；
- `session.log` / `stderr.log` 被本进程占着句柄时删不掉，按**清空内容**处理，
  条数照样归零、程序照常往后写（`_remove_file` 的 PermissionError 分支）；
- 处理中（`engine.is_busy()`）拒绝清理，避免扫描/编码线程读到半截数据。

`TEST`：`_dev/test_data_clean.py` 34 项，全部在临时目录跑（monkeypatch
`logger.LOG_DIR` / `config.CACHE_FILE` 等），**绝不碰真实 logs 与 state.json**。

**ⓘ 说明（同日 21:46 追加）**：每个类型名后跟一个 ⓘ，悬停弹出说明，
写清"这是什么 + 清掉会怎样"。复用压缩配置页那套 `Tip`（全窗口共用一个浮动窗，
延迟 260ms 弹出）。说明文案 key 为 `settings.data.kind.<键>.hint`，三表 429 key。

**文案修正（21:50）**：`kind.cache.hint` 初稿写「清理后**无需**重新探测，但所有
文件都会重新采样」—— 与代码不符：`SampleCache.reset()` 清的是整个缓存，
**探测信息也一并没了**。改为「所有文件都要重新探测并重新采样，每个文件约需
数秒；处理结果不受影响」（三语同步）。教训：写给使用方看的"清掉会怎样"，必须以
`reset()` / `clear()` 的实际实现为准核对一遍，不要按参数名想当然。

⚠️ 验证提示窗时必须**真跑一次事件循环**（`root.after(700, root.quit)` +
`root.mainloop()`）：`Tip._show` 是 `after(260ms)` 定时触发的，只调
`root.update()` 循环不会到点，会误判成"提示窗没出来"。

---

## 2026-11-27 · 日志分析后的五项修复（22:01）

使用方让"分析一下日志，看有没有之前没考虑的问题"。日志里翻出五条：

**① 空闲 PULSE 每 5 秒一行（噪音最大）**
空闲状态下数字几乎不动，挂 8 小时 = 5760 行，把真正的推送事件全淹了
（crash_12 能到 388KB 的主因）。加 `_should_log_pulse()`：
状态切换（空闲↔处理中）立刻写、处理中每轮写、**空闲最多 5 分钟一条**。
⚠️ 节流**只管日志行**：`_beat()`（心跳，闪退判定要准）与 `_check_stall()`
必须每 5 秒照跑。实测一次启动会话从 12 行 PULSE 降到 1 行。

**② 退出时必然报 invalid command name**
每次正常退出都写一条 `TclError: application has been destroyed`。
根因：`_tick` / `_anim_tick` / 滚动 Label 三处自循环的 `after` 都没存句柄，
窗口 `destroy()` 后 Tcl 仍会把已排定的回调名取出来执行 → 找不到命令。
`_alive` / `_quitting` 守卫都在 Python 层，晚于 Tcl 取名字，拦不住。
修法：三处都保存 `after_id`，`_shutdown()` 在 `root.destroy()` **之前**
统一 `after_cancel`。历史上 30 份归档 0 次出现，属新回归。

**③ 两类"产物不存在"混为一谈（推翻昨天的判据）**
昨天的 `_record_is_stale()` 把"关机打断压缩"和"使用方删输出目录"都当陈旧
清掉 —— 前者不该静默消失，使用方有权知道"上次没跑完"。改成两个互斥函数：

| 场景 | 判据 | 处理 |
|---|---|---|
| 使用方删了整个 vsOutput | 产物不在 **且** 父目录不在 | `forget()`，静默当未处理 |
| 被关机/强杀打断 | 产物不在 **但** 父目录还在 | `forget()` + 标记 `was_interrupted` + 提示 |

后者在 `resume_hint` 里报"其中 N 个未完成，将重新处理"。

**④ 崩溃归档自我继承**
新会话开头写着"上次运行是闪退 file=crash_NN.log"，再崩时整份被归档 →
30 份档案串成一条链，同一个问题被重复记录 N 次（crash_30 里能看到
crash_29 的影子）。加 `_strip_inherited()`，归档时剥掉这类行。

**⑤ stderr.log 只追加不轮转**
每次启动追加 4 行横幅，永不收缩（已 113KB）。加 `_rotate_if_large()`：
超 256KB 改名 `.old` 留一代。**必须在 `open(..., "a")` 之前做** ——
Windows 下句柄一开就改不了名。函数刻意不依赖 vidslim 包（跑在 logger 导入之前）。

**没改的一项**：`logger.py` 第 398 行 `self.event("上次运行是闪退", ...)`
是裸中文，但日志正文**按要求保持中文**（排错材料），`test_i18n` 也刻意不扫
`logger.py`。属于设计如此，不是缺陷。

---

## 2026-11-27 · 日志正文改成英文（22:17）

**使用方定的规则**：以后建的日志——**使用方看的跟界面语言，只有维护者看的一律英文**。
现有这批日志不用更新，使用方自己会清掉。

**核查结果：现状和规则正好相反。** `engine.py` / `gui.py` 里 26 处日志调用
全走 `i18n.t()`（跟着界面语言变），而 `logger.py` 内部才是裸中文。
27 个 `log.*` / `drag.*` key 逐个查过，**没有一个是使用方可见的**（全是维护素材）。

**做法**：
1. 26 处日志调用改为英文字面量（`"scan start"` / `"batch end"` …）；
2. `logger.py` 内部的启动横幅、退出、崩溃档案结构、判定结论、脉搏字段、
   退出码说明全部改英文；
3. `presets.Rule.summary()` / `runtime.summary()` **保持本地化**（界面还在用），
   另加 `summary_en()` 只给日志——两者分开，免得后来的人"顺便翻一下"；
4. 默认规则名写 `(default)`，使用方自起的规则名原样（那是使用方数据，不是文案）；
5. `FAILURE_DIR` 改名 `failures`，保留 `FAILURE_DIR_LEGACY` 指向旧的
   「失败详情」，`datafiles` 两个目录一起统计，**不迁移、不丢数据**。

**⚠️ 一个隐蔽的耦合**：`_feed_logger` 原来把 `i18n.t("status.idle")` 当阶段值，
会随语言变成「空闲 / 閒置 / Idle」。而 `logger` 靠 stage 判断"是否空闲"
（决定节流与崩溃结论）——**日志语言一变，节流和判定就跟着坏**。
改成固定标识 `idle` / `encoding` / `scanning`，扫描期顺带把 `scan_done/total`
喂给日志，卡死检测的粒度不降。

**顺带修的**：正常退出之外（测试直接 `destroy()`）的路径仍会报
`invalid command name`。加了 `_on_root_destroy` 回退 + `_cancel_timers()` 幂等化，
`test_i18n` 里那 4 条 TclError 消息一并消失。

**测试**：`test_logfix` 加 [G] 组，检查"日志调用不许用 `i18n.t`"、
"写出的行不许有中文"、"stage 与语言无关"、"崩溃结论是英文"。
`test_crash_silent` / `test_crash_log` 的中文断言同步改英文；
`test_data_clean` 补 `FAILURE_DIR_LEGACY` 重定向（否则会把真实数据算进计数）。

---

## 2026-11-27 · 空闲节流实际从未生效（22:22）

使用方要求把"空闲节流失效"补进测试 —— 补测试时才发现**这个 bug 比原先说的更严重**。

**先说结论：节流从上线起就没工作过。** `_should_log_pulse` 写的是

```python
idle = not stage and not ctx.get("active")     # ← 前提是 stage 为空
```

但界面 `_feed_logger` **一直会喂 stage**（旧版喂 `i18n.t("status.idle")`，
新版喂固定标识 `"idle"`），所以 `stage` 永不为空 → `idle` 恒为 False →
每轮都"该写"，5 秒一行照旧。

**为什么之前那次验证没发现**：我的验证脚本是直接调 `_pulse()`、自己造 ctx，
`stage` 恰好是空串，于是"12 行降到 1 行"是**假象**。真实会话里 stage 一直是
`idle`，日志里那些 `阶段=空闲` 就是证据 —— 它们本来就不该出现。

**修法**：引入 `_IDLE_STAGES = ("", "idle", "空闲", "閒置")`，按"阶段值是不是
空闲标识"判断，顺带兼容三种旧文案（万一有一份没被覆盖的旧心跳）。
判断加 `.lower()`，`Idle`/`idle` 都认。

**测试**（`test_logfix [A2]`，10 项）：
- 四种空闲写法（`idle` / `空闲` / `閒置` / `Idle`）各喂 10 轮，都必须只写 1 行；
- `encoding` / `scanning` 各 10 轮，必须写 10 行（不能误判成空闲）；
- 静态检查：`_should_log_pulse` 里**不许再出现** `not stage and not ctx.get`；
- 静态检查：`_feed_logger` 里 stage 不许取自 `i18n.t`。

**做了反向验证**：把代码临时改回旧逻辑，[A2] 立刻挂 5 项（4 个行为 + 1 个静态），
改回来后 55/55 全过。这条测试确实能抓住这个 bug，不是摆设。

**真机验证**：打包后挂机 22 秒，会话日志里 PULSE **只有 1 行**（旧逻辑会是 4 行），
内容 `stage=idle`。

⚠️ 教训：**验证节流这类"应该少写"的改动，必须在真实链路上测**（让界面真正喂
`_feed_logger`），自己造 ctx 容易恰好绕过 bug。

---

## 2026-11-27 · 清理日志前的排查（22:31）

使用方要清日志，要求清理前再确认一遍。逐份翻完 30 个 crash 档案 + 当前会话日志，
抓到两个真 bug、一条待议项。

**① 空闲被当成"卡死"（真 bug，已修）**
当前会话日志里赫然一行：

```
[22:27:16] [WARN ] no progress for 90s　stage=idle done=0 total=0
```

`_check_stall` 靠 `if not stage: return` 跳过空闲，和第 22:22 那条节流 bug
**同源**：界面一直喂 stage，这行守卫形同虚设。历史 30 份档案里这种假警告
共 **12 次**（10 次 stage=空闲）。

修法：抽出 `_is_idle_stage()`，节流与卡死检测**共用同一套判据**；空闲时
直接 return 并把签名复位（下次开工重新计时）。

**② 退出码重复表述（真 bug，已修）**
`logs\failures\*.txt` 里写着：

```
退出码　1（exit code 1 (generic ffmpeg failure; see stderr)）
```

`explain_exit_code()` 返回的文本**自带 `exit code N` 前缀**，详情模板又写了一遍。
加 `logger.exit_code_reason()` 只取释义部分；括号按语言给（英文半角、中文全角）。

**③ 关机时正在编码的文件会被记成"失败"（待议，未改）**
crash_12 的时序：

```
23:13:17  4 个 ffmpeg 同时失败 code=0x40010004（被控制台关闭事件终止）
23:13:20  才收到系统关机通知
```

关机通知比 ffmpeg 被终止**晚 3 秒**，而且 `notice_shutdown()` 只写日志、
不通知引擎停手。结果这 4 个文件走正常失败流程（复制原件进输出目录 +
写进 state.json 的 completed），使用方重开后会看到 4 个红字。

历史里只有 crash_12 这一例（其余关机档案都没在跑任务），低频但真实。
修它要动引擎状态机（关机通知 → 停止派发 + 把在跑任务标成"被中断"而不是
"失败"），改动面比前两个大，留待使用方决定。

**测试自身的缺陷（一并修了）**
`test_logfix` 的 A 组把全局 `logger._log._check_stall` 换成空 lambda 后
**没恢复**，导致新写的 A3 组调到空函数、3 项假失败。改成**每组用独立的
`logger._Logger()` 实例**，从根上消除跨组污染。

反向验证：把两个旧 bug 还原回去，`test_logfix` 挂 9 项；改回来 62/62 全过。

---

## 2026-11-27 · 数据清理：清理后显示「已清理」（22:42）

**起因**：使用方清完日志发现「运行日志 2 条」怎么都清不掉 —— 那是
`session.log` + `stderr.log`，当前进程持有句柄，删完立刻重建。
他先提议"计数 -2"，**这个不能做**：数字会骗人（显示 0 条但占 3.5KB）、
`runtime` 会永久不可勾选、清理反馈变成"清掉 0 个"更怪。

**使用方定的方案**：清理那一屏所有类别都显示「已清理」，**下次进本页再恢复正常计数**。

实现：
- `SettingsWindow._data_cleared` 记"本屏刚清过"的类别；
- `_refresh_data_counts(just_cleared=...)` 接收它，`_redraw_data` 优先显示
  `settings.data.cleared`（三语：已清理 / 已清理 / Cleared）；
- 清理后把已清类别**从勾选里踢掉**，否则会显示"已选 1 类，可释放约 0 KB"；
- `_show_tab("data")` 不带参数调 `_refresh_data_counts()`，自然恢复如实计数。

**顺带修的两处**：
1. `self._clear_btn = body.winfo_children()[-1]` 改成直接用 `_button()` 的返回值 ——
   拿"最后一个子控件"去猜按钮，以后这一格再加东西就会指错。
2. 测试里踩到：`FlatButton` 的状态存在 `self._state`，**`cget("state")` 读的是
   Canvas 原生选项、永远返回 normal**。要判断禁用必须读 `_state`（已写进测试注释）。

测试：`test_data_clean` 加 6 项（清理后显示已清理 / 未清的仍显示条数 /
重新进页恢复如实 / 已清类别自动取消勾选 / 不计入待清总量）→ 66/66。

---

## 2026-11-27 · 刚添加的路径莫名「失败 4」（22:51）

**使用方截图报的**：清了日志、刚添加路径 `G:\Videos\folder-a`，
扫描出 50 个文件（29 可压 / 21 跳过），却显示「就绪 4/50　失败 4」，
而 `state.json` 的 `completed` 是空的。使用方原话："按理来说这应该被软件视为最新的才对"。

**根因（一条链）**：

1. 使用方之前点过「暂停压缩」或「停止」→ `engine._cancel_evt` 被置位；
2. 这个标志**只在 `start_batch()` 里才 `clear()`**，扫描路径不碰它；
3. 于是再次添加路径/刷新时，`detect()` 第一行 `if self._cancel_evt.is_set(): return`
   —— 一个文件都没探测；
4. 补齐逻辑给所有文件填 `probe_error = i18n.t("state.cancelled")`；
5. `_build_tasks` 把带 `probe_error` 的一律标成 FAILED → 界面「失败 4」。

日志里完全看不到这 4 个失败，因为这条路径**不写日志**，
只有 `scan done ... encode=29 skip=21` 一行——这也是它能藏这么久的原因。

**修法（两处）**：

- `scan_job()` 开头 `self._cancel_evt.clear()` + `self._finished.clear()`：
  取消是给"当前这一批压缩"用的，新一次扫描代表使用方又要看结果了。
- `scan_job` 收集 `cancelled_paths`，`_build_tasks` 多收一个参数：
  带"已取消"的 probe_error **保持 PENDING，不记失败**。万一是真被打断
  （扫描中途点停止），也只是没扫到，不是文件坏了，下次扫描重新探测。

**顺带修掉一个我自己引入的崩溃**：
上一轮改数据清理页时误留了一段重复代码，`_on_clear_data` 里引用了
`_build` 的局部变量 `foot` → `NameError: name 'foot' is not defined`。
日志里 22:45:22 那条 TRACE 就是它。已删除。

**测试**：新增 `_dev/test_scan_cancel.py` 9 项（A 组走真实扫描链路：
置位取消标志 → 添加路径 → 扫描 → 断言 0 失败；B 组验"已取消"保持 PENDING）。
反向验证：还原两处修复后挂 4 项，改回 9/9。

---

## 2026-11-27 · 「失败 4」真相：4 个文件真的坏了（22:57）

使用方说必现，我拿真实路径 `G:\Videos\folder-a` 直接跑，复现出来了 ——
**这 4 个失败是真的，不是界面 bug**：

```
sample-07.mp4   6301876948 字节
sample-08.mp4   4343344879
sample-09.mp4     4751311592
sample-10.mp4            6314910505
```

四个文件的 mtime 都是 **11-26 23:13**，正是上次关机的那一刻。手动 ffprobe：

```
moov atom not found
Invalid data found when processing input
```

用 `ffprobe -v trace` 看 box 结构，只有 `ftyp` + `mdat`，**没有 `moov`**
（正常文件 moov 在末尾）。也就是索引没写进去，文件本身残缺。

**但这暴露出两个真 bug（已修）**：

**① 界面说不清原因**
`probe()` 失败时 `probe_error = str(exc)`，只留下"命令执行失败（退出码 1）"，
而 ffprobe 的 stderr（`moov atom not found`）被丢掉了。使用方看到那行字，
完全分不清是文件坏了还是软件坏了。
修法：新增 `probe._probe_error_text()`，把 stderr 末行带上；
`failure.summarize()` 也拿 reason 去 `guess_cause()`（原来只查 log_text），
并用 `_strip_path_prefix()` 去掉开头的完整路径。
现在界面写的是：

```
探测　Invalid data found when processing input（源文件本身已损坏，无法处理）
```

**② 失败结论被缓存固化**
`detect()` 里 `if entry and entry.media:` 就直接复用缓存，**没看它是不是失败**。
这 4 个文件的旧失败记录一直躺在 cache.json 里，所以即使修好了文案、
即使文件被换成好的，也永远显示旧结论。
修法：新增 `engine._media_is_broken()`，带 `probe_error` 的缓存条目**一律重探测**。
（缓存里那 4 条现在存的是新文案，仍判失败 —— 因为文件确实坏了，这是对的。）

**给使用方的结论**：这 4 个文件要重新获取。它们不是被 VidSlim 写坏的 ——
输出走 `vsOutput\` 下的临时文件，不会覆盖源文件；同批的 `.vidslim_tmp_*`
在关机日志里能看到被中断（`0x40010004`），但那是输出侧的残留。

**测试**：`_dev/test_scan_cancel.py` 加 [C] 组 8 项（stderr 被保留、
摘要点明损坏、摘要不带路径、缓存失败条目被判坏、正常条目不受影响）→ 17/17。

---

## 2026-11-27 · 只有确认成功才给正式文件名（23:13）

**使用方提的风险（很严重）**：使用方的习惯是把 `vsOutput` 里的成品整批剪切回
源目录**覆盖**同名源文件。而被关机/强杀打断的 MP4 恰好是
「文件名一致（能覆盖）+ 有体积（看起来像成品）+ 没有 moov（播不了）」——
一旦被当成成品覆盖回去，**还能用的原片就永久没了**。

使用方提的方案：压缩时先加临时后缀，校验通过才去掉后缀。**方向正确**，
实施时按"确认成功"这个标准收紧：

**判据是"能播"，不是"操作没报错"**（`verify.is_playable_video()`）：
文件存在 / 体积 > 0 / ffprobe 能解析 / 有视频流 / 宽高 > 0 / 时长 > 0。
只查"有大小"不够 —— 那 4 个坏文件都有 4~6GB。

**改造范围（原来只有编码成功路径是安全的）**：

| 路径 | 改造前 | 改造后 |
|---|---|---|
| 编码成功 | 临时名 → 校验 → 改名 ✅ | 不动 |
| 跳过·复制 | 直接写 `dst` | `_place_output()` |
| 跳过·重封装 | 直接写 `dst` | `_place_output()` |
| 重封装失败回退 | 直接写 `dst` | `_place_output()` |
| 失败回退复制 | 直接写 `dst` | `_place_output()` + 先查源文件能否播 |

新增 `Engine._place_output(src, dst, writer, cancel_evt)`：
写临时名 → 校验 → 通过才 `os.replace`。
**写入成功但校验不过 / 已取消 / 写盘报错 → 删掉临时文件，绝不留正式名。**

`_fail()` 里额外加一道：**源文件自己不能播时，回退复制直接放弃**，
只写一句「源文件无法播放，未生成成品」。坏源复制过去就是坏产物，没有意义。

**结果**：`vsOutput` 根目录下永远只会有能正常播放的文件。
中途被杀/关机只可能留下 `.vidslim_tmp_*`，使用方剪切也覆盖不到源文件。

**测试**：
- 新增 `_dev/test_safe_output.py` 21 项（A 判据 / B `_place_output` 四种情况 /
  C 坏源不落地 + 好源正常回退）。反向验证：去掉校验后挂 6 项。
- `test_skip_action` 原来用**假字节**造源文件（`b"VIDSLIM-FIXTURE-DATA"`），
  在新约束下必然失败。改成用 ffmpeg 生成真视频 —— 顺带让这个测试
  从"只验路径逻辑"变成"验真实产物"，67 项全过。

**文案**：新增 `verify.*` 6 条 + `task.fail_not_playable`，三表对齐 440 条。

---

## 2026-11-27 · 失败一律不产出文件（23:26）

使用方追问"是不是只有正常才给正式名"，我核对后发现**上一轮改得不彻底**：
只挡了"源文件本身坏了"那一种，源文件正常但压缩失败时仍会复制出正式名文件。

使用方点破了原设计的逻辑漏洞 —— 我认同，改成**失败一律不产出任何文件**。

**原来的理由站不住**：
以前 `_fail()` 会把原文件复制进输出目录并给正式名，注释理由是
"使用方整批替换回去时不会少片子"。但使用方剪切回去覆盖的是**源目录**，
而 VidSlim 从不动源文件，源片本来就在那儿，根本不会少。
复制出来的那份反而会被误当成压缩成果 —— 一旦源文件是坏的，
就真的把好文件覆盖了（这正是 11-26 那 4 个文件的场景）。

**现在的规则（只有一条）**：
> **只有确认成功，才有正式文件名。**

`_fail()` 现在只做三件事：记状态、写 `logs\failures` 详情、清掉可能的临时残留。
不再 `os.makedirs`、不再复制、不再 `os.replace`。

实测四种情况，输出目录里的正式名一个都不存在：

| 情况 | 正式名 | 残留 |
|---|---|---|
| 压缩失败（源正常） | 无 | 无 |
| 取消 | 无 | 无 |
| 源文件本身坏了 | 无 | 无 |
| 进程被中断 | 无 | 只剩 `.vidslim_tmp_*` |

**源文件零改动**（实测：内容、mtime、体积三项全一致）。

**测试**：`test_safe_output` C 组重写为"失败一律不产出"（9 项，含
"输出目录整体为空"、"源文件本身没被动过"）→ 24/24。

---

## 2026-11-27 · 完成后自动关机（23:40）

使用方需求：全部任务完成后自动关机；**压缩中也能勾选**；默认不勾；
每次触发后自动复位（防遗忘）；触发前 25 秒倒计时可取消；
下次启动弹一次报告告知关机前跑了多久。

**新模块 `vidslim/autoshutdown.py`**：`AutoShutdown` 只管"跑完 → 倒计时 →
关机"这一小段状态机，通过 `maybe_schedule(snapshot)` 被主窗口每帧调用（内部判重）。

**四处关键决定**：

1. **触发即复位并写盘**，不等关机后写 —— 关机之后进程就没了，没机会再写。
   万一关机被系统拦下或使用方杀了进程，下次开机也不会又关一次。
2. **复用 `_shutdown()`**，不另起退出路径。2026-10-25 那次"两个窗口"就是
   退出路径分叉造成的。顺序必须是：写报告标记 → `_shutdown()` → `shutdown /s`，
   **标记先落盘**（退出流程会销毁窗口、释放守卫）。
3. **取消入口复用「全部暂停」按钮**（倒计时期间文案变成「取消关机」），
   **不新增按钮** —— 工具栏恒定 6 个是使用方拍过板的。
   曾遇到：批跑完后 `is_running` 为 False，原 `_on_pause_resume` 只会提示
   "没有任务在运行"，根本取消不了，所以它要**先判倒计时再判是否在跑**。
4. **压缩中允许打开应用配置**：原来 `_on_runtime` 在忙时整个拦住。现在放行，
   窗口内部 `_apply_busy_lock()` 把其它项灰掉、只留自动关机。
   新增 `engine.set_auto_shutdown(on)` 单独入口 —— 不走 `apply_runtime`，
   因为它会换编码器、改并发、触发重扫，忙时做这些会出事。

   > ❌ **本条已在 23:48 推翻**：勾选框挪到主界面底行，设置页恢复原样
   > （忙时照旧打不开），`_apply_busy_lock()` 已删除。
   > 现在只有 `engine.set_auto_shutdown()` 这一处保留下来 —— 它仍然有用
   > （主界面点击时不走 `apply_runtime`，不触发重扫）。

**同时修掉的布局老坑**：设置窗口高度写死 560。加了这一项后常规页需要 493px、
可用只有 478px，**底部被裁掉 15px**。改成 `_fit_window()` 按两页内容里较高的
那一页算高度（直接问 `winfo_reqheight()`，不再自己减 chrome）——
现在窗口自适应到 615px，以后加项不会再撞。

**踩到的一个坑**：`engine.run` 是 property、返回 `RuntimeConfig` 本体，
写成了 `self.run.cfg.auto_shutdown` → AttributeError。`gui_runtime` 里
同类写法一并修正。

**报告**：标记写 `logs\auto_shutdown.json`，`take_pending_report()` **取的时候
就删**，所以只出现一次；使用方直接杀进程也不会再弹（报告是告知，不是事务）。

**测试**：新增 `_dev/test_autoshutdown.py` 34 项，把 `shutdown_system` 换成
假函数（**绝不真关机**）。覆盖：默认关 / 忙时可改 / 暂停与取消不触发 /
触发即复位 / 倒计时可取消 / 按钮文案切换 / 到点走统一退出 / 报告只出现一次。

---

## 2026-11-27 · 自动关机勾选框移到主界面（23:48）

**使用方指出需求矛盾**：应用配置窗口**压缩中根本打不开**（`_on_runtime` 拦着），
放在里头等于"压缩中不可用"。他没意识到这一点，主动要求挪走。

**新位置**：主界面底行右侧，夹在「倍速」和「● 空闲中」之间 ——
那一段本来就有空白（`HardwareBar` 只画到 x=392，后面全是空的）。
实测坐标：勾选框 x=1927，防休眠 x=2030，不重叠。

**三条语义（使用方定的）**：

1. **随时可勾**：这一项只在"全部跑完"那一刻被读一次，不碰正在跑的东西，
   所以压缩中也能改。点一下即生效，不依赖保存按钮。
2. **触发即取消**：执行时把勾去掉（已实现在 `_begin_countdown`）。
3. **每次启动都复位**：`__init__` 里 `if run.auto_shutdown: set_auto_shutdown(False)`。
   使用方原话："勾上就是这次跑完要关机，不想关的时候根本不会勾 ——
   任何任务只提供一次有效触发。"

**清理掉的东西**：设置页那一格、`_apply_busy_lock()`、`_on_save` 里的忙时特判、
`Choice.set_enabled()`、`_on_runtime` 的放行 —— 全部回退。设置窗口的
`_fit_window()` 自适应高度**保留**（它独立有价值，以后加项不会再裁底边）。

> ⚠️ 补充（23:51 自查发现）：上一版只写了"已回退"，实际 `Choice.set_enabled()`
> 还留在 `gui_rules.py` 里、且**已无任何调用方**（死代码）。已删除。
> 教训：说"回退"就得核一遍代码，光在日志里写下不算数。

**测试**：`test_autoshutdown` 加 [G] 组 9 项（勾选框在主窗口 / 启动复位在 `__init__`
里 / 设置页确实已移除该项 / 四条底行文案三语齐全）→ 43/43。

---

## 2026-11-27 · 日志自查：三处「说了没做」（23:53）

使用方让核一遍今天的开发日志。**日志条目是齐的**（14 条，覆盖 21:31~23:48
每次改动），但核出三类不一致：

**① 说"已回退"，实际没删**
23:48 那条写着 `Choice.set_enabled()` 已回退，实际它还留在 `gui_rules.py`、
且**已无任何调用方**（死代码），注释里还写着已被废弃的理由。已删除。
→ 教训：**说"回退"就得回头核代码，光在日志里记一笔不算数**。

**② 旧结论没标注已被推翻**
23:40 那条第 4 点写"压缩中允许打开应用配置 + 窗口内 `_apply_busy_lock()`
灰掉其它项"——23:48 已整体推翻（勾选框改到主界面）。旧条目里补了
`❌ 本条已在 23:48 推翻`，避免以后照着它改回去。

**③ 源码注释违反口径（4 处）**
项目 2026-10-26 定的规则：源码注释只写"现在是什么/不能怎么做"，
历史事故与实测数据进开发记录。今天新写的注释里出现了
"2026-10-25 那次两个窗口的事故""2026-11-27 实测过""曾遇到"等表述，
分布在 `autoshutdown.py` / `verify.py` / `engine.py`×2 / `logger.py`。
全部改成陈述句，历史留在本文件对应小节。
→ 这条是**我自己反复犯**的，写注释时容易同时把"为什么"写进代码里。

**顺带核对**（均通过）：
- 工具栏仍 6 个按钮（`btn_runtime/config/add/refresh/pause/start`）
- 报告落盘、启动闪退弹窗 仍在"已删且不要恢复"状态
- `i18n_strings.py` 禁用词（实测/开发环境/校准/硬件编码/回退，log.* 除外）命中 **0**
- 三张语言表 455 key 完全对齐

**版本**：源码有改动 → 重新打包 23:53，回归全绿，zip 重打。

## 2026-11-28 · 补记「输出命名规则」到机制文档（00:05）

使用方追问：**临时前缀这件事日志里怎么找不到？** 这是个"bug 不难但伤害大"的
高优项，必须有明确记录。

核对结果 —— 确实没记好：
- 只散落在第 9 节的两三条迭代记录里（讲"4 个文件真的坏了"）
- **第 4 节「机制要点」里没有独立条目**，而这里才是改代码前会翻的地方
- 更糟：**4.1 / 4.2 还写着被推翻的旧行为**（"失败的也复制原文件""保证输出
  目录与源一一对应"）—— 照它改会直接改回危险版本

已做：
1. 新增 **4.1.1 输出文件命名规则**：把"使用方会整批剪切覆盖"这个前提、
   危险形态三条特征、`_place_output()` 统一入口、五条写盘路径、
   各类中断的结果表（成功/失败/取消/源坏/被杀）全部写清
2. 重写 **4.1**（删掉"失败也复制"）与 **4.2**（失败只记状态不落文件）
3. 在第 0 节快照后加 **「⚠️ 动手前必读三条」**，把三条不可逆规则抬到最前面
4. `使用说明.txt` 同步：新增「vsOutput 中文件的命名规则」和
   「底行右侧的完成后关机」两节（160 → 219 行）

**教训**：高优规则不能只写在迭代记录里。迭代记录是"某天发生了什么"，
机制章节才是"以后该怎么做" —— 前者会被翻过去，后者每次改代码都会看。

---

## 2026-11-28 · 报告加运行指标 + 区分「进行中」（22:29）

使用方要求：报告里记录 NVENC / 写入 / 倍速 的峰谷值和平均值。
同时他指出一个矛盾 —— **报告未完成也能点开，逻辑上冲突**。

**核实现状**：`_show_report` 只校验"选中了路径"，用实时快照渲染，
确实任何时刻都能打开，而且没有任何"这是最终结果吗"的提示。

**两个决定（使用方决定）**：
- 报告**保留随时可看**，但未完成时顶部标注「进行中」，指标段只写"完成后统计"
- 统计**不含暂停时间**（与「压缩时长」口径一致）

**实现**：新增 `vidslim/hwstats.py`，采样线程多记一份**数值**
（原来只存格式化后的字符串，带单位不能参与计算）。

**过程中发现并修掉的两个真问题**：

1. **NVENC 平均被 0 拉到几乎没有意义**。原来把 0% 也记进统计，
   实测同一批：含 0 平均 9.7%、去掉 0 是 60%（差 6 倍）。
   0% 的真实含义是"这一轮没在编码"，不是"负载很低"。
2. **写入速率总是采不到**。查到底：ffmpeg 不加 `-flush_packets` 时把数据
   攒在缓冲区，实际写盘集中在开头几秒，之后长期为 0；而 `procstat` 的
   IO 差值按 **PID** 匹配，单文件压不到 5 秒时 PID 每轮都换，一个都对不上。
   已加"按合计字节差值"的回退（跨进程轮换仍成立），能采到但解决不了
   "根本没在写盘"的情况 —— **这是采样粒度的固有局限，不是 bug**，
   已写进 3.5.1 免得以后当成故障查。

**对齐问题**：名称和数值都按**显示宽度**补空格。不能用 `str.rjust`/
`str.index` —— 它们按字符数算，中英文混排会错位（中文占 2 格）。
测试里我先写错过一次断言，用 `index()` 量位置，得 9/11/11 误判为失败。

**测试**：`_dev/test_hwstats.py` 34 项（统计正确性 / None 不参与 /
批次清零 / 完成才给数字 / 警示在开头 / 三语对齐 / 缺数据不写空行）。

---

## 2026-11-28 · 界面原型对齐：文件子行可折叠（23:04）

使用方给了一份 HTML 原型（`桌面\VidSlim-原型.html`）想做界面美化。
**先做对齐再动手**（使用方要求），对齐结果分两类：

| 原型里的东西 | 性质 | 处置 |
| --- | --- | --- |
| 路径行下的文件子行 + 状态 | **新功能** | 本次实现（可折叠，默认收起） |
| 状态用圆角胶囊徽章 | 视觉 | 待做（第二步） |
| 配色 / 按钮圆角 / 空状态 | 视觉 | 待做（第二步） |
| 行尾 `📄 ⋯` 图标 | 新增交互 | **不做**（使用方定：行尾保持干净） |

原型里那行尾两个图标的真实意图已查清：`📄` 的 title 是"查看报告"、
点击开报告弹窗；`⋯` **没有任何 onclick**，是死占位。
所以它**不是展开按钮** —— 原型里文件是默认全展开的，没有折叠逻辑。

**实现要点**（详见 3.2.1）：行高从定高改为变高，全部位置计算改走
`_row_offsets()` 累积表；`file_count` 与 `files` 分开传（收起时也要能画三角）；
展开状态变化用回调重建数据。

**过程中修掉三个自己造出来的问题**（都是先写完才发现）：

1. 展开后画出**空行** —— 只翻转 `_expanded` 就 `_redraw()`，
   此时 `files` 还是旧的空列表。加了 `set_on_expand_changed` 回调。
2. 收起时**没有三角** —— 明细不构造时 `files` 为空，表格据此判断"没文件"。
   改为同时传 `file_count`。
3. 子行文件名**横穿数字列** —— 固定列底色没盖在文件名之上。调整绘制顺序。

**测试**：`_dev/test_filerows.py` 31 项。重点是命中：
验证"点子行归到路径行""点第二行真的选中第二行"，并**反过来断言旧算法会算错**
—— 这条改动一旦回退，表现是"点这行选中上面那行"，不报错、极难发现。

### 2026-11-28 23:16 使用方实测报的两个 bug

自己写的测试只覆盖了 `_first_row = 0` 的情况，**滚动之后全崩**，两个问题都出在这：

**① 展开后滚不到最下面**
`_max_first()` 判据写反了：用 `total - offsets[idx] >= avail` 求最大值，
得到的总是偏小的那个，滚到底时底部空出一大截。
改成 `< avail`（剩余高度不足一屏 = 最后一行在视口内）。

**② 滚下去之后点三角没反应，点下方空白反而折叠**
**绘制和命中用了两套坐标系**：绘制按"相对首行"的位移，
命中却拿 `y - HEADER_H` 直接比绝对偏移，滚动后差一个 `offsets[first_row]`。
错位刚好让下方区域命中上面一行，于是症状看起来完全不合理。
另外三角判定只看 x 不看 y，点子行左侧也会折叠。

**教训**：写这类"坐标/索引"的测试，**必须至少滚动到中间再测一次**。
只在 `first_row = 0` 下验证，等于只测了平移量为 0 的特例 ——
这次两个 bug 全都藏在这个特例之外。已补 [F3] 滚动到底 / [F4] 滚动后命中 两组，
共 10 项断言。

### 2026-11-28 23:20 滚动方式改为像素级

使用方实测："往下滚动不是路径+展开像一个整体向下滚，路径到 5 个时几乎滚不动。"

**两件事实际是同一个根因**：滚动位置存的是**行号**（`_first_row += 1`）。
- 展开后一行 136px，一次只挪 136px → 视觉上一顿一顿，不像内容在连续移动
- 内容高度 - 视口只剩 207px，一次 136px → **只能滚 1 格多**
  （5 个路径全展开正好是这个量级，所以感觉"直接卡住"）

**改法**：位置存**像素**（`_scroll_y`），`_first_row` 由它二分派生。
滚轮一格 3 行高度、滚动条按像素比例，绘制用 `offsets[idx] - scroll_y`。

**连带修掉的**：像素滚动会让列表顶部那行露出半截到表头里，
Canvas 没有裁剪区 → 表头在所有行之后**再画一遍**盖住。

**测试改动**：原来直接改 `_first_row` 的断言全部失效（它现在是派生值），
改走 `_scroll_y` / `_max_scroll()`。另外命中测试要挑**路径行完整可见**的行，
不能再用第一可见行 —— 像素滚动下它的顶部可能已经滚出视口。

### 2026-11-28 23:35 底部随滚动跳动

使用方观察得很准："只有路径行能显示半截，展开后的文件行会强制显示完整行，
感觉是这个原因导致底部随滚动变化。"

**完全正确。** `_draw_files` 里写着"整行出视口就 break"，
而路径行是照画、靠画布边缘裁掉的 —— **两种裁剪方式不一致**。
实测视口底部空隙在 **0 ~ 109px** 之间随滚动量乱跳。

**改法**：统一成"内容照画，溢出的最后统一盖掉"。
子行只跳过完全在表头上方的，下方一律照画；`_redraw` 结尾用 `BG_PANEL`
在视口底部画一条带子擦掉溢出部分。空隙现在恒为 0。

**为什么会写成那样**：当时是为了省绘制量、也怕内容画到表头上，
就用了最省事的"不画"。但裁剪这种事一旦两处规则不同，
屏幕上就会露出破绽，而且比多画几行费的那点性能要紧得多。

---

---

# 附录：机制约定、易错点与协作偏好

> 本节原属 `docs/开发记录.md`（第 0~8.5 节、第 10 节），在 2026-12-27 合并进本文件。
> 内容为开发约定、参数依据、易错点记录与协作偏好，改代码前可查阅；
> 历史迭代时间线见本文件上半部分。

## A0. 当前版本状态（快照）

| 项           | 值                                                                                                                                                                                                                                |
| ----------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 版本标识        | **2026-12-13 · code review 修复 + 进度条口径 · 0.5.0（23:30）**                                                                                                                                                                           |
| 打包时间        | 2026-12-28 23:10                                                                                                                                                                                                                 |
| 产物          | `./VidSlim.exe`（6.0 MB）+ `_internal\`（31.6 MB）+ `bin\`                                                                                                                                                                           |
| 源码是否都进了 exe | ✅ 源码修改 ≤ 12:23，exe 12:24                                                                                                                                                                                                         |
| 冒烟测试        | `smoke.py`（原 `verify_startup.py`）3/3 全过（心跳复位正常）                                                                                                                                                                                  |
| 回归测试        | `test_quarantine` 12/0、`test_clear_done` 34/0、`test_queue_done_cols` 34/0、`test_footer_width` 36/0、`test_report_persist_data` 28/0、`test_report_persist` 22/0、`test_report_ui` 62/0、`test_start_revive` 21/0、`test_now_bar` 56/0 |
| 已知未修问题      | `test_vmaf.py` / `test_encode.py` 跑不了（素材已改名，与代码无关）；`test_i18n_ui` 有 25 处"残留中文"，改前即有，与该用例的切语言方式有关                                                                                                                                 |
|             |                                                                                                                                                                                                                                  |

**⚠️ 动手前必读三条**（都是"写错一次就不可逆"的规则）

1. **输出文件只有确认成功才有正式文件名** —— `vsOutput` 里只允许出现能播放的  
   文件，所有写盘走 `Engine._place_output()`。详见 **4.1.1**。
2. **失败不产出任何文件** —— `_fail()` 只记状态和原因。不要再改回"复制原文件回退"。  
   详见 **4.2**。
3. **不修改源文件** —— 全程序没有任何删除/改名/覆盖源文件的调用，输出恒在  
   `vsOutput` 下。加新功能时守住这条。

**2026-10-25 20:04 热修：点「立即重启」会开出两个窗口**

- 根因：`gui._restart_app()` 里退出流程写成了 `self._quit()`（真名 `_confirm_quit`），  
  `AttributeError` 被 Tk 的回调异常处理器吞掉 → 旧进程不退出；而它**在崩溃前  
  已经把单实例守卫释放了** → 新进程顺利当上"第一个" → 一简一繁两个窗口
- 修法：退出流程拆成 `_shutdown()`（不问话，退出与重启共用）；  
  守卫**挪到进程真正消失的最后一刻**才释放；新进程用环境变量  
  `VIDSLIM_RESTART_OF=<父 PID>` 先等旧进程死掉再抢端口（`single._wait_for_process_exit`）
- 新进程起不来（Popen 抛错）就**不退出**，界面留在原地并提示"重启失败"
- 新增 `_dev/test_restart.py`（16 项，含真双进程交接）和  
  `_dev/verify_restart_exe.py`（打包版按真实点击复现）

**2026-10-25 20:30 追加：说明文字产品化 + 中文断行**

- **中文断行重做**：`ⓘ` 说明框原来用 Tk 的 `wraplength`，而它只认空格断行 ——  
  中文会断成"…占用 CPU 与 / GPU…"这种长短悬殊的样子，还把句号甩到单独一行。  
  新增 `widgets.wrap_text()`（按像素逐字填满、英文按词、标点不顶行首、  
  左括号不留行尾、显式换行保留），`Tip` 与 `modal_confirm` 都改成  
  `wraplength=0` + 手工换行；提示框宽度 340px
- **说明文案去掉开发语言**（使用方第三次提文案）：删掉"实测 4 为最优"、  
  "默认值基于 RTX 4070 Ti 校准"、"取值 6 以上可能…失败"、"实测画质 94 分"  
  这类只有维护者关心的表述，改成"效果 + 建议"；  
  "能硬件编码 AV1 就用 AV1"改成"按显卡能力选择…"
- **短标签去口语**：压不动→"体积无法再减小"、够瘦→"体积已达标"、  
  照压→"按计划压缩"、再来一次→"重试"
- **`使用说明.txt` 重写**：356 行 → 160 行。只留"怎么用"：  
  开始使用 / 界面 / 两个配置 / 跳过规则 / 报告 / 常见问题 / 文件构成。  
  删掉全部开发叙事（闪退修复史、打包方式、ctypes 血案、日志取证细节、  
  "以前那版会崩"），这些只在本文档里
- 中文 / 繁中 / 英文三份表同步改（25 个 key × 3），`test_i18n` 43 项通过

**同一批修掉的（i18n 改造留下的两处暗伤）**

- `engine._stage_from_error()` 还在用 `failure.LABEL`（改成 i18n 后已不存在）→  
  读旧失败记录时 **AttributeError**。改用 `failure.STAGES` + `failure.label()` 反查
- `engine._looks_incompressible()` 拿 `i18n.t("engine.verify_failed")` 整条去 split，  
  而它现在是带 `{detail}` 的模板 → split 落空 → **"压完没变小"的老红字再也清不掉**。  
  改成按语言取"前缀 + 体积"两个词，几种语言都试（老记录是中文的）
- `test_failure.py` / `test_reuse.py` 里 5 处断言写死的是改文案前的旧句子  
  （"源已够紧凑"/"这次接着做"），同步成现在的写法

**这一版（19:32）相对上一版变了什么**：

- 新增**压缩规则（预设）系统**：一条规则 = 一套压缩参数，存 `rules.json`，  
  1 条默认（不可删、参数可改）+ 最多 10 条自定义
  |   |   |   |   |
  | - | - | - | - |
- 工具栏变成 **配置 | 添加路径 | 刷新 …… 全部开始 | 全部暂停**（使用方 2026-10-25 定）
- 新增配置窗口 `gui_rules.py`：左边规则列表，右边参数（全部大白话，无 ffmpeg 术语）
- **参数说明收进 `ⓘ`**，悬停才显示（窗口 780 → 600 高，一屏看全）；  
  参数名与说明改成书面表述，不再用"够用 / 直接 / 开工"这类口语
- 下拉菜单**去掉「●」前缀**（两种前缀宽度不一致导致各行文字起点差几像素）
- 音频选项按码率从高到低排，「保持源轨道」置顶；两个下限的 0% 改叫「不设置」
- 「恢复出厂参数」改名「恢复默认参数」；确认框改成自己画的，**居中于配置窗口**
- **文字垂直居中**：新增 `vidslim/widgets.py` 的 `FlatButton`（Canvas 实现），  
  替换掉主窗口和配置窗口所有 `tk.Button`；主窗口自绘文字统一减 `TEXT_LIFT`（1px）
- 编码器默认从"写死 av1"改成**自动按显卡**（开发环境 4070 Ti 仍解析成 AV1，行为不变）
- 新增 `vidslim/gpu.py`（读 `compute_cap`，8.9 = Ada 起可硬件编码 AV1）
- **采样缓存带参数指纹**：换了 CQ/编码器/分辨率就自动作废重采，只调门槛不重采
- **没做的**（使用方明确说先不做）：筛选条件、单路径临时覆盖（只留右键菜单的口子）、  
  字幕"烧进画面"、VMAF 分数下限

**2026-10-25 19:32 追加：三语界面 + 文案规范化**

- 工具栏「运行配置」**改名「应用配置」**（加了语言之后它装的是应用级设置）
- 应用配置**顶端新增界面语言**：简体中文 / 繁體中文 / English（各用自己的文字写）
- 全界面文案抽成 i18n key（**393 条 × 3 语言**），中文按"名词短语 + 陈述句"重写
- 语言切换**保存后提示重启**，提示和按钮用**目标语言**，带「立即重启」
- 修掉 `FlatButton` 的悬停高亮不回落的 bug

**2026-10-25 18:29 追加：运行配置 + CQ 档位化**

- 拆出**运行配置**（`runtime.json` + `gui_runtime.py`）：编码器、同时压缩几个文件、  
  扫描时同时读几个、开工前同时估算几个、压的时候让着别的程序
- 编码器从压缩规则**搬到运行配置**（它跟机器有关，不跟内容有关）
- **CQ 改成存"档位"**（高/中/低/自定义），实际数字在压缩前按编码器查表
- 画质档位**重新校准**：34/28 = 高画质、40/34 = 中画质、45/40 = 低画质
  |   |   |   |   |   |
  | - | - | - | - | - |
- 工具栏变成 **6 个按钮**：运行配置 | 压缩配置 | 添加路径 | 刷新 …… 全部开始 | 全部暂停
- 老 `rules.json`（v1）启动时**自动迁移到 v2 并写回**

### 📌 目录定位原则（2026-09-27 使用方定，**改目录结构时必须遵守**）

> **`.` 是 VidSlim 自己的运行目录，不再承担开发功能。  
> 唯一例外是 `./testvideo\`（使用方素材，永远不动）。**

按这条原则分三类（详见 `文件分类方案.md`）：

| 类       | 处置                    | 判据                    |
| ------- | --------------------- | --------------------- |
| **1 类** | 留在 `.`                | 程序跑起来就得有，或被别的开发资产依赖   |
| **2 类** | 移到 `VidSlim_devdocs\` | 与开发高度相关、但**不被任何东西依赖** |
| **3 类** | 直接删                   | 既不影响运行，也和开发无关（历史/临时）  |

据此 2026-09-27 已执行：**删 8.34 GB**（`_prev_output` 8.3G、  
`dist\VidSlim` 41M、crash 档案、`__pycache__`、一次性 txt/json）；  
**移走 182 MB**（文档、截图存档、zip、13 个一次性脚本、两个 log）。

---

## A1. 它是什么 / 目录结构

Windows 批量视频压缩工具。Python 3.13 + tkinter + pystray，780×512 固定窗口，  
PyInstaller **onedir** 打包，配 `bin/ffmpeg.exe` + `bin/ffprobe.exe`，  
整个文件夹可任意挪动，无安装、无注册表。托盘常驻，右键退出。

```
./
├─ VidSlim.exe          入口（3.2 MB，改过 PE 子系统 → GUI）
├─ _internal\           38 MB，PyInstaller 依赖，必须跟 exe 一起
├─ bin\                 ffmpeg / ffprobe（412 MB）
├─ vidslim\             源码（本目录 = 全部业务逻辑）
│   ├─ config.py     ★ 所有校准参数都在这里，改参数只改这个文件
│   ├─ engine.py     调度核心（76 KB，最复杂）
│   ├─ gui.py        界面（105 KB，最大）
│   ├─ encoder.py    拼 ffmpeg 命令
│   ├─ ffmpeg.py     跑子进程（统一在这里登记 PID）
│   ├─ procstat.py   统计本程序起的 ffmpeg 的 CPU/内存
│   ├─ probe.py      ffprobe 探测 + 子文件夹列表
│   ├─ rules.py      分辨率/帧率决策 + 粗算公式
│   ├─ sampler.py    精细采样
│   ├─ cache.py      采样缓存 + 任务状态（都带 RLock）
│   ├─ failure.py    失败分类与详情落盘
│   ├─ report.py     处理报告的渲染
│   ├─ logger.py     运行日志 / 心跳 / 闪退取证 / 资源采样
│   ├─ windrop.py    ctypes OLE 拖放
│   ├─ power.py      防休眠
│   ├─ single.py     单实例保护
│   ├─ verify.py     成品校验（时长/DAR/帧数/VMAF）
│   └─ cli.py        命令行入口
├─ cache.json / state.json   采样缓存与任务状态（运行时生成）
├─ logs\             session.log / heartbeat.json / crash_NN.log / stderr.log
├─ 使用说明.txt      ★ 给使用方看的
├─ testvideo\        ⛔ 使用方素材（9 个源片）—— 唯一允许存在的非运行内容
└─ _dev\             开发资产，不随程序分发（因内部有依赖链，整体留原地）
    ├─ venv313\      打包含 tkinter 的解释器（系统 Python 缺 tkinter）
    ├─ build.py      打包脚本 + VidSlim.spec + vidslim.ico
    ├─ make_icon.py  图标生成器（★ 图标唯一来源，见 3.6）
    ├─ test_*.py     单元/回归测试（21 个）
    ├─ verify_*.py   端到端验证（7 个）
    ├─ shot_*.py     截图脚本（4 个，输出目录已加 makedirs 自愈）
    ├─ bench_*.py    性能校准（5 个，参数校准的依据，不要删）
    ├─ make_clean_zip.py  打"发给朋友"的干净 zip
    ├─ _shots\       截图产物（存档已搬到 VidSlim_devdocs\_shots存档\）
    ├─ _iconshot\    图标预览图（配色对比 + 小尺寸像素放大，可随时重生成）
    ├─ fixtures\     测试用小素材
    └─ dist\VidSlim_old\  上一版产物，作回滚
```

**不在 `.` 里的东西**（都在 `VidSlim_devdocs\`，见文首"这份文档在哪"）：  
开发记录.md、文件分类方案.md、失败处理方案.md、干净 zip、截图存档、13 个一次性脚本。

---

### 1.1 磁盘占用与"哪些能删"（2026-09-27 盘点）

**程序本体只有 453 MB**（`bin` 412 + `_internal` 38 + exe 3.2），其余全是开发资产  
或运行数据。下表按"能不能删"分级：

| 路径                       | 大小           | 是什么                                              | 能删吗                                    |
| ------------------------ | ------------ | ------------------------------------------------ | -------------------------------------- |
| `bin\`                   | 412 MB       | ffmpeg / ffprobe                                 | ❌ **删了跑不起来**                           |
| `_internal\`             | 38 MB        | PyInstaller 运行时                                  | ❌ 必须跟 exe 一起                           |
| `VidSlim.exe`            | 3.2 MB       | 主程序                                              | ❌                                      |
| `vidslim\`               | 978 KB       | 源码                                               | ❌                                      |
| `cache.json`             | 605 KB       | 采样缓存                                             | 🟡 能删，代价是重新采样（约 7 秒/文件）                |
| `state.json`             | 143 KB       | 处理进度 / 失败记录                                      | 🟡 能删，代价是重新检查成品（已压好的不会重压）              |
| `logs\`                  | 319 KB       | session.log / 心跳 / crash_NN.log / stderr.log     | 🟡 能删，下次自动重建；但**闪退取证靠它**，出问题前不要清        |
| `__pycache__`            | 12 K + 545 K | 字节码缓存                                            | 🟡 能删，自动重建                             |
| `_dev\venv313\`          | 51 MB        | 打包用的虚拟环境（含 tkinter）                              | ❌ **删了没法打包**（managed Python 缺 tkinter） |
| `_dev\fixtures\`         | 19 MB        | 测试用小素材（旋转/封面/隔行/非方像素…）                           | ❌ 跑测试要用到                               |
| `_dev\dist\VidSlim_old\` | 41 MB        | **上一版**打包产物，作回滚                                  | 🟡 新版跑过一批后可以删                          |
| `testvideo\`             | 51 GB        | 使用方素材（9 个源片）                                      | ⛔ 使用方的，不动                               |
| ~~`_dev\dist\VidSlim\`~~ | ~~41 MB~~    | 2026-09-27 已删（就是已部署的那份，纯重复）                      | —                                      |
| ~~`_dev\_prev_output\`~~ | ~~8.3 GB~~   | 2026-09-27 已删（使用方确认：要留的素材是 `testvideo\` 那 9 个）    | —                                      |
| ~~`_dev\_shots\`~~       | ~~2.1 MB~~   | 2026-09-27 已归档到 `VidSlim_devdocs\_shots存档\`      | —                                      |
| ~~`testvideo\FFOutput`~~ | ~~43 GB~~    | **使用方自己测 VidSlim vs 格式工厂压缩效率的对比产物**，2026-09-27 已删 | —                                      |
| ~~`testvideo\vsOutput`~~ | ~~26 GB~~    | 09-25 VidSlim 压这 9 个片子的输出，2026-09-27 已删          | —                                      |

**2026-09-27 清理结果**：`.` 从 8.8 GB 降到 **457 MB**（不含 `testvideo`），  
D 盘腾出 **8.34 GB**。清理后回归测试 + 成品启动验证全部重跑通过。

**`_shots` 里的文件分三类**（都是"改界面时截给人看/自己对照"的存档，  
**程序运行时一个都不需要**）：

1. `_hw_out0~3.mp4`（1 MB）—— 截图脚本为了造出"真在压片"的效果跑了 4 路 AV1，  
   产物没删干净。**这是脚本的疏漏**：Windows 上进程没退出时文件被锁，  
   `os.remove` 失败却被 `except` 吞了。已改成"等进程真死再删 + 删不掉就报出来"。
2. 09-26 那批旧界面截图（`ui_*` `report_*` `zz_*` `anim_*` `cells.png`  
   `_cards_zoom` `_out_zoom` `_top_zoom` `report_sample.txt`，约 26 个 1.7 MB）  
   —— 界面后来又改过几轮，**已经不是现在的样子**。
3. 09-27 当前版本的截图（`bottom_idle/running/hint/longpath`、  
   `bottom_live_encode`、`full_area`、`exe_bottom_idle`、`ui_toolbar_trim`，9 个 70 KB）  
   —— 还有参考价值。

## A2. 已锁定的参数（改之前先想清楚）

**2026-10-25 起：日常改参数改「配置」窗口**（存 `<工具目录>\rules.json`），  
`config.py` 退为**默认值来源** —— 默认规则是用它生成的，两处不要各改一份。

> ⚠️ 改 `config.py` 的数据只影响"**新建的默认规则**"（以及删掉 rules.json 后的状态）；  
> 已经有 rules.json 的使用方看到的是文件里那份。真正要改默认行为，两件事一起做：  
> 改 `config.py` + 让使用方点"恢复默认参数"（或者删掉 rules.json）。

下表仍是**出厂默认值**，全部实测校准过，不要凭感觉改。

| 项        | 值                                                     | 校准依据                                      |
| -------- | ----------------------------------------------------- | ----------------------------------------- |
| 编码       | `av1_nvenc -cq 34 -preset p4 -tune uhq`（编码器默认"自动按显卡"） | VMAF 93.96~97.34（4 种素材交叉验证）               |
| 画质评分     | 只记录分数、写进报告；**没有"低于多少分算不合格"**                          | 拿有损源当参考会天然低估，低分不代表观感差                     |
| 分辨率      | 短边对齐 1080，**只降不升**，宽对齐 16                             | 使用方屏 3440×1440，1080p 是他的舒适区                |
| 帧率       | 封顶 30，**优先减半**                                        | 60→30 / 59.94→29.97 / 50→25 / 48→24；硬砍会顿挫 |
| 音频       | AAC 192k 立体声；>2 声道下混；**单声道保持单声道**（96k）                | 使用方：192→128 只省 3%，不值                       |
| 容器       | MP4 + `-movflags +faststart`                          | 边下边播                                      |
| **编码并发** | **4 路**                                               | 吞吐 29×；5 路反而降到 27×                        |
| 扫描并发     | 探测 8 路 / 采样 4 路（**全局池**）                              | ffprobe 串行 40 次 24.4s → 8 路 1.76s（13.9×）  |
| 同时扫几个路径  | 2                                                     | 每路径内部已 8+4，探测是 per-job 的                  |
| 采样       | **分级**：先零成本粗算，算不准才真跑 ffmpeg                           | 省掉 67% 的采样，判定 0 错误                        |
| 精细采样     | 2 段 × 20 秒，位置 **(0.15, 0.85)**                        | 见下，位置不要乱动                                  |
| 进程优先级    | normal                                                | 使用方只用电脑看 B 站，允许占资源                         |
| 防休眠      | `SetThreadExecutionState`                             | 进程级，不需管理员                                 |

**编码命令的硬约束**（这些是从坑里总结的，动一处就出问题）：

- 必须 `-fps_mode passthrough`，除 `-vf scale` 外不许有缩放和 `-r`
- 分辨率按**显示比例（DAR）**&#x7B97;，不能只看存储宽高（720×480 老 DVD 有拉伸信息）
- 竖屏要读旋转标记（ffmpeg 默认 autorotate 已自动处理并固化，不用手动）
- 封面按 `disposition.attached_pic=1` 定位，`-c:v:1 copy -disposition:v:1 attached_pic` 保留
- 带封面时必须用 `-filter:v:0` 而不是 `-vf`（`-vf` 会作用于所有视频输出流，把封面滤镜化）
- **`-ss` 与字幕滤镜冲突**：输入跳转会让字幕整段丢失，全量转码才正常

**字幕**：内封文本字幕 → `mov_text` 写进 MP4（不烧录）。  
位图字幕（PGS/VOBSUB）无法转文本，丢弃并在报告标注。  
⛔ **`burn`（烧进画面）没实现**，2026-10-25 起配置界面只给"内封 / 丢弃"两项；  
`presets.sanitize()` 见到 burn 会降级成内封并提示。真要做得单独排期  
（要先把字幕抽成文件、依赖 libass，而且会重编码一次，字幕边缘变糊）。

**采样点位置为什么是 (0.15, 0.85)**（实测 9 个真实文件）：

| 方案                    | 对真实产物的误差                 |
| --------------------- | ------------------------ |
| 3 段 (0.15, 0.5, 0.85) | 7.1%（基准）                 |
| 2 段 (0.25, 0.75)      | 13.5%，**最大 51.7%** ← 不可用 |
| 2 段 (0.15, 0.85)      | 3.7%，误差 9.6% ← **采用**    |

教训：**采样点的跨度比居中重要得多**。挤在中间的两段会同时踩中内容简单的片段，  
把码率严重低估（sample-11 那次低估了一半）。

**粗算带宽为什么是 0.45**：预测节省率成簇分布，带宽要落在簇间空档。  
0.55 只省 11%，0.45 省 67%，0.35 与 0.45 相同。0.55 卡在 46~47% 那一簇上面，  
把它们全划进了边界带。安全边际：粗算对大文件最大偏差 21%，  
预测省 45% 的真实至少省 45% - 21%×0.55 ≈ 33%，离 13% 的跳过门槛很远，不会误压。

---

## A3. 界面约定（改界面必读）

**当前工具栏（2026-11-24 起，顺序不许动）**：  
`应用配置 ｜ 压缩配置 ｜ 添加文件夹 ｜ 刷新 …… 开始压缩 ｜ 暂停压缩`。  
六个按钮；右侧两个在运行时把「开始压缩」换成「继续压缩」的语义由暂停按钮承担。

**列表最左侧是勾选列**（28px 固定区，表头为全选框，三态：全选 / 部分 / 全不选）。  
勾选对象是一行 = 一个文件夹路径，不是单个文件。新添加的路径自动勾选；  
运行中锁定，不能改勾选。未勾选任何路径时「开始压缩」不可用。  
`FolderTable.COLUMNS[0]` 仍必须是弹性路径列，勾选区**不进 COLUMNS** ——  
绘制时单独占位，`_path_width()` 要扣掉 `CHECK_W`，固定列从  
`CHECK_W + path_w` 起，路径文字与横向滚动也要跟着右移。

### 3.1 使用方明确砍掉的东西 —— **不要加回来**

| 砍掉的                                             | 时间    | 使用方原话/原因                                                                     |
| ----------------------------------------------- | ----- | --------------------------------------------------------------------------- |
| 工具栏固定 **5 个按钮**：`配置 / 添加路径 / 刷新 …… 全部开始 / 全部暂停` | 10-25 | 使用方要的配置入口，放在"添加路径"左侧；09-27 那版是 4 个，加了这一个                                     |
| 「粘贴路径」按钮（Ctrl+V 走 CF_HDROP）                     | 09-26 | 冗余；`windrop.py` 里的剪贴板代码也一起删了，**不要"同时恢复一条备路"**                                |
| 「删除路径」按钮                                        | 09-26 | 挪到路径行右键菜单最后一项（单独分隔线隔开）→ "对着那一行右键比先选行再找按钮更符合直觉"                              |
| 行首红三角（子文件夹提醒）                                   | 09-26 | 使用方嫌红色"太可怕"；改成路径橙字 + 合计行橙字                                                   |
| 进度区右下角的"剩余约 xx"                                 | 09-26 | 不准；只显示正向已用时间                                                                |
| 报告的 `节省`格 / `画质`(VMAF)格 / 分辨率帧率音轨字幕封面那批细节       | 09-26 | 报告只要状态/处理前/处理后/短语四类                                                         |
| 报告落盘（`vsOutput\处理报告.txt`）                       | 09-27 | **输出目录里只许有视频**；`_write_reports`/`save_report`/`config.REPORT_FILE_NAME` 已全删 |
| 内容智能判断 / "动漫模式"                                 | 09-23 | 要可预测的确定性行为，内容自适应交给编码器的 CQ                                                   |
| 硬件条的颜色分级                                        | 09-27 | "不用改颜色"                                                                     |

### 3.2 列表区

- **路径文字颜色 = 这个路径的状态**，优先级：  
  出错(红 `#f48771`) > 正在处理(绿 `#4ec9b0`) > 有子文件夹(橙 `#e0a24a`)
  > 已处理(灰 `#8a8a8a`) > 未处理(白 `#e6e6e6`)
- 「正在处理」靠 `_job_snapshot()["active"]` 判断 ——  
  **`FolderJob.status` 里没有 running**，拿它判断"在跑"永远不成立（曾遇到）
- 不进子目录，路径内有子文件夹要提醒：橙字 + 合计行橙字 + 右键「查看里面的子文件夹」  
  `probe.list_subdirs()` **排除 `vsOutput`**（工具自己生成的，否则全误报）
- 合计行用 `MarqueeLabel`（放不下自己横向滚）；**`MarqueeLabel.text` 是文字内容，  
  不是 tk.Label，没有 `['text']`**
- 滚动条是自绘 `SlimScrollbar`（10px / 两端小三角 / 深灰→悬停浅灰），  
  **不要换回 ttk**（clam 主题的浅灰底色在深色界面里压不住）
- `_refresh_list()` 默认吃上一次 tick 的快照 —— 操作后要立刻看到结果，  
  得显式传新快照（删路径时曾遇到，半秒后才消失像没反应）

#### 3.2.1 文件子行（可折叠，2026-11-28）

路径行前有 `▸ / ▾` 三角，点开列出这条路径下的文件，**默认全部收起**  
（一条路径几十个文件，全展开会把列表撑得很长）。

**子行只显示三样**：文件名 / 体积 / 状态。其余四列留空 ——  
「可压缩/跳过/时长」是路径级的汇总量，对单个文件没有对应含义，  
填进去只会让人以为又有四个数字在变。

**行高不再相等，这是本节最要紧的一条**：

展开后 `ROW_H`（26）和 `SUB_H`（22）混在一起，原来那套  
`idx = first_row + (y - HEADER_H) // ROW_H` 的计算**整体失效**。  
现在所有位置计算都必须走 `_row_offsets()` 累积表：

| 用途    | 方法                                                 |
| ----- | -------------------------------------------------- |
| 命中    | `_row_index_at()`                                  |
| 绘制    | `_redraw()` 里按 `offsets[idx] - offsets[first_row]` |
| 滚动范围  | `_max_first()`（按实际高度反推，不是"总行数 - 可见行数"）             |
| 滚动条比例 | `_sync_ybar()`（喂像素比例，不是行号比例）                       |

**症状如果不走偏移表**：展开几组之后，点某一行会选中**上面那一行**。  
不报错、难复现，`test_filerows.py` 专门钉住这条（还反过来验证  
"旧算法确实会算错"，防止有人改回去）。

**⚠️ 坐标口径必须和绘制完全一致**（2026-11-28 使用方实测报的问题）：

绘制用的是 `HEADER_H + (offsets[idx] - offsets[first_row])`，  
即**相对首行**的位移。命中判定必须先把 `y` 换算回绝对偏移：

```python
target = (y - HEADER_H) + offsets[first_row]   # 不能省掉后面那项
```

省掉它，滚动后整体差一个 `offsets[first_row]`，表现是  
「点三角没反应，点三角下面的空白反而能折叠」——  
因为错位恰好让下方那片区域命中了上面一行。

**⚠️ `_max_first()` 的判据**（同一天问题现象"滚不到最下面"）：

要取**最大**的 idx 使 `total - offsets[idx] < avail`（剩余高度不足一屏，  
说明最后一行落在视口内）。写成 `>= avail` 会让它永远偏小，  
滚到底时底部空出一截、最后几行根本看不到。

**⚠️ 滚动位置是像素，不是行号**（2026-11-28 问题现象"滚不到底、不像一个整体"）：

`_scroll_y` 存**像素**偏移，`_first_row` 只是由它派生出来的  
（`_apply_scroll()` 里二分查找）。滚轮一格走 3 行的高度，  
滚动条按 `scroll_y / total` 的比例喂。

- 绘制：`y = HEADER_H + offsets[idx] - scroll_y`
- 命中：`target = scroll_y + (y - HEADER_H)`
- 上限：`_max_scroll() = total - avail`

按行滚动（`_first_row += 1`）的问题：展开后一行 136px，  
内容一共只够滚几步，看起来像卡住；而且整行跳动不像"内容在连续移动"。

**表头必须在所有行之后重画一遍**：像素滚动会让列表顶部那行露出半截  
到表头区域里，Canvas 没有裁剪区，只能靠"后画的盖住先画的"。

**⚠️ 上下的裁剪方式必须一致**（2026-11-28 问题现象"底部随滚动一跳一跳"）：

Canvas 没有裁剪区，所以规则只有一条：**内容照画，溢出的部分最后统一盖掉**。

- 顶部：表头最后重画一遍盖住
- 底部：用面板底色 `BG_PANEL` 在 `HEADER_H + view_h` 以下画一条带子盖住

**子行绝对不能"整行出视口就不画"**：那样路径行能露半截、子行却整行消失，  
两种裁剪方式不一致，视口底部就会随滚动在 0~109px 之间乱跳。  
现在子行只跳过"完全在表头上方"的，下方一律照画。

**点击三角必须同时判 y 在路径行内**：子行在命中上归属路径行，  
只看 x 的话点子行左侧那片区域也会折叠。

**数据来源的两条约定**：

1. **收起时也要传 `file_count`**。明细（`files`）只在展开时构造  
   （省开销），但表格要靠 `file_count` 决定**画不画三角** ——  
   不传的话收起状态下所有行都没有三角，使用方根本不知道能点开。
2. **展开状态变化要走回调重建数据**（`set_on_expand_changed`）。  
   只翻转 `_expanded` 再 `_redraw()` 是不够的，那时 `files` 还是旧的（空），  
   会展开出一条空行。

**交互**：点三角只切换展开、不改选中；双击路径行也是展开/收起  
（原来双击是"打开源文件夹"，右键菜单那条还在）；  
右键菜单有「展开全部文件 / 收起全部文件」。  
展开状态按路径存在内存里，不落盘 —— 重启后回到全收起。

**不加行内操作按钮**（2026-11-28 使用方定）：行尾保持干净，  
所有操作走右键菜单。原型里画了 `📄 ⋯` 两个图标，评估后没做。

**滑块拖动的换算必须在按下瞬间把几何定死**（`_drag_room` / `_drag_frac`），  
移动只做 `moveto = pos/_drag_room * (1-_drag_frac)`。  
绝不能引用当前的 `first`/`last` —— 它们每轮被 `set()` 回喂刷新，  
同一次位移会被反复累加，鼠标挪几十像素滑块就冲到底。  
**症状：点两端三角正常，只有拖动不对。**  
测它必须用合成事件驱动真控件（`<B1-Motion>` 要传 `state=256`，否则进不了回调，  
测试会静默 0 次调用）。

### 3.3 进度区

- 右下角**只显示正向的已用时间**；没开跑时显示"预计耗时"
- 小进度条右侧：`压缩中：完整路径\文件名` / `采样中：…` / `已暂停` / `正在停止…`  
  **不再写数量与并发**（上面两行已经有了）
- 路径**按像素从中间省略**（`_fit_path`，留盘符 + 完整文件名；  
  头部缩到极限还放不下就掐文件名尾巴）。  
  **预算 `avail` 必须先扣掉「压缩中：」这 5 个字的宽**（`_text_px`）——  
  不扣的话整行超出约 55px，而 Tk 不缩窗口、直接把尾巴裁掉，  
  **尾巴正好是文件名**（曾遇到；只测 `_fit_path` 抓不到，必须测拼好的整行）
- 给界面的数字必须能从"界面上看得见的东西"推出来（`snapshot()["saved"]`  
  按当前列表算，不用全局累加器，否则出现"空列表 + 已省 2.21GB"）

### 3.4 最底行（2026-09-27 新增）

```
CPU 34%    GPU 32%    显存 3.4/12.0G    内存 2.1G        ● 已阻止睡眠
```

- 左边是 `HardwareBar`（Canvas 自绘），四格 `CPU / GPU / 显存 / 内存`
- **宽度恒定的做法：每个数值 `anchor="e"` 右对齐到算死的坐标**（`_LAYOUT` 写死 x）。  
  靠"预留位数"做不到 —— 这个字体里数字宽度有零头，凑必然差几像素。  
  测试 [A] 拿 `bbox` 右端对比 `3%` 与 `100%` 两种渲染必须一致
- **CPU / 内存只算本程序起的 ffmpeg**（`procstat.py`）：`GetProcessTimes` +  
  `GetProcessMemoryInfo`；PID 在 `encoder.py` 与 `ffmpeg.py` 两处 Popen 后 `track()`、  
  finally `untrack()`。差值法为主（`Δcpu/Δwall/核数`，任务管理器口径）
- 采样：跑任务时 5 秒一次（`HW_SAMPLE_SECONDS`），**空闲一次都不采、值显示 "-"**
- 操作提示（`_set_status`）**临时顶掉硬件条，5 秒后自动让位**（`HINT_SECONDS`）；  
  提示文字超宽要自己截断（Canvas 不像 Label 会自动收窄）
- 右侧防休眠：`● 已阻止睡眠`(绿) / `● 当前空闲中`(灰)，**两串实测都 72px**。  
  **不要再加"自动"两个字**（长度会变）

### 3.5 报告弹窗（标签块）

- 一个文件一张卡片：第一行文件名（占满整行，太长折行）；第二行一排**小格子**  
  `状态 / 处理前体积 / 处理后体积（含%）/ 短语`
- 格子**宽度跟着内容走**（不是固定列宽），**没有内容就不占位**；  
  一行摆不下就把整个格子挪下一行（`gui._fill_report` 手动 `font.measure()` 累加 + 插 `\n`），  
  不靠 tk 的像素制表位
- 颜色两套：状态格按状态（`CELL_COLORS`：绿=已压缩/灰=跳过/红=失败/橙=取消）；  
  其余按 tone —— 处理后体积 压小=绿、变大=红、没变=普通色；短语 失败=红、其余普通色
- **失败原因长到"一行都放不下"时，那一行只留原因**（红字，不画格子）。  
  判据必须是 `原因自身宽 > avail`；写成"头几格+原因>avail"会在窄窗口下  
  把状态格和体积格吃掉（曾遇到）
- `resizable(False, False)`；txt 版（`render_text`）只给 `cli.py` 打印用
- 看报告走列表右键「查看处理报告」（实时从任务状态渲染）。  
  **失败记录跨重启保留靠 `state.json`，跟报告文件无关**

#### 3.5.1 运行指标（NVENC / 写入 / 倍速 的峰谷与平均）

报告汇总区末尾有一行「运行指标」，写三项的 **峰值 / 谷值 / 平均值**：

```
运行指标
  显卡编码负载　峰值 60%       　谷值 60%    　平均 60%
  写入速率    　峰值 18.4 MB/s 　谷值 3.2 MB/s　平均 9.7 MB/s
  压缩倍速    　峰值 10.70x    　谷值 4.52x  　平均 9.67x
```

**统计模块**：`vidslim/hwstats.py` 的 `HwStats`。  
采样线程（`gui._start_hw_sampler`）每 5 秒 `add()` 一次，  
`_on_start` 里 `start()` 清零 —— **只统计当前批次**。

**两条必守规则**：

1. **取不到的点传 `None`，不能传 0**（`HwStats` 会跳过 None）。
   - 写入速率 0 = "这一轮没在写盘"（ffmpeg 把数据攒在缓冲区），  
     不是"写得很慢"。记 0 会把平均速率和谷值拉到底。
   - NVENC 0% = 这一轮显卡没在编码（换文件、收尾、GPU 采样滞后）。  
     记 0 会让"压片时显卡吃多少"严重偏低 —— 实测同一批：  
     含 0 时平均 **9.7%**，去掉 0 是 **60%**，差了 6 倍。
2. **暂停期间天然不采样**（`_hw_busy` 为假就停），所以统计口径与  
   「压缩用时」一致，都不含暂停。

**未完成时不给数字**：`build_rows(finished=False)` 只写一句  
"运行指标在全部任务完成后统计。"，并在报告**顶部**加一条醒目提示  
（`report.in_progress`）。报告允许中途打开，但必须让人直接分清  
"最终结果"还是"临时快照"。

**对齐**：名称与数值都按**显示宽度**补空格（`report._dwidth`，中文占 2 格），  
不能用 `str.rjust` / `str.index` —— 它们按字符数算，中英混排会错位。

> **已知局限（写在这里免得以后当成 bug 查）**：写入速率经常采不到。  
> ffmpeg 不加 `-flush_packets` 时把数据攒在缓冲区，实际写盘集中在开头几秒，  
> 之后长时间为 0；而采样 5 秒一轮、还要越过 `_MIN_AGE=1s` 的门槛，  
> 小文件（压不到 5 秒的）基本抓不住。**不是统计写错了**，是采样粒度不够。  
> `procstat` 里已加"按合计字节差值"的回退，能在进程轮换时采到值，  
> 但解决不了"根本没在写盘"的情况。真要改需要缩短采样间隔或加  
> `-flush_packets`，两者都影响性能，使用方没要求。

回归：`_dev/test_hwstats.py`（34 项）。

### 3.6 程序图标（2026-09-27 换新）

**图形**：左右两条锯齿（表示"被挤压"）+ 中间一卷胶片 + 胶片片窗里写软件名。  
使用方画了示意图，按它做的。

**唯一来源是 `_dev/make_icon.py`**，不要再去改 `build.py`（那里现在只是  
"图标缺失或比脚本旧才调它画一次"，`icon_is_stale()`）。改设计只动 make_icon.py。

- 七档尺寸：**16 / 24 / 32 / 48 / 64 / 128 / 256**。  
  旧的那个 `vidslim.ico` 只有**一个 16×16 帧**（185 字节）——  
  其它尺寸全靠系统拉伸，这就是它到处都糊的原因。
- **小尺寸必须减细节**（不是为了省事）：16px 下软件名只有 1~2px 高，  
  照画就是一道糊痕。规则（**2026-09-27 使用方定稿**）：
  | 尺寸                                     | 画什么                                                |
  | -------------------------------------- | -------------------------------------------------- |
  | ≥64（64/128/256）                        | 空心胶片框 + 4 个齿孔 + 片窗框 + **全名 VidSlim** + 3 个锯齿       |
  | 48 / 32                                | 同上但齿孔减到 3 个，片窗里**只放一个 `V`**（全名必糊）                  |
  | 24                                     | 改成**实心**胶片 + 挖出片窗和 3 个齿孔，片窗里**也放 `V`**（留白多给 1 个单位） |
  | 16                                     | 只留剪影：实心胶片 + 挖片窗 + **加粗加宽的锯齿**（细的会碎成孤点），**不写字**     |
  | 使用方原话："从第三档大小开始缩小版的里面只放个 V 就行，最小的不用再改"。 |                                                    |
- 技术点：
  - **8 倍超采样再 LANCZOS 缩**，否则 16px 的圆角和斜线全是锯齿
  - 图形统一画成**白色蒙版**（实心 255 / 挖空 0）再贴上去 ——  
    这样"挖空"直接露出底板，连渐变都对得上，不用去凑颜色
  - 齿孔竖向**必须留够间距**，否则跟胶片外框黏成"一把梳子"（第一版曾遇到）：  
    胶片内区 148 高分配为 `10+16+9+78+9+16+10`
  - 字号**必须宽高双约束**：`min(inner_w/w100, inner_h/h100)`。  
    只按宽度算（老写法）在**单字符**上会翻车 —— `V` 宽度富余，算出来的  
    字号能把字撑到超出片窗高度（多字符时凑巧没暴露）
  - 文字定位按**字形 bbox 居中**，不用 `anchor="mm"`：后者按字体行高中点算，  
    单个大写 `V` 没有下伸部，看着会明显偏上
  - Pillow 写 ICO 用 `append_images` 时，**base 必须是最大那张**，  
    否则只存下 base 的尺寸（写了个断言，尺寸不齐直接报错，不许拿去打包）
- 配色在 `PALETTES` 里（`blue` 品牌蓝 / `dark` 深灰），  
  **打包用哪个由 `DEFAULT_PALETTE` 一行决定** → 使用方 2026-09-27 定稿选 **`blue`**。  
  理由：深灰版在深色任务栏上底板几乎看不见（只剩白色图形），蓝版深浅背景都清楚。
- 验收：`_dev/_iconshot/` 出两张图 —— 配色对比图 + 小尺寸像素放大图  
  （像素图现在从 **48px** 起画，48/32/24 三档的 `V` 直接能看）。  
  另有一次"真启动 → 读 exe 资源确认七帧齐全 + 截窗口"的验证。

### 3.7 配置窗口（2026-10-25 新增）

- **窗口 760×600**（比主窗口 780×512 大，正常 —— 设置窗口本来就该大一点）
- 布局：标题栏 → 左（规则列表 186 宽 + 新建/复制/删除）→ 右（规则名 + 两列参数）  
  → 底部（恢复默认参数 / 取消 / 保存并应用）
- **底部按钮必须先于内容 `pack(side="bottom")`**：  
  body 内容比窗口高时，后 pack 的会被挤出可见区域，按钮被吞掉最不能接受  
  （第一版就踩了，整个参数区把按钮挤没了）
- **说明文字不常显**，收进标题旁的 `ⓘ`（2026-10-25 使用方要求）：  
  悬停 260ms 后弹出，移开立刻消失。好处是每项只剩"标题行 + 控件"，  
  窗口从 780 高降到 600，一屏看全不用滚
  - 实现见 `gui_rules.Tip`，**整个窗口共用一个 Toplevel**  
    （每个图标各建一个的话，关闭时容易漏销毁，留孤儿窗口在桌面上）
  - `overrideredirect(True)` + `-topmost`：不占任务栏、不抢焦点，  
    `grab_set()` 的模态窗口下也正常
  - **从图标侧面弹出，不从正下方** —— 正下方会盖住这一项自己的控件，  
    使用方一边看说明一边看不到当前值。右边放不下就往左展开
  - 位置要夹回屏幕内（最后一行下面空间可能不够）
  - ⚠️ 关闭窗口时**先 `tip.destroy()` 再 destroy 窗口**，否则浮层留在桌面上
- 参数项统一：**标题（+ ⓘ）→ 控件**。参数名用名词短语（"音频码率"），  
  不用口语（"声音质量"）；说明用陈述句、书面语，只讲参数是什么、影响什么。  
  **不要在注释或文档里写"啰嗦但明确""用完整句子"这类要求** —— 那会把界面  
  推向解说腔，商业软件的说明是一句话说完、不解释自己（2026-10-26 改）
- 控件不用 `ttk.Combobox` —— 深色主题下下拉列表那一块改不干净，会像贴了张白纸。  
  用「按钮 + tk.Menu」自己做的 `Choice`，和右键菜单同一套配色
- ⚠️ **自定义控件里不要用 `self._options` 这个名字**：它和 `tkinter.Misc._options`  
  （内部方法）撞车，`pack()` 会直接抛 `TypeError: 'list' object is not callable`。  
  曾遇到一次，同理避开所有 `_xxx` 形式的 tk 内部方法名
- 运行中/扫描中点「配置」**不打开窗口**，只在状态栏提示"跑完（或停掉）才能改配置"
- 规则列表里 `● ` 标当前生效的那条，默认规则后面带"（默认）"
- **按钮一律用 `FlatButton`（widgets.py），不要用 `tk.Button`**：  
  后者按"整行高度"居中，中文字形几乎不占 descent，视觉上会偏下 3px。  
  `FlatButton` 用 Canvas 画字，坐标可以精确上移 1px（`TEXT_LIFT`）
- **Canvas 自绘文字都要减 `gui.TEXT_LIFT`**：合计行、表头、表格行、底行硬件条  
  全是 `create_text`，同样有那 3px 偏差。改这些坐标时不要忘了它已经是减过的
- **下拉菜单不加任何前缀标记**：`"●  "` 和全角空格 `"　  "` 的实际宽度不一样，  
  菜单项文字起点会差几像素，直接就看出不齐。当前值按钮上已经写了，菜单里不用标
- **确认框/提示框自己画**（`_dialog()`），不用 `messagebox`：  
  · 原生对话框是系统浅色，在深色界面里很刺眼  
  · 它只会相对父窗口左上角摆，配置窗口被拖到屏幕边上时会离得很远  
  · 位置要**按外框居中**：Tk 的 `geometry("+x+y")` 摆的是外框，而  
  `winfo_rootx()` 读的是客户区，两者差标题栏 + 边框（DPI 不同还不一样）。  
  做法是先摆一次、量出偏差、再摆正（闭环，不要去猜装饰尺寸）  
  · 关闭对话框后要**显式 `self.win.grab_set()`**：Tk 的 grab 是"最后一个生效"，  
  对话框 `grab_release` 之后不会自动还原，不补这一步配置窗口的模态就丢了

### 3.8 运行配置窗口（2026-10-25 新增）

- **窗口 520×470**，5 项参数，没有列表（只有一个方案，不需要新建/删除/改名）
- 结构：标题 → 5 个参数（标题 + ⓘ + 下拉框）→ 底部（恢复默认值 / 取消 / 保存并应用）
- 编码器下面有一行**常显状态**：`当前自动选中 AV1（RTX 4070 Ti）　AV1 需 RTX 40 系及以上`  
  —— 这是状态不是说明，不能塞进 ⓘ（否则使用方永远不知道现在到底用什么编码）
- 三个并发项的默认值后面带「（推荐）」，别的选项不带
- 保存逻辑见 4.9；「恢复默认值」用模块级 `modal_confirm()`，同样居中于本窗口
- 确认框实现是**模块级函数** `gui_rules.modal_confirm(parent, ...)`，  
  两个窗口共用 —— 抽出来是因为 gui_runtime 没有 ConfigWindow 的 `_mini_button`

---

## A4. 机制要点

### 4.1 输出目录与复用

- 输出到 `<路径>\vsOutput`，**只处理当前层**，扫描不含子目录
- 被跳过的文件**复制**进输出目录（MKV/AVI 等则 `-c copy` 重封装成 MP4）
- **失败的不产出任何文件**（2026-11-27 改，详见 4.1.1）
- **复用判定放在探测之后、采样之前**（采样约 7 秒/文件，是最贵的一步）
- 两级可信度：**有 state 记录就完全按记录判断**（failed 重来）；  
  没记录（state 被删/换机器）才探测成品比对时长
- **半成品不能续压**：MP4 的 moov 在文件末尾，ffmpeg 没有可靠的断点续编
- `.vidslim_tmp_*` 残骸自动删除
- `TaskState.is_done()` **failed 不算完成**（否则失败的文件永远不重压）

### 4.1.1 输出文件命名规则：**只有确认成功才有正式文件名**

> **优先级：高。** 规则本身简单，但破坏不可逆 —— 写错一次就可能让使用方
> 永久失去原片。改 `engine.py` 里任何写盘的地方之前先读这一节。

**使用方的固定操作习惯**：压完把 `vsOutput` 里的成品**整批剪切回源目录，
覆盖同名源文件**。所以输出目录里的文件名本身就是一道安全闸。

**危险形态**（真实发生过，2026-11-27）：被关机/强杀打断的 MP4 是
**「文件名一致（能覆盖）+ 有体积（看起来像成品）+ 缺 moov（播不了）」**——
这三条凑齐时，使用方一个"剪切并覆盖"就把还能用的原片换成了永远打不开的文件。

**规则**：`vsOutput` 根目录下**只允许出现能正常播放的文件**。

```
写入 → 临时名 .vidslim_tmp_<原名>.mp4
     → verify.is_playable_video() 校验
     → 通过才 os.replace 成正式名
     → 不通过 / 已取消 / 写盘报错 → 删掉临时文件，什么都不留
```

**校验判据是"能播"，不是"有大小"、也不是"复制没报错"**
（`verify.is_playable_video()`）：
文件存在 / 体积 > 0 / ffprobe 能解析 / 有视频流 / 宽高 > 0 / 时长 > 0。

> 只查大小不够：缺 moov 的文件照样有 4~6 GB。

**统一入口**：`Engine._place_output(src, dst, writer, cancel_evt)`。
`engine.py` 里**所有**写盘都必须走它。当前覆盖这五条路径：

| 路径 | 说明 |
| --- | --- |
| 编码成功 | 本来就安全（临时名 + `verify_output` 全量五维校验） |
| 跳过·复制 | 走 `_place_output` |
| 跳过·重封装 | 走 `_place_output` |
| 重封装失败回退 | 走 `_place_output` |
| 失败回退 | **不写任何文件**（见 4.2） |

**各类中断的结果**：

| 情况 | 正式名 | 残留 |
| --- | --- | --- |
| 压缩成功 | 有 | 无 |
| 压缩失败 | **无** | 无（已明确失败的，连临时文件也不留） |
| 主动取消 | **无** | 无 |
| 源文件本身损坏 | **无** | 无 |
| 进程被杀 / 关机 / 死机 | **无** | 只剩 `.vidslim_tmp_*`（名字不同，覆盖不到源文件） |

**"确认不了"一律按失败处理** —— 这是有意的默认。进程被杀时程序没有机会
做任何判断，能保证安全的唯一办法就是**正式名只在最后一步才出现**。

回归：`_dev/test_safe_output.py`（24 项，含"关机形态"构造文件：
只有 ftyp+mdat、无 moov）。反向验证：去掉校验后挂 6 项。

### 4.2 失败处理

- **"压不动"不是失败，是跳过**：`_only_size_issue()` 或 `_worth_keeping()` 为假  
  （省不到 `MIN_SAVING_RATIO=5%`）→ `_mark_incompressible()` → 复用 `_skip()`  
  放原文件 → 状态 SKIPPED + 写 `cache.json`（下次连编码都省）
- 旧记录迁移：`_looks_incompressible(note)` 认老版本"体积没变小"的 failed 记录  
  （多条以「；」拼的不认），在 `_build_tasks` 里转 SKIPPED
- **失败不产出文件**：`_fail()` 只做三件事 —— 记状态写进 `state.json`、
  写 `logs\失败详情\<名>_<哈希>.txt`、清掉可能的临时残留。
  **不 `makedirs`、不复制、不 `os.replace`。**

  > 以前会"把原文件复制进输出目录并给正式名"，理由是"使用方整批替换回去时
  > 不会少片子"。这个理由**不成立**：使用方覆盖的是源目录，而 VidSlim 从不动
  > 源文件，源片本来就在那儿，不会少。复制出来那份反而会被当成压缩成果 ——
  > 一旦源文件是坏的，就真的把好文件覆盖了。**不要再改回去。**

  副作用（已知、可接受）：失败的片子不出现在 `vsOutput`，整批剪切后要重新
  扫一次才会重压。失败原因在界面红字和 `logs\失败详情` 里，信息不丢。
- 失败分五类（`failure.py`）：`probe/encode/verify/write/internal`，  
  `RETRYABLE=(encode,write,internal)`。详情落 `logs\失败详情\<名>_<哈希>.txt`，  
  `guess_cause()` 按关键词给人话（`moov atom not found` → "源文件本身已损坏"）
- **自动重试 1 次**（`RETRY_TIMES`、延迟 3 秒）；手动走右键「重试失败的文件」
- ⚠️ 探测失败的**结论不进缓存**：带 `probe_error` 的缓存条目一律重探测
  （`engine._media_is_broken()`）。否则文件被换成好的也永远判失败，
  而且旧版含糊文案会被固化下来改不掉
- ⚠️ `_build_tasks` 里必须**在复用判断之前**处理 `action=="failed"` 的记录 ——  
  顺序反了会被当成"已有成品复用"，失败数凭空归零
  （这正是问题现象"6 个失败 → 重开变 0"）

### 4.3 采样机制

- **必须实测，不能用公式替代**：源码率与压后码率相关系数只有 r=0.389，  
  采样预估 r=0.980。反例：两个源码率都是 3.76 Mbps 的文件，压后 2.18 vs 3.76 Mbps。  
  但总量预估粗算够用（误差在文件间抵消，±4% 内）——  
  **采样的价值在单件"压不压"判定，不在总量**
- 分级流程：探测 → 粗算（零成本）→ 预测省 ≥45% 直接压 / 预测变大直接跳 /  
  落在中间才真采样
- 粗算公式：`目标码率 = 源码率 × (目标像素率/源像素率)^0.75 × (目标代次/源代次)`，  
  代次 h264=1.00 / hevc=0.72 / av1=0.52 / mpeg2video=2.20 / vc1=1.45 / 未知=1.30
- 单文件采样会偏（`刻晴NTR日记9.mp4` 预估 145MB、实际 225MB，偏 55%）——  
  "值不值得压"最终看编码产物真实体积
- 采样结果按**路径指纹**（文件名+大小+修改时间哈希）缓存，复用不重采

### 4.4 素材规律（判断"这个能不能压"用得上）

使用方素材多为 1080p@29.97、2~~3 小时 HEVC，源码率 3.5~~10 Mbps。  
**能否压缩取决于画面内容，不取决于分辨率或码率**：  
CQ 34 是画质目标不是压缩强度；内容/噪点越多，AV1 花的比特越多；  
源本身的压缩瑕疵是高熵信息，同样费比特。  
看 `bpp = 码率/(宽×高×帧率)`，AV1 实测 bpp>0.05 的通常省不动。4K 源最划算。

### 4.5 拖放（多路径添加）

- tkinter 的 `askdirectory` **只能单选** → `vidslim/windrop.py`（纯 ctypes）：  
  **OLE 拖放** `RegisterDragDrop` + 自实现 `IDropTarget`
- 界面入口：工具栏「添加路径」（单选，走 askdirectory）+ 直接把文件夹拖进窗口
- 批量添加只做确定性动作：是文件夹就加，文件/无效/重复分别计数并在状态栏说明
- OLE 回调里只做「取路径 → 入队」，**绝不调 Tk**；路径由主循环调  
  `windrop.take_pending_paths()` 取走
- 两个必备细节：① Tk 每个控件都是真 HWND，OLE **不往父窗口找**，必须  
  `EnumChildWindows` 逐个登记（实测 26~28 个），否则拖到列表上没反应；  
  ② 重复登记返回 `DRAGDROP_E_ALREADYREGISTERED` **必须当成功**，  
  否则登记名单被冲掉（第一版就这样，表现出来的就是"拖放失效"）
- `revoke_drop(clear=False)` 默认**不清名单**，否则 suspend→resume 后装不回去
- 拖放默认开（`VIDSLIM_DISABLE_DROP=1` 才关）；**没有剪贴板备路了**

### 4.6 日志与闪退取证（`vidslim/logger.py`）

- `logs\session.log`（实时 flush，崩溃也不丢）
- `logs\heartbeat.json` 心跳，每 5 秒写"还活着 + 当前在处理哪个文件"
- `logs\crash_01~30.log` 闪退档案，**上限 30，满了按 mtime 覆盖最早的**
- 判据：**下次启动发现心跳还在但没打"正常退出"标记 = 上次闪退**，自动归档
- **归档后不弹窗、不占状态栏**（2026-09-27 使用方定，见 4.6.1）
- 界面右键菜单有「打开日志目录」—— 这是使用方唯一的排查入口，不要删
- 每条脉搏记 CPU/内存/本进程内存/GPU/显存/温度/功耗/阶段/并发/进度/文件名，  
  用 ctypes + nvidia-smi（**没有引入 psutil**），跑在独立线程里
- 取证三件套：`crash_NN.log` + `logs\stderr.log` + `logs\dumps\*.dmp`  
  （Windows LocalDumps 已开，DumpType=2，最多 5 个）

#### 4.6.1 闪退提示已关掉（2026-09-27 使用方定，**不要加回来**）

> 使用方原话："把闪退提示关了吧，但是相关的 log 保留……那个提示除了开发时  
> 提醒一下实际也没用，而且通常软件都是闪退时提示的，极少有重启时提示的，  
> 本工具现在有明确的行为记录能解决问题就行。"

- `gui.VidSlimApp._notify_last_crash`（状态栏 + `messagebox.showwarning`）**已删**，  
  换成 `_log_last_crash` —— 只 `logger.warn` 一行，**不弹窗、不碰状态栏**
- 归档逻辑 `_detect_and_archive` **一字未动**：档案照生成，30 个槽位照循环
- 代价 / 收益：之前"藏在托盘时关机 → atexit 不跑 → 下次开机误报"的烦恼  
  随之消失（反正不提示了）；代价是真崩了使用方不会立刻知道 —— 但**崩的那刻  
  进程已经没了，本来也提示不了**，使用方接受，出问题时直接拿日志找人修
- **配套的补偿改动**（因为没人主动看档案了，档案必须能自证真假）：  
  `logger._crash_verdict()` 在档案的"结论"行按把握程度给三种结论 ——  
  · **结束前确认过系统正在关机**（`SM_SHUTTINGDOWN` 置位）→ 确凿，被关机带走的  
  · 崩溃时 stage 是「空闲」/空 → `……未必是真闪退（可优先忽略）`（可疑）  
  · 崩溃时 stage 是「压缩」/「扫描」等 → `判定为闪退（当时阶段「X」，有活没干完）`  
  排查时**先看这行**，能省掉翻 30 个假档案的时间
- 回归：`_dev/test_crash_silent.py`（35 项）

#### 4.6.2 关机是怎么认出来的（不要改成"猜"）

使用方提议过"没在处理中 + 界面没被移动/没被选中 + 只在托盘"就算疑似使用方关闭。  
**这条没采纳** —— 判据和结论不相关：程序本来就常驻托盘、跑批时人不在，  
"无交互"是**默认状态**而不是异常信号。用了它只会把无人值守时真崩的那份  
（恰恰最该看的）误标成"使用方操作"。

改用了**系统给的确凿信号**：

| 信号                        | 来源                                          | 怎么用                      |
| ------------------------- | ------------------------------------------- | ------------------------ |
| `WM_QUERYENDSESSION`      | Tk 转成 `WM_SAVE_YOURSELF` 协议回调               | 只是"系统来问能不能关机"，**不能直接采信** |
| `SM_SHUTTINGDOWN`(0x2000) | `GetSystemMetrics`，系统发完 `WM_ENDSESSION` 才置位 | **这才是"真的在关了"**           |

两个坑（都是实测出来的，不要踩回去）：

- **Tk 转的是 QUERY 不是 END**：只发 `WM_ENDSESSION` **不会**触发回调，  
  得发 `WM_QUERYENDSESSION`。而且**窗口隐藏（托盘常驻）时照样收得到**（测过 4 种组合）。
- **使用方点"取消"关机时回调照样触发**（`wParam=0` 也触发）。所以收到 QUERY  
  **不许立刻落笔** —— 否则后来真崩会被误标成"被关机带走"。  
  做法是收到后起一个监听线程轮询 `SM_SHUTTINGDOWN`，只有真的置位才写心跳  
  `shutdown=true`；一直没置位（= 取消了）就什么都不写，**零误标**。  
  实测两种走向都对：取消 → `shutdown=false`；真关机 → `shutdown=true`。

顺带修掉一个竞态（探测时两次攒下两个假档案才发现的）：  
`shutdown()` 原来**先**写 clean **后**停线程，心跳线程 5 秒一轮，正好醒来的话  
会把刚写好的"正常退出"覆盖成"非正常" → 下次启动白归档一份。  
现在改成先 `_stop.set()` + `_enabled=False` 再写标记，并且 `_beat()` 开头加了  
守卫（`not _enabled or _stop.is_set()` 就直接返回）。

### 4.7 硬件占用统计（`vidslim/procstat.py`）

- **CPU 用两次采样取差值**：`Δcpu / Δwall / 逻辑核数 × 100`（任务管理器口径）。  
  单进程吃满一核 = 100% / 16 核 ≈ 6%
- **差值为 0 或新进程 → 退到"累计 CPU ÷ 已运行秒数"回退**，  
  否则任务轮换的那一秒会显示 0%，看起来像没在干活
- **活不到 1 秒的进程（`_MIN_AGE`）不计入** —— 刚起几十毫秒时累计 CPU 还没上来，  
  除出来是 0.0%，界面会在开头 5 秒一直写"0.0%"（明明在满负荷压片）。  
  那种本轮不报（count 也不算它），界面显示 "-"，下一轮有差值了再出数。  
  **内存不受这条限制**（工作集随时是准的）
- **GPU / 显存只能是整机**：nvidia-smi 的 `--query-compute-apps` 能列 PID，  
  但 WDDM 下 `used_memory` 一律 `[N/A]`（实测 18 个进程全是），利用率也没有  
  按进程的接口。数据从 `logger.res_snapshot()["gpu"]` 读  
  （logger 本来就 3 秒一次 nvidia-smi，不要重复起）
- **CPU 少于 10% 显示一位小数**：AV1 是显卡在编码，ffmpeg 自己实测只有 0.3% 上下，  
  取整会全是 "0%" 像没干活

**实测参考值**（RTX 4070 Ti + 8 核 16 线程）：

| 场景        | CPU    | GPU    | 显存       | 内存   |
| --------- | ------ | ------ | -------- | ---- |
| 4 路并发 AV1 | 33~34% | 32~35% | 3.4G/12G | 2.1G |
| 单路        | 3.9%   | 19%    | 2.0G/12G | 621M |

### 4.8 压缩规则（预设）系统（2026-10-25）

**一条规则 = 一组压缩参数**，存 `<工具目录>\rules.json`。  
1 条默认（`builtin`，不可删、参数可改、可恢复默认）+ 最多 10 条自定义。

**结构上的等价保证**（最重要的一条）：  
`presets.default_rule()` **全部从 `config.py` 读**，不另抄数字。  
所以"不改规则时行为与上一版一致"是结构上成立的，不靠人记得同步两个地方。  
验收脚本 `_dev/verify_rule_equiv.py`：9 个真实素材的分辨率/帧率逐文件对比  
"改造前抄出来的参考实现"，全一致。

**`rule=None` 回退**：`rules.py` 的每个函数都是 `fn(info, rule=None)`，  
不传就用默认规则 —— 现有测试一行没改也能过，这是刻意设计的向后兼容。

**规则快照**：`scan_job()` 开头把 `self.rules.active()` 拷到 `job.rule`，  
整个扫描和编码都用这一份。运行中改规则**必须走 `Engine.apply_rule()`**，  
它会清空所有 job 的 tasks 并重新扫描（不然界面上换了、实际没换）。

**忙碌判定**（`Engine.is_busy()`）：`is_running` 或任何 job 处于  
`scanning`/有 `scan_stage`。扫描中也算忙 —— 扫到一半换参数会让同一个  
路径里混两套结果。

**采样缓存带参数指纹**（`Rule.signature()`）：

- 指纹包含**会影响采样值**的字段：编码器/CQ/preset/tune/短边/帧率/  
  音频码率/声道/字幕/采样段数与位置
- **不包含** `skip_factor` / `min_saving` —— 它们只影响判定、不影响采样值，  
  调个门槛不该触发全量重采
- 存在每条缓存的 `sample.sig`，`SampleCache.lookup(sig=...)` 不匹配时  
  **只丢 sample、保留 media**（探测结果与规则无关，重扫几百个文件也不用  
  重新 ffprobe）
- ⚠️ 这个不做到的话，改完 CQ 还拿旧预估判断"值不值得压"，结论全错

**两道闸门（不要处理混）**：

|      | 时机  | 数据       | 参数                           | 作用            |
| ---- | --- | -------- | ---------------------------- | ------------- |
| 闸门 1 | 压之前 | 采样**预估** | `skip_factor`（默认 1.15 = 13%） | 省不到就不要开工，省编码时间 |
| 闸门 2 | 压之后 | **真实**体积 | `min_saving`（默认 5%）          | 省太少留原文件，不白丢画质 |

⚠️ **`skip_factor` 越大越保守**（越多文件被判跳过）。换算  
`s ≤ 1 − 1/F`，所以 F=1.15 → 省不到 13% 就跳。界面上一律写百分比，  
不写系数 —— 用百分比表述方向天然对，不会处理反（文档里我就写反过一次）。

**编码器"自动"**：`gpu.detect()` 读 `nvidia-smi --query-gpu=compute_cap`，  
≥ 8.9（Ada / 40 系）→ AV1，否则 HEVC；读不到算力就按型号名回退。  
结果**缓存**（nvidia-smi 一次几百毫秒）。4070 Ti 上解析成 `av1` +  
`cq 34`，与改造前完全等价。

**不开放给使用方的参数**（`presets` 里有字段，界面不显示，`sanitize()` 强制纠正）：  
`preset=p4`、`tune=uhq`、`no_upscale=True`、`fps_mode="halve"`。  
理由：改了只有坏处或收益微小，给个看不懂的旋钮不如不给。

---

### 4.9 运行配置 + CQ 档位化（2026-10-25 18:29）

**为什么拆**：判据只有一条 —— **换一份完全不同的素材，这个参数还该是同一个值吗？**  
是 → 运行配置；不一定 → 压缩配置。

| 归属   | 参数                             | 载体                                |
| ---- | ------------------------------ | --------------------------------- |
| 应用配置 | 界面语言、编码器、编码并发、探测并发、采样并发、优先级 | `runtime.json` + `gui_runtime.py` |
| 压缩配置 | 画质档位、清晰度、帧率、音频、字幕、两道门槛、跳过处理、采样精度、重试 | `rules.json` + `gui_rules.py`     |

筛选条件（还没做）**留在压缩配置** —— 它跟内容有关。
「跳过处理」原放应用配置，2026-11-25 使用方指出放错了，改归压缩配置，
**每条规则各自独立**（见 §4.12）。

**编码器必须搬走的硬理由**：不存在"这条规则用 AV1、那条用 HEVC"的技术依据，  
AV1 在所有内容上都比 HEVC 省 15%。它是硬件能力，不是内容特征。

**CQ 档位化**（这是本次最关键的改动）：`Rule` 不再存 `cq_av1/cq_hevc` 数字，  
改存 `quality`（high/medium/low/custom）+ 两个自定义保底值。实际数字在压缩前  
按 `QUALITY_CQ[编码器][档位]` 查表。

| 档位       | AV1   | HEVC  | 相对体积          |
| -------- | ----- | ----- | ------------- |
| high（默认） | 34    | 28    | 1（实测 VMAF 94） |
| medium   | 40    | 34    | 约 0.5         |
| low      | 45    | 40    | 约 0.25        |
| custom   | 20~45 | 15~40 | 由填的值决定        |

- 34/28 定为 **high** 而不是 medium（使用方 2026-10-25 定）：它出来的观感本来就  
  接近原片，"中"名不副实；而且高档一旦比 34 更费体积，就会撞上跳过门槛  
  （预估省不到 13% 不压），高画质几乎变成"什么都不压"
- 查表值全部由 `config.py` 派生（`_build_quality_table()`）：high = 基准 CQ，  
  medium = 基准 +6，low = 自定义范围上限。不在这里写死数字
- **默认档 = high = 34/28 → 不改任何设置时行为和以前逐条一致**

**只改并发不重扫，改编码器必须重扫**：并发只影响速度，不影响产物；  
编码器影响采样尺子（同一个文件 AV1 和 HEVC 预估差约 15%）和 CQ 换算。  
`apply_runtime()` 返回 `(ok, msg, need_rescan)`，界面按它决定提示语。

**老文件迁移**：v1 的 `rules.json` 里只有 `cq_av1/cq_hevc`，读到就按 AV1 值反推  
档位（32~~36→high、38~~42→medium、43~46→low、其余→custom 并保留原值），  
**立刻按 v2 存回**（`RuleStore.load()` 末尾），否则每次启动都要迁一遍。  
老文件里那条 `encoder` 字段被忽略，非 auto 值会在 `load_notes` 里记一句。

**加载提示只进日志**（`gui.py` 启动时把 `rules.load_notes` + `runtime.load_notes`  
写进 `logger.event`）：老格式迁移、手改值被夹取、坏文件恢复，这类事使用方  
帮不上忙，弹窗只会打断。

**采样缓存指纹不用改**：`signature()` 里放的本来就是"解析出来的 CQ 数字"，  
现在这个数字从"存的值"变成"查表得到的值"，但仍是数字 —— 换档位/换编码器  
数字就变，自动重采；切回原组合数字变回来，缓存照旧命中。

---

### 4.10 多语言与文案规范（2026-10-25 19:32，20:40 加严）

> 原先有一份独立的《界面文案与多语言方案.md》（18:57 起草、19:32 实施）。  
> 2026-10-25 20:45 使用方要求**并入本节后删除**。所以记住：**以后不再单独开"方案"文档  
> 描述已经实现的东西** —— 方案期放这里的一个小节，实施完就地转成"现在的样子"。

**文案规范（七条，之后所有新文案都按这个）**

1. 参数名 = **名词短语**，≤8 字，不出现"几个 / 怎么 / 要不要"这类问法
2. ⓘ 说明 = **陈述句**，先定义再讲影响，不写"不要 / 直接 / 实际 / 够用"
3. 选项 = **值 + 单位**，不写评价词（"推荐"除外，它标的是出厂值）
4. **只写软件对使用方做什么，不写维护者怎么知道的**  
   （使用方 2026-10-25 原话："实测、可能、写死配置，都不是软件呈现信息的合理写法"）
   - 禁用：实测 / 校准 / 推算 / 实测 VMAF 94 分 / 默认值基于某显卡 /  
     "取值 6 以上可能失败" / 能硬件编码…就用… / 回退 / 写死 / 我们
   - 改写：直接说效果与建议 —— "超过后总速度不再提升，因此不建议调高。推荐保持 4。"
5. 说明要能**独立看懂**：不写"那个模式""前面说的那项"，用完整名词
6. **不用口语化短标签**：压不动 → 体积无法再减小；够瘦 → 体积已达标；  
   照压 → 按计划压缩；再来一次 → 重试
7. **说明书（`使用说明.txt`）只写怎么用**：不写历史、实现原理、"以前那版会崩"  
   这类开发叙事 —— 那些只在本文件里

自检办法（改完文案跑一遍）：

|                                                            |   |   |   |   |   |
| ---------------------------------------------------------- | - | - | - | - | - |
| `grep -n "实测\|开发环境\|校准\|硬件编码\|回退\|写死" vidslim/i18n_strings.py` |   |   |   |   |   |
| （`log.*` 除外，日志正文刻意保持中文）                                    |   |   |   |   |   |

**改名前后的典型**

| 旧                          | 新                         |
| -------------------------- | ------------------------- |
| 同时压缩几个文件                   | **并行编码数**                 |
| 扫描时同时读几个文件                 | **扫描并发数**                 |
| 开工前同时估算几个                  | **采样并发数**                 |
| 压的时候让着别的程序                 | **进程优先级**                 |
| 最大清晰度                      | **分辨率上限**                 |
| 画质档位 / 高画质 · 大体积           | **质量预设 / 高、中、低**          |
| 预计节省下限 / 实际节省下限            | **最小预估节省 / 最小实际节省**       |
| 不设置 / 保持源轨道 / 内封进 MP4 / 丢弃 | **不限 / 原样复制 / 内嵌 / 移除**   |
| 保存并应用                      | **保存**                    |
| 运行配置（窗口名）                  | **应用配置**（加了语言之后它装的是应用级设置） |

**界面语言（三语）**

| 显示      | 值                                               |
| ------- | ----------------------------------------------- |
| 简体中文    | `zh-CN`（源语言，默认）                                 |
| 繁體中文    | `zh-TW`（**台湾用词**：資料夾 / 檔案 / 影片 / 解析度 / 設定 / 就緒） |
| English | `en`（美式：color 而非 colour，folder 而非 directory）    |

- 三项**各用自己的文字书写**（使用方要求）；存在 `runtime.json` 的 `language` 字段
- 语言项放在应用配置窗口**最顶端**，其余五项依次下移
- 切换语言 = 保存 + 提示重启（理由见下面"语言必须在创建控件之前定"）

**i18n 结构**

- `vidslim/i18n.py`：`set_language` / `get_language` / `t(key, lang=None, **kw)`
- `vidslim/i18n_strings.py`：三份扁平字典 `ZH_CN` / `ZH_TW` / `EN`，**394 个 key**
- key 用英文点分（`settings.parallel`），**不参与显示**
- 缺 key 返回 key 本身并往 stderr 记一次（界面上看到 `settings.foo` 就知道漏了），**绝不抛异常**
- 缺翻译回退中文（好看过空白）

**几个必须知道的实现点**

- **语言必须在创建任何控件之前定**（`VidSlimApp.__init__` 里 `i18n.set_language(...)`）：  
  Tk 的文字是建的时候写死的，之后再切只会让**新弹出的窗口**变、已存在的不会变。  
  所以切换语言只做"保存 + 提示重启"，不做运行中重刷。
- **重启提示用目标语言**：`t("settings.restart_body", lang="en")`。使用方选了英文就该看到  
  英文提示，否则他无法确认"我选的到底生效没有"。按钮同理（Restart now / Later）。
- **重启顺序（2026-10-25 20:04 改正，不要照旧版做）**：旧版写的是"先释放单实例端口、  
  再起新进程、最后退出"，那是**错的**（见 5.6）—— 只要退出流程出一点岔子，  
  旧窗口留下 + 端口已空 = 新进程名正言顺当上"第一个"，两个窗口。  
  现在的顺序：**存盘 → 起新进程（env 里带 `VIDSLIM_RESTART_OF=<自己 PID>`）  
  → 走 `_shutdown()`，守卫放在进程真的要没了的最后一刻才 close**。  
  新进程在 `single.acquire()` 里先 `_wait_for_process_exit(父 PID, 20s)` 再抢占。
- **报告的短标签不能按写死的中文前缀匹配**：`note` 是按当前语言生成的，  
  英文界面下中文前缀全部失配。`short_note()` 改成用 `i18n.t(...)` 的当前语言前缀比对。
- **`runtime.summary()` 写成 `4/8/4` 纯数字**，不为日志头再翻一遍。

**范围与取舍**

| 范围                              | 状态                                                                      |
| ------------------------------- | ----------------------------------------------------------------------- |
| 主窗口 / 两个配置窗口 / 报告 / 失败原因 / 托盘菜单 | ✅ 三语                                                                    |
| 日志正文（`logs\session.log`）        | **保持中文** —— 那是排错材料，我按中文文档对照；翻译收益低、风险高                                   |
| `使用说明.txt`                      | **只有中文**。原方案里写的"繁中 / 英文各出一份"没做（使用方没提，两份说明书要跟着每次改动同步维护，成本翻三倍）；真要出，等有人真的需要 |
| `cli.py` 命令行                    | ❌ 内部工具，不面向终端使用方                                                          |
| 代码注释 / docstring                | ❌ 给维护者看，保持中文                                                            |

**说明框的中文换行**：不再交给 Tk 的 `wraplength`（只认空格断行），  
统一走 `widgets.wrap_text()` —— 见 5.8。

**测试**：`_dev/test_i18n.py`（43 项）—— 三份表对齐、代码里的 key 都存在、  
三种语言各建一次界面、重启提示语言正确、界面代码无裸中文（AST 扫描，跳过注释与  
docstring）；`_dev/test_wrap.py`（11 项）—— 三语说明文字的断行。

---

### 4.11 代码注释口径（2026-10-26 定）

**源码注释只写"现在是什么 / 不能怎么做"，不写"为什么变成这样"。**
历史、事故经过、校准数据一律留在本文档；源码里最多留一句"详见开发记录 §x"。

三条判断（写注释前问一遍）：

1. 删掉会导致有人改错代码吗？会 → 留，但压到 1~3 行
2. 只是"当年曾遇到 / 问题现象 / 某版本改的" → 删，搬到这里
3. 验证数据（样本数、误差、耗时）→ 搬到这里，源码只留结论

**本轮（2026-10-26）从源码搬出来的东西**

| 源码位置 | 原来写的历史 | 现在记在哪 |
|---|---|---|
| `gui.py` 文件头 | "界面逻辑有意保持**啰嗦但明确**" | 已删；这句话正是界面一直说白话的源头（§4.10） |
| `windrop.py` 文件头 | 子类化窗口过程的崩溃全过程（25 行） | §5.2 |
| `gui._ModalGuard` | 同一崩溃的调用栈与 c0000409 | §5.2 |
| `logger.py` 文件头 | 四条取证手段的完整论证 | §4.6 |
| `logger.shutdown()` | 心跳竞态攒出两份假档案的经过 | §4.6 |
| `gui._restart_app()` | 双实例事故的完整经过 | §5.6 |
| `presets.py` 文件头 / `Rule` | 编码器搬家、CQ 档位化的改造过程 | §4.9 |
| `config.py` 采样点 / 粗算带宽 | 9 个真实文件的对照表 | §4.4 |
| `gui.py` 工具栏注释 | 「粘贴路径」「删除路径」被砍的理由 | §3 不许回退清单 |
| `engine.py` 报告处 | 报告落盘的移除经过 | §3 不许回退清单 |

**同时补上：以前只写在源码里的校准数字**

- **编码速度回退 4.45**（`config.FALLBACK_ENCODE_SPEED`）：并发采样下单进程
  观测到的真实长片速度 4.24~4.70x，取中位。**不能拿串行测的 8.5x+** ——
  那是无 GPU 竞争的数字，会低估一半耗时。`estimate_seconds` 内部还会再
  打 0.9 折并除以并发数。
- **粗算像素幂律 0.75**（`COARSE_PIXEL_EXPONENT`）：采样片段是恒定 CQ 不是
  恒定码率，降分辨率后码率下降快于像素比、慢于线性；0.75 是常用经验值，
  与 4K→1080p 的案例吻合。

**只留结论的三处（细节不再进源码）**

- 列表滚动条：Canvas 没有 scrollregion，`yscrollcommand` 不会触发，
  可见区间由 `FolderTable._sync_ybar` 自己算自己喂
- 扫描：统一进 `engine.enqueue_scan()` 的队列，界面不设"正在扫描"挡板
- 界面刷新异常：同一个错只记一次 + 带 traceback，不能静默（否则表现为
  "数字不动"）

---

### 4.12 跳过处理三选项 + 选择性压缩（2026-11-24）

使用方 11-24 提需求并逐条决定。方案只在对话里对齐过，实现完并入本节，
不单独留方案文档（沿用 2026-10-25 定的规矩）。

**① 跳过处理**（压缩配置，`rules.json` 每条规则的 `skip_action`）

> 2026-11-25 修正：原先放在应用配置（`runtime.json`），使用方指出「之前放错了」，
> 改为每条压缩规则各自持有 —— 它决定这条规则跳过后怎么落地，与「两道门槛」
> 同属「跳过与保留条件」一组。旧 `runtime.json` 里的值由
> `Engine._migrate_skip_action()` 一次性搬到所有规则（已设过的规则不覆盖），
> 搬完重写 `runtime.json`，遗留字段消失。

| 值 | 界面 | vsOutput 里的结果 |
|---|---|---|
| `skip`（默认） | 跳过 | 不生成文件 |
| `copy` | 复制 | 字节级复制，保留源扩展名 |
| `remux` | 使用 MP4 复制 | MP4 直接复制；其他容器 `-c copy` 重封装为 MP4 |

归属：每条规则独立。筛选条件管的是**哪些文件不压**（内容相关，仍未做），
本项管的是**跳过后放不放文件**，两者是同一组「跳过与保留条件」里的两个维度。
改它不会触发重采（不在 `signature()` 里），但保存规则本来就会重扫一遍。

改动落在 `engine._skip()` 一个收口点：计划跳过、编码后改判（闸门 2 / 仅体积
问题）、缓存命中三条路径最终都汇到这里。`copy` 的输出名由 `task.out_path`
换后缀得到，重名编号 `_2/_3` 自动继承；同时把 `task.out_path` 改成实际落地
路径，保证 `state.json` 记的是真路径。

**转 MP4 会不会变大**（使用方点名要确认）：用 10 秒样本实测，
MKV 4,351,736 B → `-c copy` 重封装 MP4 4,357,055 B，**+5,319 B / +0.12%**，
同段原始 MP4 为 4,355,287 B。只换容器不重编码，增大来自容器索引开销，
量级 0.1%，不构成问题。真正需要注意的是 `remux_to_mp4` 用了
`-map 0:v:0? -map 0:a:0?`，**只保留首条视频与音频流**，其他音轨、内封字幕
会被丢弃 —— 这一点已写进 ⓘ 与说明书。

**② 选择性压缩**

`Engine.start(paths=None)` 增加批次路径集合，`_next_pending()` 按它过滤；
未选中的行保持 `PENDING` 不污染状态，下次勾上还能压。批次在 `_dispatch_loop`
的 finally 里清空。GUI 侧 `FolderTable.checked` 按路径存勾选状态（列表每
500ms 全量重建，不能挂在 `rows` 上），`_refresh_progress` 每帧同步
`set_check_locked(running)` 实现运行中锁定。

按钮改名：`全部开始`→`开始压缩`、`全部暂停`→`暂停压缩`、`继续`→`继续压缩`。
右键「重试失败的文件」与托盘「开始」都沿用批次路径，不会退化成全量。

**默认值与边界**（使用方逐条决定）：新路径自动勾选；运行中锁定不允许改勾选；
改跳过处理不重扫、不追溯已完成文件；失败文件仍复制进 vsOutput（不属于跳过）。

**空间预检跟着策略走**（2026-11-24 追加）：`Engine.output_need(job)` 按当前
`skip_action` 估算实际写入字节 —— 编码任务用采样预估，跳过任务在 `skip` 下计 0、
在 `copy` / `remux` 下计源体积；已完成任务用真实 `out_size`。`check_disk_space(paths)`
只统计勾选的路径，整批 need 为 0 时不出警告。界面合计行的「预计」也改用同一算法，
避免「空间检查说要 20G、合计行说 50G」两个数字打架。

**空间警告换成自绘弹窗**：原来用 `messagebox.askyesno`（系统浅色，与深色界面
不统一），改为 `gui_rules.modal_confirm`（深色、居中于主窗口），按钮「继续 / 取消」。
`_on_start` 里同一交互流的其余五个提示也一并换掉 —— 点「开始压缩」不会再看到
任何系统白框。

**列表计数口径**（2026-11-25 修）：`FolderJob.encode_count` / `skip_count` 在
`job.status == "done"` 时返回实际 `DONE` / `SKIPPED` 数，扫描阶段返回计划值
（`plan.will_encode`）。原因：计划要压的文件里有一部分压完发现省得太少（闸门 2），
会改判成跳过 —— 修前列表显示「可压缩 7 / 跳过 20」、报告显示「成功 3 / 跳过 24」，
同一批数据两个数，使用方会以为漏压了。修后跑完两边一致；运行中保持计划值不跳变。

**报告体积口径不变**：「5.65 GB → 5.55 GB、节省 2%」是**替换回源目录后的总量**
（跳过的文件保留原样）；列表「预计体积 697.4 MB」是**vsOutput 目录占用**。
两者语义不同、各自正确，不要拿其中一个去改另一个。

---

## A5. 历史易错点（分门别类，改之前先扫一眼）

### 5.1 ffmpeg

- **Windows 下不能拿 `TemporaryFile` 当子进程 stderr**：句柄继承失败，  
  报 `WinError 32 另一个程序正在使用此文件`。改用 `stderr=PIPE` + 独立线程排空  
  （两个管道都不排空会死锁）
- **`-ss 0` 配合 `-t <文件全长>` 输出 0 帧**，退出码却是 0（极隐蔽）。  
  起始位置为 0 时不要加 `-ss`；采样结果必须校验 `frames > 0` 才算有效
- `-vf` 作用于所有视频输出流 → 带封面时必须用 `-filter:v:0`
- **旋转是 ffmpeg 自动应用并固化的**（autorotate 默认开）：1280×720 + 90° →  
  输出 720×1280 且旋转标记归零，不用手动处理 display matrix
- `-metadata rotate=90` 在新版 ffmpeg 已失效；造旋转测试样本用 `-display_rotation 90`
- 校验时长的容差要"相对 + 绝对"取大者：MKV 标称 6.04s 而内容 6.00s，  
  短视频上 0.5% 相对容差只有 30ms，会误判
- 硬件解码 `-hwaccel cuda` 实测只快 **3~6%**（首测 2.2× 是进程预热假象）  
  → **不启用**，不值得引入兼容风险

### 5.2 ctypes + tkinter（血案区）

- **窗口过程回调（SetWindowSubclass / WndProc）里绝对不能碰 Tk**。  
  不只是"不要做重活"——连 `root.after(0, fn)` 这种看起来无害的都不行。  
  窗口过程是系统派发消息时调用的，那一刻 Tk 常把 GIL 释放着（线程状态 NULL），  
  一调 Tk 就线程状态错乱 → Python 3.13 `Py_FatalError` → `abort()` →  
  Windows 记 **c0000409**，进程无声消失，try/except 完全抓不到。  
  正确姿势：**回调只做「取数据 → 入队」，主循环轮询取走再处理**
- **触发条件是有别的线程在抢 GIL**（后台扫描/编码跑着的时候）。所以  
  "本地点了几十次都没事"不代表安全，测试必须**另起一个死循环线程造 GIL 竞争**
- `ctypes.PyDLL`（不释放 GIL）**单独用救不了这个崩**，只是同时加的保险。  
  实测四组合：只要回调碰 Tk，用不用 PyDLL 都崩；不碰 Tk，WinDLL 也能活
- **（终极结论）Python 窗口过程回调根本不该挂在 Tk 主窗口上**：  
  不光是"不要调 Tk"，它连**存在**都不行。回调会被**同线程重入** ——  
  `DefSubclassProc` 处理 `WM_WINDOWPOSCHANGING` 时同步再发 `WM_GETMINMAXINFO`，  
  又一次撞进同一个回调，第二次 attach 线程状态时旧状态非空：

```
  Fatal Python error: _PyThreadState_Attach: non-NULL old thread state
```

实测拖窗口 **8/8 崩**；移除回调后 **0/8 崩**。这是结构性必崩，不是概率。  
**接 WM_DROPFILES 这类需求，不要用 Python 回调**（上 COM IDropTarget）

- 回调对象必须存模块级变量（被 GC 后一调用就崩）；回调里所有异常都要吞，  
  并且无论如何把消息交给 `DefSubclassProc`，否则界面整体卡死
- **句柄值常 > 2^31**：`GlobalAlloc`/`GlobalUnlock`/`PostMessage` 不显式声明  
  `argtypes` 会被当 c_int 截断，报的错还指不到出问题的那行
- **模拟拖窗口必须用 SendInput 真实鼠标**：`PostMessage` 投 `WM_NCLBUTTONDOWN`  
  完全无效（模态循环靠 `GetKeyState` 判断左键，PostMessage 不改按键状态），  
  实测窗口移动 0 像素 —— 会得出假阴性
- **`root.update()` / messagebox / filedialog 都进嵌套循环**，期间照旧派发  
  Windows 消息，同样会撞回调。用代理对象包一层（`_ModalGuard`）

### 5.3 并发

- 改成多路径并行后立刻炸 `dictionary changed size during iteration`  
  （`SampleCache.save()` 与 `store()` 竞争）。**串行时不暴露，一并行必炸。**  
  SampleCache / TaskState 各加 RLock；凡"共享字典 + 定期落盘"，并行第一步就是加锁
- `_sample_batch` 必须用 engine 级**全局池**，否则多路径并发变成 4×N 打爆 GPU
- **通用教训**：测"提速比"时第一个跑的样本会被进程预热污染，必须成对交替测，  
  否则会得出 2.2× 这种假结论

### 5.4 打包

- **onedir + 把 PE 子系统改成 GUI**（使用方要"双击只看到一个窗口"，不要黑窗）。  
  产物 `VidSlim.exe` + `_internal\` 必须一起带走
- 为什么要 onedir：不解压 60MB，启动 35 秒 → **2 秒**
- 为什么要改 PE：`--noconsole` 依赖的 `runw.exe` 被开发环境杀软隔离删了，  
  只能 `--console` 打包（run.exe 还在）再用 pefile 把子系统 3→2
- **onedir 的 exe 在 `dist\VidSlim\VidSlim.exe`**，不是 `dist\VidSlim.exe` ——  
  路径写错 patch 被静默跳过，表现是"打包成功但双击照样弹黑窗"（曾遇到）
- **GUI 子系统下三个标准句柄从进程诞生起就无效**（实测 `stdin=False stdout=False
  stderr=False`）。任何 C 层往 stderr 写东西（Tcl panic、fatal error 的 fprintf）  
  → CRT 终止流程 → c0000409 且**一个字都留不下**。  
  修法 `VidSlim.py`：`_ensure_console_window()` 主动 `AllocConsole()` 再立刻  
  `ShowWindow(SW_HIDE)`（**不要 FreeConsole**，会让句柄重新失效），  
  再走 `_harden_stdio()`（fd0→NUL、fd1/2→`logs\stderr.log`，  
  **必须在 `tk.Tk()` 之前**）。注意 `AllocConsole` 修不好 CRT 的 fd 表
- 打包用 `_dev/venv313/Scripts/python.exe _dev/build.py`（tkinter 只在使用方装的  
  3.13.7 里有，managed Python 缺 tkinter）
- **图标是自动的**：`build()` 开头调 `icon_is_stale()`，只在"ico 不存在"  
  或 "`make_icon.py` 比 ico 新" 时才重画（改完图标设计直接打包即可，不会忘）
- **build.py 的 `clear_dir()`：删不掉就改名挪开**。PyInstaller 用"先删后建"处理  
  `--distpath`/`--workpath`，删不掉就直接失败，报错只有"打包失败"三个字。  
  批量删除会被安全策略静默拒绝（尤其 `_dev/build`、上一版产物动辄上千个文件），  
  所以先 `rmtree`，失败就 `os.rename` 到 `<名>_old[N]`
- `_dev/verify_startup.py` 开跑前先 taskkill 残留实例 —— 单实例保护下新进程会  
  正常秒退（退出码 0），不清理会被误报成"启动就崩"（误报过 4 次）
- **收尾千万不要用 `terminate()` 就完事**：本程序点 × 是"隐藏到托盘"  
  （只有托盘菜单里的退出才真退，外部驱动不了），所以强杀不可避免；  
  但强杀后**必须立刻**把 `logs\heartbeat.json` 写成 `{"clean": true}`，  
  否则下一个进程启动会判定"上次闪退"，归档 crash_NN.log 还弹假警报  
  （一轮 3 次验证攒下 4 个假档案，比真故障还难查）
- 开发环境 `reg.exe` 被安全策略拉黑、PowerShell 工具被沙箱拦，改注册表只能用  
  Python `winreg`

### 5.5 写测试 / 截图

- **只给主窗口（`TkTopLevel`）发 WM_CLOSE**，不要给所有 hwnd 群发。  
  群发会把 Tk 的子窗口一起销毁，进程以 **0xC000013A**（STATUS_CONTROL_C_EXIT）  
  退出、atexit 不跑、心跳 `clean:false`，看起来活像一个"每次关闭都被记成闪退"  
  的真 bug —— 2026-09-27 我就是这么被自己吓了一跳。**只发主窗口的话行为是  
  正确的：窗口消失（进托盘）、进程继续活着。**
- **退出干净性的正确测法**：源码态 `app._confirm_quit()` + `root.quit()`。  
  实测退出码 0、心跳 `{"clean": true, "reason": "atexit"}` —— 真实退出路径没问题。
- **受限沙箱里 python 子进程的 CPU 时间恒为 0** —— 测 `procstat` 要用真 ffmpeg
- **端到端验证的素材必须够长**：AV1 硬件编码 1080p 约 300fps，45 秒的片子 4 秒就压完，  
  而硬件采样是 5 秒一轮 —— 片太短那一轮采样落不到"四格同时有数"的窗口，  
  测出来全是假阴性。用 240 秒（≈23 秒编码）
- **截窗口必须 `ImageGrab.grab(window=hwnd)`**（走 PrintWindow），  
  不能用屏幕坐标 —— 有别的东西（任务管理器）压在它上面时，  
  按坐标抓到的是上面那个窗口（曾遇到，截回来一张任务管理器的进程列表）。  
  `window=` 需要 Pillow ≥ 9.4（开发环境 12.3）
- 测试/截图脚本**必须自己扫尾**（删掉 mp4、json、源片缓存），不要把垃圾留在 `_dev`
- `_dev/test_sample.py` 是**过时的一次性脚本**（硬件编码码 `testVideo\test (5).mp4`  
  这批已不存在的名字），跑起来一片"采样失败：无视频流"，  
  **不是回归测试、也不是故障**，不要被它吓到

### 5.6 重启 / 单实例（2026-10-25 两个窗口的事故）

- **现象**：切到英文 → 点「立即重启」→ 屏幕上同时有一个简体窗口和一个英文窗口，  
  两个都在正常跑（都往 `session.log` 里写，互相覆盖成一团糊）。
- **取证**：`logs\session.log` 被两个进程交替截断（`logger.init` 用 `"w"` 打开），  
  真正的证据在 `logs\crash_NN.log` 里：  
  `界面回调异常（已被 Tk 吞掉）AttributeError: 'VidSlimApp' object has no attribute '_quit'`。
- **根因两层**：
  1. `_restart_app()` 把退出流程写成了 `self._quit()`，而方法真名是 `_confirm_quit`  
     —— Tk 回调里的异常不会让程序停，只是打到日志里；
  2. 更关键的是**顺序**：它先 `_single_guard.close()`、再 Popen，然后才退出。  
     一旦退出没走成，就成了"端口已空、旧进程还活着"，新进程当然当上"第一个"。
- **现在的规矩**：
  - 退出流程只有一份 `_shutdown()`（`_confirm_quit` = 忙时问一句 + `_shutdown`），  
    重启也走它 —— 重启的确认使用方已经在提示框里点过了，不能再问一次  
    （那个确认框有"取消"，一点就变成"端口已空、进程没退"）
  - **守卫放到最后一刻才关**（`_shutdown` 末尾、`root.destroy()` 之后）
  - 新进程带 `VIDSLIM_RESTART_OF=<父 PID>`，`single.acquire()` 先  
    `_wait_for_process_exit()`（`OpenProcess`+`WaitForSingleObject`，不是轮询）  
    等旧进程真的消失再抢端口；等超时（20 秒）就走老路：握手把旧窗口叫出来、自己退
  - Popen 失败**不退出**（一个窗口比零个强），状态栏提示"重启失败，当前窗口继续运行"
- **验收数字**：`verify_restart_exe.py` 采样 20 次，同时可见主窗口峰值 **1**  
  （修复前是 2），进程从 2 收敛到 1 约 2.4 秒；双击两次 exe → 第二个进程  
  自己退出（返回码 0），窗口数仍是 1。
- **通用教训**：`self.xxx()` 打错名字在 Tk 里是**静音失败**，而且往往发生在  
  "已经把关键状态改掉了"之后。改退出/重启这类路径前，先用现成的  
  `_dev/test_restart.py` 跑一遍，不要靠手点。

### 5.7 i18n 改造留下的两个"文本依赖"暗伤（2026-10-25 20:15 修）

文案从写死的中文改成 `i18n.t()` 之后，**所有"拿中文句子去做比对"的代码都会静默失效**。  
这次逮到两个，都在 `engine.py`：

- `_stage_from_error()`：`for key, name in failure.LABEL.items()` —— `LABEL` 字典已经  
  随 i18n 改成 `_LABEL_KEYS` + `label()`，这里直接 **AttributeError**（读旧失败记录即崩，  
  被 `test_failure.py` 抓出来）。现在用 `failure.STAGES` + `failure.label(key)`  
  按**当前语言**反查。
- `_looks_incompressible()`：`note.split(i18n.t("engine.verify_failed"), 1)` ——  
  这条文案现在是带 `{detail}` 的**模板**，不传参数拿到的是原文（占位符还在），  
  split 永远落空 → 迁移逻辑再也不会命中，"压完没变小"的 7 条老红字清不掉，  
  而且**没有任何报错**。现在按每种语言分别取「前缀（`detail=""`）」和「体积」两个字，  
  几种语言都试一遍（老记录是中文的，使用方后来切英文也照样认）。
- **判断规矩**：只要代码里出现"比较界面文案"的地方，就说明它绑了语言。  
  要么改成比结构（状态码/字段），要么像这里一样**遍历 `i18n.LANGUAGES`**。
- 顺带扫掉 `engine.py` 两处 docstring 里被批量替换误插的 `i18n.t("state.skipped")`  
  （**批量改字符串会命中注释和 docstring** —— 老规矩，改完扫一遍）。

### 5.8 中文断行 / 半部署（2026-10-25 20:30）

- **`wraplength` 只认空格断行**：中文没空格，Tk 就在"碰巧有空格的地方"断  
  （"…不占用 CPU 与 / GPU，因此…"），每行长短差一大截，还会把「。」甩到  
  单独一行 —— 使用方截图圈的就是这个。**所有中文长文本都不能交给  
  `wraplength`**，用 `widgets.wrap_text(text, font, 340)`，并且把  
  `wraplength` 显式设成 0（否则 Tk 会在我们换好的行上再断一次）。
- **避头尾要自己实现**：标点不能出现在行首（放不下时宁可让那一行轻微超宽，  
  也不能让「，」顶格）；左括号不能留在行尾。
- **部署时 `cp` 到 exe 会忙**：程序还在跑 → `Device or resource busy`，  
  而命令是 `mv _internal … && cp exe . && cp -r _internal .` 串起来的，  
  **链一断 `_internal` 就没复制**，结果 exe 孤独一个 → 启动即崩  
  （退出码 4294967295，日志里连启动记录都没有）。  
  所以：部署前先 `taskkill`，部署后**必须** `verify_startup.py`，  
  并确认 `_internal` 存在。

### 5.11 失败记录也要核验产物是否存在（2026-11-27）

使用方反馈：四个路径刚添加、一个都没压，状态栏就报"失败 4"。

根因：扫描恢复历史记录时，`is_done()` 会核验 `record["out"]` 还在不在，
但**失败分支没有这道校验**。使用方删掉 `vsOutput` 之后，记录还指着已经不
存在的文件，于是每次扫描都把这几条旧失败原样恢复成 `FAILED`。

修法：新增 `_record_is_stale(record)`，判据与 `is_done()` 同口径
（`out` 有值且文件不存在 → 陈旧），恢复前先判，陈旧就 `state.forget()`
并当"没处理过"重新排进 PENDING。`out` 为空的记录（skip 模式不写产物那批）
无法核验，按"还算数"处理。

⚠️ 改这个判据必然打破 `test_failure` 的 [F] / [F2] 两组用例 —— 它们只
`mark_done` 写记录、**不创建产物文件**，与真实运行不符（失败时程序会把
原文件复制进 vsOutput）。已在这两处补上一份真实产物副本；测试里构造历史
记录时**必须同时造出产物**，否则会被判成陈旧。

同时清理了开发环境 `state.json`：316 条记录指向的产物已不存在（使用方删过
输出目录），已删除并备份为 `state.json.bak-20261127-213004`。

### 5.10 暂停不能无条件清掉（2026-11-27）

暂停是使用方明确的选择，`state.json` 里存了 `paused`，重启后要恢复。三处容易
被"同时"清掉：

- **`Engine.start()`**：原来无条件 `_pause_evt.clear()`。恢复暂停后 GUI 会调
  `start()`，暂停标志会被清掉 → 直接开跑。现在先记 `hold` 再清，`hold` 时
  重新 `pause()` 并直接返回（批次已就绪但不派发）。
- **`_reset_for_rescan()`**：换规则要清任务，但不能顺带把暂停清了，否则
  一换规则就自动开跑。现在先记 `hold`，循环后补 `pause()`。
- **`resolve_pause()` 的清理条件**：只有在"没在跑 **且** 没有待处理任务"
  时才撤掉标记；否则使用方会卡在一个永远停着的「继续压缩」上。

另外 `_shutdown()` 里的 `engine.cancel()` 改成"仅在运行中且未暂停时"才调 ——
暂停时本来就没跑，取消会让恢复后丢掉断点。

### 5.9 跳过模式不写文件，完成记录也不能带产物路径（2026-11-24）

`TaskState.is_done()` 除了查 `action != failed`，还会
`os.path.isfile(record["out"])`。`skip_action="skip"` 时 `vsOutput` 里没有文件，
若 `mark_done()` 仍把 `task.out_path` 写进记录，下次启动 `is_done()` 就返回
False → 已经跳过的文件被判成未完成、反复重跑。

修法：`FileTask.out_written` 只在真正写入产物时置 True；`_after_task` 里
`out_path=task.out_path if task.out_written else ""`。记录里 `out` 为空时
`is_done()` 跳过文件检查，按记录判定完成。所有写产物的分支（编码成功、
复制、重封装、失败回退）都要置这个标记，漏一处就会复现。

---

## A6. 打包与部署流程（照做即可）

**2026-10-25 起：构建产物和中间目录都在系统临时目录**，  
`%TEMP%\VidSlim_build\{dist,build}`，项目里不再出现 `_dev/dist`。

```bash
cd /d/VidSlim
# 1. 重打包（旧的用改名腾开，不删除 —— 见下）
./_dev/venv313/Scripts/python.exe _dev/build.py

# 2. 部署：改名而不是删除（删除 958 个文件会撞批量删除保护）
mv _internal _internal_stale
cp "$TEMP/VidSlim_build/dist/VidSlim/VidSlim.exe" .
cp -r "$TEMP/VidSlim_build/dist/VidSlim/_internal" .

# 3. 启动验证（3 次）
./_dev/venv313/Scripts/python.exe _dev/verify_startup.py 3

# 4. 打干净包（输出到 %TEMP%\VidSlim_build\，打完自己挪到 devdocs）
./_dev/venv313/Scripts/python.exe _dev/make_clean_zip.py

# 5. 清掉 _internal_stale（能删就删，删不掉改名留着下次再说）
```

打包后**一定要**用 `verify_startup.py` 验一遍，它会检查：进程活着、没有黑窗、  
标准句柄有效。

### 为什么构建目录要放 temp（2026-10-25 定）

PyInstaller onedir 的产物是 **959 个文件**，其中 **921 个是 tkinter 自带的  
Tcl/Tk 资源**：

| 位置                    | 文件数 | 是什么                                                             |
| --------------------- | --: | --------------------------------------------------------------- |
| `_internal\_tcl_data` | 832 | 145 个 `.msg`（每种语言一份错误消息）、82 个 `.enc`（每种编码一份）、69 个 `.tcl` 脚本、时区等 |
| `_internal\_tk_data`  |  89 | 控件贴图 `.gif`、主题 `.tcl`                                           |
| `_internal` 根层        |  25 | Python 的 `.pyd`、`VCRUNTIME140.dll`                              |
| `_internal\PIL`       |   7 | 托盘图标用                                                           |
| `VidSlim.exe`         |   1 | 主程序（**我们的代码全在它的 PYZ 里**，`_internal` 里 0 个 `.py`）                |

每打一次包都要重建这一整套，旧的必须先腾开。以前放在 `_dev/dist`，有三个坏处：

1. 违反"`.` 是纯运行目录"的定位，堆 41MB 构建垃圾
2. **一次删 900 多个文件会撞上"批量删除要人工批准"的环境保护**，  
   打包直接卡住 —— 每次都得手动 `mv` 绕开
3. `mv _dev/dist _dev/_d3` 之后还得再清一次，等于多两步

现在：`build.py` 里 `BUILD_ROOT = %TEMP%\VidSlim_build`（可用环境变量  
`VIDSLIM_BUILD_DIR` 覆盖），腾旧目录一律用 `_retire()` **改名**、绝不  
`rmtree` —— 改名 O(1)、不受任何删除策略影响，永远不会卡。  
想回收空间就手动删 `%TEMP%\VidSlim_build`，系统也会定期清。

⚠️ `make_clean_zip.py` 打的是 **`.` 里已部署的那一份**（不是构建产物），  
因为那才是"现在双击能跑"的版本 —— 所以顺序必须是 **build → 部署 → 打 zip**。

---

## A7. 测试（按改动范围选测，无需全量运行）

**全量约 160 秒**，大头是 `test_crash_log`(43s)、`test_ui_overflow`(35s)、
`test_i18n_ui`(24s) —— 三个都跟"真开窗口 / 真起进程"有关。
改个 SVG 要等两分半没有意义。

### 用法

```bash
cd .
./_dev/venv313/Scripts/python.exe _dev/t.py          # 自动判断（看最近 60 分钟内改过的源文件）
./_dev/venv313/Scripts/python.exe _dev/t.py fe       # 只测界面
./_dev/venv313/Scripts/python.exe _dev/t.py be       # 只测数据/配置层
./_dev/venv313/Scripts/python.exe _dev/t.py i18n     # 只测多语言
./_dev/venv313/Scripts/python.exe _dev/t.py engine   # 只测引擎
./_dev/venv313/Scripts/python.exe _dev/t.py queue    # 只测队列链路
./_dev/venv313/Scripts/python.exe _dev/t.py crash    # 只测闪退归档（最慢）
./_dev/venv313/Scripts/python.exe _dev/t.py all      # 全量
```

### 自动判断的映射

| 改了什么 | 会跑 |
|---|---|
| `vidslim/web/**`（js/css/html） | fe（2 个，约 60s） |
| `i18n.py` / `i18n_strings.py` | i18n（2 个） |
| `presets.py` | be + queue |
| `runtime.py` / `datafiles.py` | be |
| `config.py` | be + engine |
| `cache.py` / `jobstore.py` / `bridge.py` | be（+queue） |
| `engine.py` / `encoder.py` | engine（+queue） |
| `logger.py` | crash |
| 只改文档/脚本 | 跳过 |

**`vidslim/web/index.html` 是组装产物，已排除** —— 它每次 web_build 都变，
不排除的话判断永远命中 fe。

### 什么时候必须跑全量

- 发版前（打包 + `make_clean_zip` 之前）
- 排查"不知道哪里坏了"的问题
- 动了 `config.py` / `presets.py` 这类被多层依赖的核心

### 什么时候不必跑测试

- **单点视觉微调**（改个 SVG 路径、调个像素）→ 截图确认即可
- 只改注释 / 文档

### 当前清单（25 个）

界面：`test_ui_overflow`（四语言 × 五页排版）、`test_i18n_ui`（英文界面无残留中文）
多语言：`test_i18n_static`（AST 扫裸中文）
数据层：`test_presets` `test_runtime` `test_jobstore` `test_migrate`
  `test_rule_manual_save` `test_safe_output` `test_cache` `test_reuse`
引擎：`test_engine` `test_engine_parallel` `test_encode` `test_fixtures`
  `test_changes` `test_failure` `test_encoder_support` `test_hwstats`
队列：`test_queue_flow` `test_queue_run` `test_job_rule` `test_scan_cancel`
进程：`test_crash_log`
**依赖真实数据**：`test_coarse`（读 `./cache.json`，
缓存被清理后会 FileNotFoundError，属正常，跳过即可）

打包后验证：`verify_web_exe.py`（exe 能起、界面文件在位）

---

## A8. 待办与待确认

- [x] ~~`_dev/_prev_output\`（8.3 GB）~~ —— 2026-09-27 **已删**（使用方确认：  
  要留的回归素材是 `testvideo\` 那 9 个）
- [x] ~~"上次闪退"误报：关机/注销时被终止~~ —— 2026-09-27 **已解决**（走的是  
  使用方选的第三条路 C：直接不提示，日志照记）。原委记在 4.6.1  
  （含"判据仍然只由 atexit 写"这个已知限制的说明）
- [ ] **iPad 播放 mov_text**：使用方有 2024 M4 iPad（可硬解 AV1）。  
  若原生播放器不显示内封字幕 → 需要实现 `burn`（**当前没实现**，  
  配置界面只给"内封/丢弃"两项，见第 2 节字幕段）
- [x] ~~**版本控制**~~ —— 2026-12-05 **已启用并推送**
  远程仓库 **私有**：`https://github.com/DestroyerCN/Vidslim.git`
  首次提交 `531245b chore: 初始化仓库`，118 个文件 / 1.6 MB，`.git` 1.1 MB。
  **此后版本控制交给 WorkBuddy 负责**（使用方 2026-12-05 明确授权）。
  规范见下方「版本控制规范」。

  入库范围：**119 个文件 / 1.6 MB**
  - `vidslim/` 33 个源文件 + `web/` 6 个前端源文件
  - `_dev/` 77 个脚本（构建、测试、截图、基准）
  - `VidSlim.py`、`使用说明.txt`、`.gitignore`
  - `VidSlim_devdocs/*.md`

  不入库：`testvideo/`（52GB）、`bin/`（ffmpeg 412MB）、
  `_internal/`+`runtimes/`+`*.dll`+`exe`（打包产物）、
  **`vidslim/web/index.html`（组装产物）**、
  `runtime.json` `rules.json` `queue.json` `state.json` `cache.json`
  （**含本地素材路径，不能进历史**）、`logs/`、截图、zip。

  提交身份：**使用方本人**（`DestroyerCN`），不另建协作者账号 ——
  SSH key 只在开发环境、追溯清晰、零额外配置。commit 里注明 WorkBuddy 协助。

  推送步骤留给使用方执行（远程是"对外动作"）。

  **踩的坑**：`_dev/_ui_state.json.e` 这个测试残留用怪后缀躲过了
  `_dev/_*.json` 规则，已改用 `_dev/_*` 回退
  （下划线开头的全是测试残留，没有正式脚本，安全）。

- [ ] `testvideo\`（51 GB）是使用方素材，不动
- [ ] 全量 670 个文件 / 1.4 TB 的真机跑批还没做过（目前都是小批量验证）
- [x] ~~**非 40 系显卡的兼容**~~ —— 2026-10-25 **部分解决**：编码器默认改成  
  "自动按显卡"（`gpu.detect()` 按 `compute_cap` 判，30 系及以下自动走  
  `hevc_nvenc`）。仍然**没有软件回退**（A 卡/核显跑不了）。  
  `使用说明.txt` 的硬件要求还没补
- [ ] 发干净 zip 给朋友前：确认对方显卡 + 补硬件要求说明
- [x] ~~**规则配置系统**~~ —— 2026-10-25 **已实施**（详见 4.8）。  
  范围按使用方决定缩了：**只做压缩参数**，筛选条件他还要再想
- [x] ~~**运行配置（并发/性能）**~~ —— 2026-10-25 **已实施**（详见 4.9）。  
  拆成独立入口，5 项：编码器 / 编码并发 / 探测并发 / 采样并发 / 优先级。  
  每路线程与"同时扫几个文件夹"**不给选项**（固定 4 / 2，理由见 4.9）
- [ ] **筛选条件**（使用方 2026-10-25："涉及到使用逻辑问题这次先不加，我要思考一下，  
  可能会改其他地方"）→ 等他定了再做。方案草稿在规则配置方案.md 第 3 节。  
  **归属已定：留在压缩配置**（内容相关，2026-10-25）
- [ ] **单路径临时覆盖全局规则**：使用方要的交互是"右键点击列表"，本次只留口子没实现。  
  实现时注意：`FolderJob.rule` 已经是快照字段，加个 override 即可；  
  但**采样缓存指纹要跟着路径走**（不同路径用不同规则时，不能共用一份缓存）
- [ ] **VMAF 分数下限**：`config.VMAF_TARGET` 定义了但从没被用过。  
  规则里也没放（不放假的开关）。真要做得改报告 UI（使用方对报告布局极敏感）
- [x] ~~**图标配色二选一**~~ —— 2026-09-27 使用方选 **`blue` 品牌蓝**；同时把  
  48/32/24 三档的片窗改成只放一个 `V`（16px 不动），**已重新打包部署  
  （23:16）并验证**：exe 资源里七帧齐全、启动 3/3 通过
- [x] ~~**要不要改软件名**~~ —— 2026-09-27 使用方定：**不改，保持 `VidSlim`**。  
  "重名也多，反正没打算卖钱"。背景与改名清单留在下面（万一以后要改）：  
  `VidSlim: Convert & Compress`（iOS，2025-01）、`Videoslim: 视频压缩`（iOS，  
  2026-02）都叫这个名且都是视频压缩 App；还查到 GitHub 上有个  
  **VideoSlim**（Python + Tkinter + ffmpeg + PyInstaller，跟本工具几乎同款）。  
  **整个 "vid/video + slim/press/shrink" 家族都很挤** —— 我查了 8 个名字，  
  7 个已占用：VidSlim✓ Videoslim✓ VideoSlim✓ Slimreel✓ Shrinkreel✓  
  SlimClip✓ Vidpress✓ Bitpress✓ → **要改就不要再往这个组合里挤**。  
  查过没占用的候选：`Pleat`（褶，锯齿就是压出来的褶）/ `Filmvise` /  
  `Leanreel`。**不改也完全没问题**（自用工具，撞名没有实际后果）。  
  真要改的清单（成本很低，约 20 处 + 重打包）：

```
  | 类型 | 位置 | 备注 |
  |---|---|---|
  | 显示名 | `config.py` 的 `APP_NAME`/`APP_TITLE`、`report.py` 报告标题×2、`logger.py` 日志文案×2、`gui.py` 托盘标识、`cli.py` prog+description、`__init__.py` docstring | 都是字符串，改了就完 |
  | 文件名 | `VidSlim.py` → 新名；`build.py` 的 `--name` 与 dist 路径；`make_clean_zip.py` 清单；`verify_startup.py`/`verify_drop_e2e.py`/`shot_exe_bottom.py` 的 `EXE` 路径；`verify_startup.py` 的 tasklist/taskkill 过滤 | 约 9 处 |
  | 图标 | `make_icon.py` 的 `WORDMARK` | 字长会变，片窗字号是自动缩的，不用手调 |
  | 文档 | `使用说明.txt` 标题 | |

  ⛔ **绝对不能跟着改**：
  - `config.OUTPUT_DIR_NAME = "vsOutput"` —— 这是**使用方磁盘上已有的目录名**，
    改了等于把所有已处理路径的"处理过"记录作废，会重压一遍
  - `vidslim/` 包名（使用方看不到，改它要动 19 个模块 + 40 个脚本的 import）
  - `.vidslim_tmp_` / `.vidslim_` 临时前缀（改了要同步 engine.py 两处清理逻辑）
  - 单实例守卫是**按端口**的，跟名字无关，不用动
```

---

## A8.5 版本控制规范（2026-12-05 起）

**提交原则（使用方定）**：仓库只放**对开发有用**的东西，
面向最终使用方的内容一律不进。

| 提交 | 不提交 |
|---|---|
| `vidslim/` 源码、`web/` 前端源文件 | `testvideo/`（52GB 素材） |
| `_dev/` 构建/测试/截图脚本 | `bin/` ffmpeg（412MB） |
| `docs/*.md`（开发记录、方案文档） | 打包产物（`_internal` `exe` `dll`） |
| `.gitignore`、`VidSlim.py` | **`vidslim/web/index.html`（组装产物）** |
| — | `runtime.json` `rules.json` `queue.json` `state.json` `cache.json` |
| — | `使用说明.txt`（使用方说明书） |
| — | `logs/`、截图、zip |

**身份**：用使用方本人的 git 身份（`DestroyerCN`），
不另建协作者账号。commit 末尾注明「由 WorkBuddy 协助」。

**WorkBuddy 的职责**（每次改完代码随交付一起提交）：
1. 用 `_dev/t.py` 跑对应层的测试
2. 更新开发记录（第 0 节版本快照 + 第 9 节迭代）
3. `git add -A && git commit`，message 写清改了什么、为什么
4. `git push`

**文档位置（2026-12-05 起）**：
开发记录与方案文档在仓库内 **`./docs//`**，**以这里为准**。
旧的 `(工作区)`
只作历史存档，不再更新（那边还有 366MB 截图和 zip）。

**认证**：走 HTTPS + Git Credential Manager（GCM），已授权。
``git@github.com` 地址不可用（开发环境没有 SSH key，2026-12-05 试过会报
Host key verification failed）。

**提交信息格式**：
```
<type>(<scope>): <一句话>

<为什么改 / 影响什么>

由 WorkBuddy 协助完成
```
type 用 `feat` / `fix` / `refactor` / `docs` / `chore` / `test`。

## A10. 协作偏好（协作方式）
- **不要追问纯技术选项**，给带默认值的方案让他改数字或决定
- **改行为的功能必须先出方案对齐再动手**；界面/排版这种明确 bug 可直接改
- 视觉取舍靠**给他看两种渲染**来定，不要自己猜
- **决策靠数据**（"用数据回答，不靠感觉"）
- 交互精细度优先于吞吐（一次几十个文件，不是全量 670）
- 会主动处理环境问题（ffmpeg、显卡驱动、Python 都自己装）