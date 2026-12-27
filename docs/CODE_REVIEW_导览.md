# Code Review 导览

给 review agent 的项目结构与路径说明。**请先读本文再读代码**，能省掉大量摸索。

---

## 0. 代码在哪

```
项目根目录（绝对路径）：  .
后端源码：                ./vidslim\
前端源码：                ./vidslim\web\
文档：                    ./docs\
测试与开发脚本：          ./_dev\
```

本文后续写的路径**都相对于 `.`**，例如
`vidslim/encoder.py` 实际是 `./vidslim\encoder.py`。

先确认能读到代码再看别的内容：

```bash
cd /d/VidSlim          # Git Bash
# 或
cd .          # PowerShell / cmd
ls vidslim/*.py        # 应该能看到 35 个模块
```

---

## 1. 一句话

Windows 桌面工具：批量把文件夹里的视频压小（ffmpeg 硬编码 + VMAF 标定），
界面是 pywebview + WebView2 承载的 HTML，后端 Python 只管数据。

- 规模：后端 **22.1k 行**（35 个模块）+ 前端源文件 **10.7k 行**（不含构建产物）
- 语言：Python 3.13 + 原生 JS / CSS（无框架、无构建链，纯手写）
- 平台：仅 Windows 10/11 64 位

---

## 2. ⚠️ 先看这个：哪些文件不要 review

| 路径（相对 `.`） | 说明 |
|---|---|
| `vidslim/web/index.html` | **构建产物（10.7k 行），gitignore 掉的**。`_dev/web_build.py` 把 body.html + style.css + 各 js 合并成它。**别 review，看源文件** |
| `_internal/` | PyInstaller 打包产物 |
| `VidSlim.exe` | 打包产物 |
| `bin/` | ffmpeg/ffprobe（412 MB，gitignore） |
| `VidSlim_历史存档_20261205.zip` | 历史快照 |
| `_dev/` | 开发脚本与测试（可看，但不是产品代码） |
| `runtimes/` | 打包进来的 Python 运行时 |

**前端源文件**（review 这些）：

```
./vidslim\web\
├── body.html      1222  body 骨架（组件结构、i18n 的 data-i18n 标记）
├── style.css      2284  全部样式（CSS 变量体系见 §6）
├── app.js         1736  主逻辑
├── bridge.js      2564  与 Python 的通信层（同名但和 vidslim/bridge.py 是两端）
├── queue.js       1155  任务队列视图
├── appearance.js   454  外观设置
├── theme.js        409  ★ 主题与颜色计算（近期改动集中在这里）
├── dragsort.js     294  拖拽排序
├── debugtap.js     248  调试通道
├── overlayscroll.js 178 悬浮滚动条
└── notify.js       135  通知
```

---

## 3. 后端模块地图

按"改了会炸的程度"排序。

### 2.1 核心（改动风险最高）

| 模块 | 行数 | 职责 | 为什么危险 |
|---|---|---|---|
| `engine.py` | 3176 | 任务调度引擎：扫描 → 采样 → 编码 → 校验 → 落盘 | 状态机复杂，暂停/取消/失败恢复都在这里 |
| `bridge.py` | 2868 | 前后端桥接：把 Engine 状态推给界面，接住界面操作 | **118 个方法全部暴露给 JS**（`js_api=self.bridge`），是攻击面也是耦合点 |
| `encoder.py` | 895 | ffmpeg 命令构造 | **参数名写错不会报错，只会被静默忽略**（§7.1） |
| `ffmpeg.py` | 640 | ffmpeg/ffprobe 调用封装 | 子进程管理、编码器探测 |
| `verify.py` | 414 | 成品校验（VMAF + 可播放性） | "源文件只读"的最后一道保险 |

### 2.2 数据与规则

| 模块 | 行数 | 职责 |
|---|---|---|
| `presets.py` | 880 | 压缩规则（一条规则 = 一组参数） |
| `config.py` | 375 | **所有标定数值**（CQ 表、并发、路径常量），注释里写了标定依据 |
| `rules.py` | 494 | 决策规则：纯函数、不碰 IO（分辨率/帧率/跳过判定） |
| `cache.py` | 616 | 持久化：采样缓存 + 任务状态 |
| `jobstore.py` | 410 | 任务队列与草稿区 |
| `probe.py` | 640 | 媒体探测（ffprobe → 决策所需信息） |
| `sampler.py` | — | 采样预估：抽小段试压，实测目标体积 |
| `report.py` | 617 | 报告生成（行模型 + 两套渲染） |
| `hwstats.py` | — | 压缩中的硬件指标统计 |
| `failure.py` | — | 失败分类（把报错变成"哪一步 + 为什么"） |

### 2.3 外壳与系统集成

