# VidSlim

Windows 平台的批量视频压缩工具，支持 NVIDIA / AMD / Intel 硬件编码。
A batch video compression tool for Windows, with NVIDIA / AMD / Intel hardware encoding.

> 📖 **只是想用？** 看 [USER_GUIDE.md](USER_GUIDE.md) —— 面向使用者的手册：
> 怎么装、怎么用、任务能不能暂停或取消、输出在哪、特殊素材有什么限制。
>
> 本文是**开发者文档** —— 架构、构建、打包、提交规范。
>
> **Just want to use it?** Read [USER_GUIDE.md](USER_GUIDE.md) — the end-user manual.
> This file is the developer documentation: architecture, build, packaging, conventions.

## 概述 | Overview

VidSlim 把整个文件夹里的视频批量压小，输出到源文件夹下的 `vsOutput` 子目录。
源文件全程只读，程序没有任何删除、改名或覆盖源文件的代码路径。

VidSlim compresses every video in a folder in one pass and writes results to a
`vsOutput` subdirectory of the source folder. Source files are opened read-only;
the program contains no code path that deletes, renames or overwrites them.

**设计目标 | Design goals**

- **质量优先于体积** — 以 VMAF 为画质基准标定编码参数，不追求"能压多小压多小"。
- **Quality over size** — encoding parameters are calibrated against VMAF, not against minimum output size.
- **不可逆操作前先验证** — 输出文件只有在完整写入并通过校验后才获得正式文件名。
- **Verify before commit** — an output file only gets its final name after it is fully written and checked.
- **参数可解释** — 每个默认值都有实测依据，改动前先看 `docs/` 下的记录。
- **Explainable defaults** — every default value has a measured basis; check `docs/` before changing one.

**技术选型 | Technology choices**

| 层 | 选择 | 理由 |
|---|---|---|
| Layer | Choice | Rationale |
|---|---|---|
| 界面 | pywebview + WebView2，HTML/CSS/JS | 界面迭代快，样式控制精确，无需打包 GUI 框架 |
| UI | pywebview + WebView2, HTML/CSS/JS | Fast UI iteration and precise styling without shipping a GUI toolkit |
| 编码 | ffmpeg 子进程（`h264_nvenc` / `hevc_nvenc` / `av1_nvenc`） | 直接调用硬件编码器，不引入转封装层 |
| Encoding | ffmpeg subprocess (`h264_nvenc` / `hevc_nvenc` / `av1_nvenc`) | Calls the hardware encoder directly, no remuxing layer |
| 语言 | Python 3.13 | 标准库足够，打包体积可控 |
| Language | Python 3.13 | Standard library is sufficient; packaged size stays manageable |
| 打包 | PyInstaller onedir | 无安装、无注册表，整个目录可任意移动 |
| Packaging | PyInstaller onedir | No installer, no registry entries, the folder is portable |

**核心思路 | Core approach**

先用 `ffprobe` 探测每个文件的时长、分辨率、帧率、码率，再按规则决定目标分辨率与帧率，
然后用两段 20 秒采样估算压后体积与耗时。确认值得压之后才真正编码。

Each file is first probed with `ffprobe` for duration, resolution, frame rate and bit rate.
Rules then decide the target resolution and frame rate, and two 20-second samples estimate
the output size and processing time. Encoding starts only when the estimate justifies it.

## 环境要求 | Prerequisites

- **Windows 10 / 11 64 位** | Windows 10 / 11, 64-bit
- **Python 3.13**（开发与打包）| Python 3.13 (development and packaging)
- **支持 AV1 / HEVC / H.264 的硬件编码器**（运行；不可用时回退软件编码）
  | Hardware encoder for AV1 / HEVC / H.264 (runtime; falls back to software encoding)
- **ffmpeg / ffprobe**（自行下载，见下）| ffmpeg / ffprobe (download separately, see below)
- **WebView2 运行时**（Windows 11 自带；Windows 10 需装 Edge WebView2 Runtime）
- **WebView2 runtime** (bundled with Windows 11; Windows 10 needs Edge WebView2 Runtime)

三家硬件编码器都支持，每个格式按 `NVENC → AMF → QSV → 软件` 的顺序挑第一个可用的：