| 模块 | 行数 | 职责 |
|---|---|---|
| `web_app.py` | 904 | 主窗口、WebView2 初始化、托盘、**启动自检（§7.2）** |
| `logger.py` | 1367 | 日志、崩溃捕获、启动打点 |
| `gpu.py` | 365 | 显卡识别、**并发默认值推算**（§7.3） |
| `single.py` | — | 单实例守护 |
| `autostart.py` / `autoshutdown.py` / `power.py` | — | 开机自启、完成后关机、防休眠 |
| `wingeom.py` | — | 窗口几何（记住上次位置，判断是否跑到屏幕外） |
| `frameless.py` | — | 无边框窗口 |
| `i18n.py` / `i18n_strings.py` | 3744 | 四语言（简/繁/英/日），后者是纯数据 |
| `debugtools.py` / `debugtap.py` | 351 / — | 隐藏手势解锁的调试面板（§7.4） |
| `runtime.py` / `datafiles.py` / `subdirs.py` / `diagnostics.py` / `procstat.py` / `cli.py` | — | 杂项 |

---

## 4. 数据流

```
用户操作（HTML）
   ↓  window.pywebview.api.xxx()      ← 前端 bridge.js
vidslim/bridge.py  (Bridge 对象，118 个方法)
   ↓
vidslim/engine.py  (Engine 状态机)
   ↓  ┌─ probe.py     ffprobe 取媒体信息
      ├─ sampler.py   抽段试压，估目标体积
      ├─ rules.py     纯函数决策：缩不缩、跳不跳
      ├─ encoder.py   拼 ffmpeg 命令
      ├─ ffmpeg.py    执行
      ├─ verify.py    校验产物
      └─ cache.py     写状态
   ↓
bridge.snapshot()  ← 每秒/每状态变化时推给前端
   ↓
前端 bridge.js  接收 → 更新 UI
```

**关键点**：`Bridge.snapshot()` 是唯一的"状态 → 界面"出口，`bridge.js`
是唯一的"界面 → 状态"入口。review 状态一致性时盯这两处。

---

## 5. 配置与数值在哪

| 想找什么 | 去哪 |
|---|---|
| 画质档位 CQ 值 | `config.py` → `QUALITY_CQ_TABLE` |
| 编码器参数名 | `encoder.py` → `ENCODER_CAPS`（**每个 flag 都有注释说明依据**） |
| 编码器优先级 | `encoder.py` → `ENCODER_CANDIDATES` |
| 并发默认值 | `gpu.py` → `suggest_concurrency()` |
| 窗口尺寸、超时 | `config.py` 顶部 |
| 界面文案 | `i18n_strings.py` |
| 颜色变量 | `web/style.css` 顶部 `:root`（§6） |

---

## 6. 前端样式体系（review CSS 必看）

全部颜色走 CSS 变量，**分层派生**：

```
--bg-base       页面底色（换主题时改它）
   ├── --bg         派生
   └── --surface    卡片面
--text-source   主文字色（用户可改）
   ├── --text       = --text-source
   ├── --text-2     color-mix(text-source 62~82%, bg-base)
   └── --text-3     color-mix(text-source 40~66%, bg-base)
--accent        强调色（色块/描边/对勾底色，**绝不改**）
--accent-ink    强调色当文字时用（必要时由 theme.js 调亮度）
--on-accent     压在强调色块上的文字（由 theme.js 按亮度算黑或白）
```

⚠️ 有个设计约束容易踩：**`--accent` 不能被"为了可读性"去压深**，
否则用户选的强调色失效。可读性靠 `--accent-ink` 和 `--on-accent` 解决。
详见 `CHANGELOG.md` 的附录 A4（机制要点）。

---

## 7. 近期改动集中区（建议重点 review）

这些是 2026-12-13 一天内改的，可能有疏漏。全部已提交、已测试。

### 6.1 编码器参数（`encoder.py`）
发现过一个真 bug：AMF 的 `-qp` 在本机 ffmpeg 里**不存在**，传了被静默忽略、
退出码仍 0，用户选五档等于没选。已改为 `-rc qvbr -qvbr_quality_level`。

**review 关注**：
- `ENCODER_CAPS` 里三个 `*_amf` 的 `quality` / `extra_rc` 是否正确
- `build_command()` 里 `extra_rc` 的拼接位置是否合理
- `_quality_value()` 的 0–51 → 目标范围映射，对 SVT-AV1（0–63）是否正确
- 新增的 `_dev/test_encoder_args_exist.py` 能否覆盖未来加编码器的场景

### 6.2 启动自检（`web_app.py`）
`_check_ffmpeg_or_explain()` 在 `create_window()` 之前跑。

**review 关注**：
- 阻塞式 subprocess（timeout 20s×2）会不会让启动显得卡住
- `_alert()` 用 Win32 MessageBox，在 headless/异常情况下是否可能静默失败
- 单实例 `guard.close()` 的时序对不对（失败分支里调了）

### 6.3 并发默认值（`gpu.py`）
`_OTHER_ENGINES` 只认已知双引擎型号，其余按 1 引擎。

**review 关注**：AMD/Intel 型号表是否够用，认不出时的保守假设是否合理。