| 格式 | 硬件实现 | 软件回退 |
|---|---|---|
| AV1 | av1_nvenc / av1_amf / av1_qsv | libsvtav1 |
| HEVC | hevc_nvenc / hevc_amf / hevc_qsv | libx265 |
| H.264 | h264_nvenc / h264_amf / h264_qsv | libx264 |

**不按显卡型号判断**：程序会真的编一帧测试画面，能跑通才算可用。
所以型号不在上表、或驱动版本较新/较旧时，实际结果以界面上的徽标为准。
硬件编码器都没有时，软件编码同样可以压缩，只是慢数倍。

All three vendors are supported; each format picks the first available encoder
in the order `NVENC → AMF → QSV → software`:

| Format | Hardware | Software fallback |
|---|---|---|
| AV1 | av1_nvenc / av1_amf / av1_qsv | libsvtav1 |
| HEVC | hevc_nvenc / hevc_amf / hevc_qsv | libx265 |
| H.264 | h264_nvenc / h264_amf / h264_qsv | libx264 |

Availability is **probed, not inferred from the GPU model** — the program actually
encodes a single test frame and only accepts what succeeds. Trust the badge shown
in the UI. With no hardware encoder, software encoding still works — just slower.

> Specs marked ⚠️ are derived rather than locally validated:
> the quality-tier CQ values (`QUALITY_CQ_TABLE`) and the VMAF calibration
> were measured on NVENC only; AMD / Intel and software encoders reuse them,
> and their CQ scales are not strictly equivalent. The concurrent-encode
> default uses an engine-count table for known dual-engine AMD / Intel models
> and assumes one engine otherwise.
>
> ⚠️ 标注项未在本机验证：画质档位的 CQ 数值与 VMAF 标定均基于 NVENC；
> AMD / Intel 沿用同一组数值，各家 CQ 刻度并不严格等价。
> 软件 AV1（SVT-AV1）例外：它的刻度是 0–63 且与 NVENC 不同构，
> 不能按比例外推（会把最低档推到刻度顶），改为按固定偏移映射。
> 并发默认值对已知的双引擎 AMD / Intel 型号查表，其余按单引擎假设。

## 获取 ffmpeg | Getting ffmpeg

**本程序不捆绑 ffmpeg**：`ffmpeg.exe` + `ffprobe.exe` 合计约 412 MB，
纳入安装包体积过大，因此由使用者自行放入 `bin\` 目录。

> 📥 下载地址：<https://www.gyan.dev/ffmpeg/builds/>
> 选 **`ffmpeg-release-full.7z`**（不是 essentials）

### 为什么必须是 full 版

| 特性 | essentials | full | 本程序是否需要 |
|---|---|---|---|
| `libvmaf` 滤镜 | ❌ | ✅ | **需要** —— 成品质量校验 |
| NVENC / AMF / QSV | ✅ | ✅ | 需要 |
| libsvtav1 / libx265 | ✅ | ✅ | 需要 |
| 体积 | ~80 MB | ~412 MB | — |

用 essentials 版能正常压缩，但**成品校验会被跳过**（日志里能看到
`libvmaf 未找到`），压坏的片就不会被拦下来。

### 放哪里

```
VidSlim/
├── VidSlim.exe
├── bin/
│   ├── ffmpeg.exe     ← 放这里
│   └── ffprobe.exe    ← 放这里
└── _internal/
```

没有 `bin` 目录就自己建一个。程序找 ffmpeg 的顺序是：

1. `<程序目录>\bin\ffmpeg.exe`
2. `<程序目录>\*\bin\ffmpeg.exe`（解压后没挪动，比如 `ffmpeg-7.1-full_build\bin\`）
3. 系统 `PATH`

**最简便的做法**：解压下载的压缩包，将其中 `bin` 文件夹整体
复制到程序目录即可 —— 第 2 条查找规则即为此场景设计。

### 版本兼容性

硬件编码的参数名在不同 ffmpeg 版本中**曾有变更**，没有统一的"最低版本"可写
（见 `vidslim/encoder.py` 的 `ENCODER_CAPS`，每个 flag 都注明了对应的
编码器行为）。开发与测试用的是：

```
ffmpeg version 2026-09-24-git-5253641e62-full_build (gyan.dev)
```

遇到「参数无效」「编码器不存在」时，先换回这个版本验证 ——
`_dev/test_encoder_args_exist.py` 会直接问 ffmpeg 要参数表，
能立刻看出是版本问题还是我们写错了 flag。

---

## 本地开发 | Local Development

```bash
# 克隆仓库 | Clone repository
git clone https://github.com/DestroyerCN/Vidslim.git
cd Vidslim

# 建虚拟环境（目录名固定为 _dev/venv313，脚本按此路径查找解释器）
# Create the virtual environment (path is fixed, scripts look for it there)
python -m venv _dev/venv313
_dev\venv313\Scripts\pip install -r requirements.txt

# 放 ffmpeg 到 bin/ 下（ffmpeg.exe + ffprobe.exe）
# Place ffmpeg under bin/ (ffmpeg.exe + ffprobe.exe)

# 生成测试素材（约 10 MB，未入库，需现场生成）
# Generate test fixtures (~10 MB, not in the repo, must be built locally)
_dev\venv313\Scripts\python _dev\make_fixtures.py

# 组装界面（必须；index.html 是拼出来的产物，不进 git）
# Build the UI (required; index.html is generated and not tracked)
_dev\venv313\Scripts\python _dev\web_build.py

# 开发启动 | Dev start
_dev\venv313\Scripts\python VidSlim.py

# 运行测试（自动按近期改动推断该测哪组）| Run tests (auto-selects groups from recent changes)
_dev\venv313\Scripts\python _dev\t.py

# 指定分组 | Run a specific group
_dev\venv313\Scripts\python _dev\t.py fe

# 全量测试（约 2.5 分钟）| Full test suite (~2.5 min)
_dev\venv313\Scripts\python _dev\t.py all