### 6.4 调试工具隐藏（`debugtools.py` / `debugtap.js`）
隐藏手势：Logo 连点 5 次 + 小键盘 135790 + 须在浅色模式。

**review 关注**：这是"防误触"不是"安全机制"，但请评估是否有明显绕过或误触发
（尤其"须在浅色模式"这个前置条件会不会太长，导致正常用户误入）。

### 6.5 主题与颜色（`theme.js` / `style.css`）
`--on-accent` 和 `--accent-ink` 两套计算。

**review 关注**：
- `_mixColor()` 手写的 color-mix 解析，对嵌套/百分比/`var()` 的处理是否稳
- `syncAccentInk()` 的压深步长（8%×12 次）够不够覆盖极端色
- 两套计算都在 `applyMode()` 里，切换主题时是否会漏算

### 6.6 存档读失败隔离（`cache.py`）
读失败先把文件改名 `.bak-时间戳` 再重建，避免一次读取失败丢掉全部记录。

**review 关注**：改名失败时是否有兜底；`.bak` 文件是否会无限堆积。

---

## 8. 测试

```bash
_dev/venv313/Scripts/python.exe _dev/t.py all      # 全量（59 个文件）
_dev/venv313/Scripts/python.exe _dev/t.py engine   # 按组
```

**共 59 个 `test_*.py`**，分组见 `_dev/t.py` 顶部：

| 组 | 内容 |
|---|---|
| `fe` | 界面（真开窗口量像素，慢） |
| `i18n` | 多语言（静态扫源码） |
| `be` | 数据/配置层：规则、运行时、队列、迁移 |
| `engine` | 扫描/采样/编码/并发 |
| `queue` | 队列链路 |
| `crash` | 进程/崩溃（最慢） |
| `shutdown` | 自动关机 |

> ⚠️ 分组是手工维护的，历史上出现过**新测试写了但没登记，
> 于是永远不被 `all` 跑到**（12-13 一查：59 个里只有 25 个在册）。
> 现已加兜底：未登记的文件自动并入 `all` 并打警告。
> **review 时可以留意这个兜底逻辑本身是否可靠**
> （`t.py` 的 `LOST` 变量）。

与本次改动直接相关的几个：

| 脚本 | 覆盖 |
|---|---|
| `test_encoder_args_exist.py` | 问 ffmpeg 要参数表，核对每个声明的 flag 真的存在 |
| `test_ffmpeg_bootstrap.py` | 启动自检 + 文档给下载链接 |
| `test_encoder_support.py` | 编码器可用性探测 |
| `test_theme_colors.py` | 主题色对比度（WCAG） |
| `test_presets.py` | 规则与档位 |

测试以**静态检查 + 运行时探测**为主，**没有 UI 自动化**
（`test_ui_overflow.py` 会真开窗口量像素，算半个）。

---

## 9. 已知的坑（顺手确认下我们有没有判断错）

1. **ffmpeg 不自带**：用户拿到的 `bin/` 是空的，靠 `config.FFMPEG_DOWNLOAD_URL`
   引导下载。必须 full 版（essentials 缺 `libvmaf`，成品校验会被跳过）。
2. **硬件编码"能用"是实测的**：`can_encode()` 真编一帧，不看显卡型号。
   所以文档里刻意不写具体型号。
3. **AMD/Intel 的 CQ 档位未实机标定**：沿用 NVENC 的数值，已在文档和
   `ENCODER_CAPS` 注释里标注。
4. **`bin/` 是 gitignore 的**，`git clone` 下来跑不起来，需要自己放 ffmpeg。

---

## 10. Review 时希望重点回答的

1. **`bridge.py` 的 118 个方法**：有没有明显该合并/该拆的，
   以及前后端数据校验够不够（JS 传来的参数有没有做类型/边界检查）。
2. **`engine.py` 的状态机**：暂停/取消/失败三条路径有没有竞态或状态泄漏。
3. **`encoder.py`**：除了已知的 AMF，其他编码器的参数拼装还有没有"静默失效"的坑。
4. **异常处理**：`except Exception: pass` 一类的地方，哪些是真的可以吞、
   哪些会掩盖问题（`web_app.py` 里比较多）。
5. **跨模块耦合**：`bridge.py` 直接操作 `Engine` 内部状态多不多，
   有没有绕过了本该走的接口。
6. **测试有效性**：59 个测试里有多少是"只检查字符串存在"这类低价值断言？
   哪些关键路径其实没有被测（尤其 `engine.py` 的状态机）。

---

## 11. 补充材料

- `CHANGELOG.md` — 迭代时间线 + 末尾附录（机制约定、踩坑与协作偏好）。
  每条改动的"为什么"，含大量易错点与当时被否决的方案。review 前扫一遍，
  能理解很多"看起来奇怪"的写法
- `CHANGELOG.md` 附录 A4 — 数值校准依据
- `README.md` — 环境要求、打包、提交规范
- `USER_GUIDE.md` — 用户视角的功能说明