# 构建打包（产物在 %TEMP%\VidSlim_build\dist\VidSlim\）
# Build (output goes to %TEMP%\VidSlim_build\dist\VidSlim\)
_dev\venv313\Scripts\python _dev\build.py
```

测试分组 | Test groups：

| 分组 | 内容 | 耗时 |
|---|---|---|
| Group | Contents | Duration |
|---|---|---|
| `fe` | 界面排版、多语言界面 | ~60 s |
| `i18n` | 文案表对齐、源码里有无硬编码中文 | ~25 s |
| `be` | 规则、运行时配置、任务队列、迁移 | ~15 s |
| `engine` | 扫描、采样、编码、并发 | ~30 s |
| `queue` | 队列链路与取消 | ~14 s |
| `crash` | 崩溃归档（最慢） | ~42 s |
| `shutdown` | 自动关机状态机（关机函数已打桩，不会真关机） | ~3 s |

### 常用操作 | Common commands

| 想干什么 | 命令 |
|---|---|
| What you want | Command |
|---|---|
| 跑源码 | `_dev\venv313\Scripts\python VidSlim.py` |
| Run from source | `_dev\venv313\Scripts\python VidSlim.py` |
| 改完界面看效果 | `python _dev\web_build.py`，然后跑源码 |
| Preview UI changes | `python _dev\web_build.py`, then run from source |
| 跑测试（自动选组） | `python _dev\t.py` |
| Run tests (auto group) | `python _dev\t.py` |
| 打 exe | `python _dev\build.py` |
| Build executable | `python _dev\build.py` |

### 四个常见注意事项 | Four common pitfalls

**1. 改了前端必须运行 `web_build.py`**
界面由以下文件组装生成：`body.html` + `style.css` + `app.js` + `bridge.js`
合成为 `vidslim\web\index.html`。后者不入 git，修改后不组装不会生效。
打包时读取已有的 `index.html`；仅运行 `web_build` 而不重新打包，exe 中仍是旧界面。

**1. Frontend changes require `web_build.py`**
The UI is assembled from `body.html`, `style.css`, `app.js` and `bridge.js` into
`vidslim\web\index.html`, which is not tracked. Editing sources without rebuilding
has no effect — and `build.py` packages whatever `index.html` already exists.

**2. `_dev/venv313` 这个路径不能改**
`build.py` 和 `t.py` 都按这个路径找解释器。

**2. The `_dev/venv313` path is fixed**
Both `build.py` and `t.py` look for the interpreter there.

**3. 不要删除 `.gitignore` 中的条目**
`testvideo/`、`_internal/`、`bin/`、`runtime.json` 等均为本机专用内容。
其中若干 `.json` 文件保存着真实素材路径，提交即等于泄露目录结构。

**3. Do not remove entries from `.gitignore`**
`testvideo/`, `_internal/`, `bin/` and the `.json` files are machine-local.
The JSON files record real source paths — committing them leaks the folder layout.

**4. 打包 exe 前先运行 `web_build.py`**
`build.py` 只打包已有的 `index.html`，不会代为组装。

**4. Run `web_build.py` before `build.py`**
`build.py` only packages the existing `index.html`; it does not assemble one.

### 目录结构 | Project structure

```
Vidslim/
├── vidslim/                    # 源代码 | Source code
│   ├── config.py               # 全部标定参数 | All calibrated parameters
│   ├── engine.py               # 调度核心：扫描 / 采样 / 编码 / 队列 | Scheduling core
│   ├── bridge.py               # Python 与界面之间的接口 | Python ↔ UI bridge
│   ├── web_app.py              # 窗口、托盘、进程入口 | Window, tray, entry point
│   ├── encoder.py              # 拼接 ffmpeg 命令 | Builds ffmpeg command lines
│   ├── ffmpeg.py               # 子进程管理与 PID 登记 | Subprocess management
│   ├── probe.py                # ffprobe 探测 | Media probing
│   ├── rules.py                # 分辨率 / 帧率决策 | Resolution and frame-rate rules
│   ├── sampler.py              # 两段采样估算 | Sampling estimator
│   ├── presets.py              # 压缩规则存储（rules.json） | Compression profiles
│   ├── runtime.py              # 应用配置存储（runtime.json） | Application settings
│   ├── jobstore.py             # 任务队列持久化 | Queue persistence
│   ├── autoshutdown.py         # 完成后自动关机 | Auto shutdown
│   ├── i18n.py                 # 多语言运行时 | i18n runtime
│   ├── i18n_strings.py         # 四种语言文案表 | Translation tables
│   ├── logger.py               # 运行日志 / 心跳 / 崩溃取证 | Logging and crash forensics
│   ├── web/                    # 界面源文件 | UI sources
│   │   ├── body.html           # 结构 | Markup
│   │   ├── style.css           # 样式 | Styles
│   │   ├── app.js              # 交互逻辑 | Interaction logic
│   │   ├── bridge.js           # 后端桥接与文案注入 | Bridge and string injection
│   │   ├── queue.js            # 任务队列页 | Queue page
│   │   ├── notify.js           # 通知 | Notifications
│   │   └── index.html          # 组装产物，不进 git | Generated, not tracked
│   └── ...
├── _dev/                       # 开发资产，不随程序分发 | Dev assets, not shipped
│   ├── build.py                # 打包脚本 | Build script
│   ├── web_build.py            # 组装界面 | Assembles index.html
│   ├── make_fixtures.py        # 生成测试素材 | Generates test fixtures
│   ├── t.py                    # 测试入口 | Test runner
│   ├── test_*.py               # 单元 / 回归测试 | Unit and regression tests
│   ├── smoke.py                # 冒烟测试（起 exe 看活不活）| Smoke test
│   ├── verify_*.py             # 端到端验证（本机专用，不入库）| Local-only E2E checks
│   ├── vidslim.ico             # 程序图标 | Application icon
│   └── venv313/                # 虚拟环境，不进 git | Virtualenv, not tracked
├── docs/                       # 方案稿存档 | Design records
│   ├── INDEX.md                # 本目录索引与状态说明 | Index and status notes
│   ├── 规则配置方案.md           # 压缩规则设计稿 | Compression profile design
│   ├── 运行配置方案.md           # 应用配置设计稿 | Application settings design
│   ├── 前端改造-方案对齐.md      # 界面改版需求来源 | UI redesign requirements
│   ├── 文件分类方案.md           # 早期目录清理依据 | Early cleanup rationale
│   └── 失败处理方案.md           # 失败分类设计（已过时） | Failure design (outdated)
├── bin/                        # ffmpeg / ffprobe，自行下载 | Download separately
├── CHANGELOG.md                # 开发记录（时间线 + 机制约定附录） | Development log
├── USER_GUIDE.md               # 使用说明 | User guide
├── README.md                   # 开发文档（本文件） | Developer docs (this file)
├── requirements.txt            # Python 依赖 | Python dependencies
└── .gitignore                  # Git 忽略配置 | Git ignore rules
```

**不进 git 的内容** | Not tracked by git：`bin/`（412 MB ffmpeg）、`_dev/venv313/`（虚拟环境）、
`_dev/fixtures/`（测试素材，用 `make_fixtures.py` 生成）、`_internal/`（打包产物）、
`vidslim/web/index.html`（组装产物）、`runtime.json` / `rules.json` / `state.json`（含本机素材路径）。

## 配置说明 | Configuration

程序有两套配置，划分判据是"换用完全不同的素材时，该参数是否应保持不变？"
The program keeps two configuration sets. The split criterion: would this value stay the same
if you swapped in a completely different set of source videos?

| 配置 | 文件 | 内容 |
|---|---|---|
| Set | File | Contents |
|---|---|---|
| 应用配置 | `runtime.json` | 界面语言、编码器、并行编码数、扫描并发数、采样并发数、进程优先级 |
| Application | `runtime.json` | Language, encoder, encode concurrency, scan concurrency, sample concurrency, process priority |
| 压缩配置 | `rules.json` | 画质档位、清晰度、帧率、音频、字幕、两道门槛；1 条默认 + 最多 10 条自定义 |
| Compression | `rules.json` | Quality tier, resolution, frame rate, audio, subtitles, two thresholds; 1 default + up to 10 custom profiles |

两个文件都由程序在首次运行时自动生成在程序目录下，正常使用通过界面修改即可。
Both files are created automatically on first run; normally you change them through the UI.

**环境变量 | Environment variables**

| 变量 | 作用 | 说明 |
|---|---|---|
| Variable | Purpose | Notes |
|---|---|---|
| `VIDSLIM_BUILD_DIR` | 覆盖打包输出目录 | 缺省为 `%TEMP%\VidSlim_build` |
| `VIDSLIM_BUILD_DIR` | Overrides the build output directory | Defaults to `%TEMP%\VidSlim_build` |

**编码参数 | Encoding parameters**

画质档位存的是**档位名**而非数字，实际 CQ 值在压缩前按"当前编码器 + 档位"查表得出。
Profiles store a **tier name**, not a raw number. The actual CQ is resolved from the
current encoder and tier just before encoding starts.

| 档位 | h264 | hevc | av1 |
|---|---|---|---|
| Tier | h264 | hevc | av1 |
|---|---|---|---|
| 最高 | 15 | 18 | 23 |
| 高（默认） | 20 | 22 | **28** |
| 中 | 24 | 27 | 34 |
| 低 | 32 | 35 | 42 |
| 最低 | 40 | 43 | 51 |

统一的编码器参数为 `-preset p4 -tune uhq`（h264 用 `-tune hq`）。
Common encoder options are `-preset p4 -tune uhq` (`-tune hq` for h264).

选哪一个由显卡决定：AV1 同画质下体积最小，HEVC 约多 20%，H.264 接近翻倍（实测 +88%）。
编码器默认按显卡自动选择。
The choice depends on the GPU: AV1 gives the smallest output at equal quality, HEVC is
about 20% larger, H.264 roughly doubles the size (+88% measured). The encoder is picked
automatically from the detected GPU.

修改参数走 `应用设置` / `压缩规则` 两个界面；`config.py` 只是默认值来源，两处不要各改一份。
Change parameters through the Application Settings and Compression Profiles pages.
`config.py` is only the source of defaults — do not edit a value in both places.

## 提交规范 | Commit Convention

- `feat:` 新增功能 | add new feature
- `fix:` 缺陷修复 | bug fix
- `docs:` 文档变更 | documentation update
- `refactor:` 代码重构 | refactor, no behavior change
- `style:` 格式调整 | format, whitespace
- `test:` 测试相关 | add/update tests
- `chore:` 构建 / 工具杂项 | build tooling, dependencies

提交说明用中文写清"改了什么"与"为什么改"。涉及界面或参数的改动，同时更新 `USER_GUIDE.md`。
Commit messages are written in Chinese and state both what changed and why. Changes that affect
the UI or parameter semantics must also update `USER_GUIDE.md`.

## 分支规范 | Branch Rule

- `main`：稳定分支，可直接打包 | stable branch, always buildable
- `dev`：开发主分支 | development branch
- `feature/xxx`：功能分支 | feature branch
- `fix/xxx`：缺陷修复分支 | bugfix branch

当前项目由单人维护，日常直接提交 `main`；多人协作时再启用 `dev` 与功能分支。
The project currently has a single maintainer and commits straight to `main`.
`dev` and feature branches are used once more than one person works on it.

## 打包发布 | Release

```bash
# 1. 先组装界面（改了前端必须做，否则打进去的是旧界面）
# 1. Build the UI first (required after frontend changes, or the old UI gets packaged)
_dev\venv313\Scripts\python _dev\web_build.py

# 2. 打包
# 2. Build
_dev\venv313\Scripts\python _dev\build.py

# 3. 部署到运行目录（改名而非删除，批量删除会撞系统保护）
# 3. Deploy to the run directory (rename rather than delete; mass deletion hits system protection)
#    产物在 %TEMP%\VidSlim_build\dist\VidSlim\
```

**版本标识规则**：日期 + 改动摘要，例如 `2026-12-06 · 恢复自动关机（11:10）`。
不使用语义化版本号 —— 这是内部工具，按日期迭代更直观。

**Version label format**: date plus a short summary, e.g. `2026-12-06 · 恢复自动关机（11:10）`.
Semantic versioning is not used; this is an internal tool and date-based iteration is clearer.

**产物构成 | Build artifacts**：`VidSlim.exe`（约 5.6 MB）+ `_internal/`（约 32 MB，必须一起带走）
+ `bin/`（ffmpeg，须自行放置）。整个目录可任意移动，无需安装。

## 贡献指南 | Contribution

**提 PR 前 | Before opening a PR**

1. 跑 `python _dev\t.py all`，全过再提 | Run `python _dev\t.py all` and make sure it passes
2. 改了前端 → 必须跑 `web_build.py` | Frontend changes require `web_build.py`
3. 改了界面文案 → 四张语言表一起改，`i18n.missing_keys()` 会报出缺哪条
4. UI text changes must cover all four language tables; `i18n.missing_keys()` reports gaps

**代码风格 | Code style**

- 注释只写"现在是什么 / 不能怎么做"，不写改动历史（历史进 `CHANGELOG.md`）
- Comments describe what the code is and what it must not do; history goes to `CHANGELOG.md`
- 界面文字一律走 `i18n.t("key")`，源码里不留裸中文字面量（日志正文除外）
- All UI strings go through `i18n.t("key")`; no bare Chinese literals in UI code (log text excepted)
- 涉及不可逆操作（写文件、删文件、关机）的代码，必须能被打桩测试
- Code touching irreversible operations (file writes, deletions, shutdown) must be stubbable in tests

**Issue 请说明 | When filing an issue**

- 复现步骤、期望结果、实际结果 | Steps to reproduce, expected result, actual result
- 若是压缩结果异常，附上 `logs\session.log` 与源文件的基本信息（分辨率、码率、编码格式）
- For compression problems, attach `logs\session.log` and the source file's basic info

## 许可证 | License

**本项目未提供开源许可证，保留所有权利。**
**This project does not carry an open-source license. All rights reserved.**

Copyright © 2026.

任何人可以查看、复制、学习本项目的代码与文档，并可用于非商业用途。
用于商业销售、付费服务（含对本项目或修改版本的商业分发与售卖）需事先取得著作权人书面许可。

Anyone may view, copy, study the code and documentation of this project and use it
for non-commercial purposes. Commercial sales or paid services (including commercial
distribution or sale of this project or its modified versions) require prior written
permission from the copyright holder.

---

## 延伸阅读 | Further reading

- `CHANGELOG.md` — 每次改动的原因与影响范围 | Rationale and impact of each change
- `USER_GUIDE.md` — 面向使用者的操作说明 | End-user instructions
- `docs/` — 设计阶段的方案稿，保留作为决策依据 | Design-stage documents kept as decision records
