# VidSlim

把文件夹里的视频批量压小，画质损失小，操作只有几步。
Compress every video in a folder in a few steps, with minimal quality loss.

## 功能介绍 | Features

- **批量压缩**：一次处理整个文件夹的视频，自动排进任务队列依次执行。
- **Batch compression**：Process a whole folder in one run; videos are queued automatically.

- **画质优先**：以 VMAF 为基准标定画质档位，压小体积的同时保持观感。
  （档位在 NVIDIA 硬件编码上标定；AMD / Intel 与软件编码沿用同一套数值，
  观感可能略有出入，可自行调整档位。）
- **Quality first**：Quality tiers are calibrated against VMAF, so file size drops without visible loss.
  (Tiers are calibrated on NVIDIA hardware encoding; AMD / Intel and software encoding reuse
  the same values and may look slightly different — adjust the tier if needed.)

- **先估算再压**：扫描后给出可压缩数量、预计压后体积与耗时，再决定是否开始。
- **Estimate before encoding**：Scanning reports how many files will be compressed, the estimated output size and time, before anything starts.

- **源文件只读**：程序不会删除、改名或覆盖源文件，成果一律写在 `vsOutput` 子目录。
- **Sources stay untouched**：Nothing in the source folder is deleted, renamed or overwritten; output goes to a `vsOutput` subfolder.

- **成品校验**：文件只有在确认能正常播放后才获得正式文件名，中断留下的残片不会冒充成品。
- **Verified output**：A file gets its final name only after it is confirmed playable; interrupted writes never masquerade as finished files.

- **处理报告**：逐个文件记录原始大小、压缩后体积、耗时与失败原因。
- **Reports**：Per-file record of original size, compressed size, elapsed time and failure reason.

- **完成后关机**：可勾选，全部任务完成后倒计时关机，期间可取消。
- **Auto shutdown**：Optional; after all tasks finish, the computer shuts down after a countdown that can be cancelled.

- **四种界面语言**：简体中文、繁體中文、English、日本語。
- **Four interface languages**：Simplified Chinese, Traditional Chinese, English, Japanese.

## 系统要求 | System Requirements

- **操作系统**：Windows 10 / 11 64 位。
- **Operating System**：Windows 10 / 11, 64-bit.

- **显卡 / 编码器**：NVIDIA、AMD、Intel 的硬件编码器都支持，也可只用软件编码。
  三种格式各有一条优先级链，自动模式下按顺序挑第一个能用的：
  - AV1：NVENC → AMF → QSV → 软件（SVT-AV1）
  - H.265：NVENC → AMF → QSV → 软件（x265）
  - H.264：NVENC → AMF → QSV → 软件（x264）

  能用哪个**由实测决定**，不看显卡型号：程序会真的编一帧测试画面，
  跑通才算可用。实际结果以「压缩规则 → 编码格式」上的徽标为准。
  硬件编码快一个数量级；软件编码不挑硬件，但速度约为硬件的十分之一。
- **GPU / Encoders**：Hardware encoders from NVIDIA, AMD and Intel are all supported, and software encoding always works.
  Each format has a priority chain; in auto mode the first available one wins:
  - AV1: NVENC → AMF → QSV → software (SVT-AV1)
  - H.265: NVENC → AMF → QSV → software (x265)
  - H.264: NVENC → AMF → QSV → software (x264)

  Availability is **probed, not inferred from the GPU model** — the program encodes
  a single test frame and only accepts what succeeds. Trust the badge in the UI.
  Hardware encoding is roughly an order of magnitude faster; software encoding works
  on any machine at the cost of speed.

- **最低配置**：8 GB 内存，建议预留源文件夹 1/3 大小的磁盘空间用于输出。
- **Minimum**：8 GB RAM; reserve disk space equal to roughly one third of the source folder for output.

- **运行时**：WebView2 运行时。Windows 11 自带；Windows 10 若提示缺失，安装 Microsoft Edge WebView2 Runtime。
- **Runtime**：WebView2 runtime. Bundled with Windows 11; on Windows 10 install Microsoft Edge WebView2 Runtime if prompted.

- **ffmpeg**：程序**不自带**，需要自己放进去（约 400 MB，附在包里太重）。
  下载地址：<https://www.gyan.dev/ffmpeg/builds/>，选 **`ffmpeg-release-full.7z`**。
  解压后把里面的 `bin` 文件夹整个复制到程序目录即可。
  **务必选 full 版**：essentials 版缺少成品校验所需的组件。
  首次打开时若没找到 ffmpeg，程序会弹窗说明步骤，不会默默失败。
- **ffmpeg**：Not bundled (~400 MB). Download `ffmpeg-release-full.7z` from
  <https://www.gyan.dev/ffmpeg/builds/> and copy its `bin` folder into the
  program directory. The **full** build is required (essentials lacks the
  component used for output verification). A dialog explains the steps if
  ffmpeg is missing at launch.

## 快速上手 | Quick Start

1. **下载对应版本程序 | Download the release**
   拿到 `VidSlim` 压缩包后解压。整个文件夹可以放在任意位置，不需要安装，不写注册表。

2. **解压 / 安装 | Extract / Install**
   解压到本地磁盘，例如 `.`。
   注意保持目录结构不变：`VidSlim.exe`、`_internal`、`bin` 三者必须在同一层。

3. **打开程序 | Launch the application**
   双击 `VidSlim.exe`。首次启动可能慢几秒，那是安全软件在扫描新程序。
   关闭窗口后程序驻留托盘，右键托盘图标可退出。

4. **按指引操作 | Follow the guide**
   侧边栏按「添加路径 → 任务队列 → 处理报告」的顺序使用即可，详见下一节。

## 使用教程 | Usage Guide

界面左侧是侧边栏，共五个页面：**添加路径 / 任务队列 / 压缩规则 / 处理报告 / 应用设置**。
底部是全局状态栏，显示硬件占用、进度与自动关机开关，切换页面时不消失。

### 一、添加路径

用于选择要处理的文件夹，并指定用哪条压缩规则。

1. 点「添加文件夹」，或把文件夹直接拖进窗口（可一次拖多个）。
2. 选中一行后，在右侧为该行指定压缩规则。默认使用标有「默认」的那条。
3. 点「加入队列」。**只有加入队列后才会开始扫描。**

表格各列含义：路径、文件数、体积、状态、操作。

> 说明：本页只是待处理清单，扫描与压缩都在「任务队列」里进行。

### 二、任务队列

主工作区。已加入的路径在这里排队、扫描、执行。

**两个标签页**：`待执行` 与 `已完成`。

**待执行列表**每行显示文件名 / 跳过数 / 预计节省，状态有四种：

| 状态 | 含义 |
|---|---|
| 排队中 | 已扫描完成，等待轮到它 |
| 处理中 | 正在编码，此时该任务锁定，不能移动或移除 |
| 需重新扫描 | 素材或规则变过，需重新扫描才能给出准确估算 |
| 已完成 | 结束后移到「已完成」标签页 |

**操作**：上移 / 下移调整顺序，重新扫描，移除。
开始执行后，正在跑的那条会锁定，其余仍可调整顺序。

**底部状态栏**显示本次的合计：可压缩数、跳过数、时长、当前体积、预计压后体积、预计耗时。

**进度条的分母是「可压缩数」，不含跳过。** 例如一共 27 个文件、
其中 4 个要压、23 个判定为"源已够小不需要压"，进度条就是 `0 / 4`
而不是 `0 / 27` —— 那 23 个不会被压缩，不该占进度。它们仍会出现在
列表里、仍然计入「已省」，只是不参与进度。

进度条跟随勾选实时变化：取消勾选某条路径，分母立刻会减掉它的数量；
还没开始跑的时候也这样。已经开始跑之后，分母固定为这一批的数量，
不随勾选变动（避免跑到一半数字乱跳）。

**「完成后关机」开关**在状态栏右侧。勾选后，全部任务完成时弹出倒计时浮窗（25 秒），
期间可点「取消关机」中止，也可点「立即关机」跳过等待。
该开关只对本次生效：放进倒计时的那一刻就自动取消勾选，程序下次启动也会复位。

### 三、压缩规则

决定"压成什么样"和"什么情况不压"。一条规则包含以下参数：

| 参数 | 作用 | 说明 |
|---|---|---|
| 编码格式 | 输出用什么编码 | **AV1 / H.265 / H.264** 三选一，各带「推荐 / 可用 / 不支持」徽标 |
| 编码方式 | 用硬件还是软件编 | **自动（优先硬件）/ 硬件编码（快）/ 软件编码（慢，兼容性好）** |
| 画质档位 | 决定 CQ 值 | 五档：最高 / 高 / 中 / 低 / 最低，也可自定义 |
| 清晰度 | 目标短边长度 | 只降不升；源片更小时保持原分辨率（默认 1080） |
| 帧率 | 目标帧率上限 | 默认 30，超过时减半处理，避免动作顿挫 |
| 音频 | 编码与码率 | 立体声 192 kbps；单声道源保持单声道、码率 96 kbps |
| 字幕 | 保留方式 | 转成 `mov_text` 内嵌字幕流，不烧录进画面 |
| 跳过处理 | 跳过的文件怎么处理 | 不生成 / 原样复制 / 转成 MP4 |
| 跳过门槛 | 预估省不到多少就别压 | 压之前判断，低于该比例的整数个文件不进队列 |
| 最小收益 | 压完真省不到就丢弃 | 压之后复核，省不到的产物直接删掉，不留垃圾 |

**关于编码格式**：同一画质档下 AV1 体积最小（比 H.265 约小 15%），
H.264 体积最大（约为 AV1 的两倍）但兼容性最好 —— 老旧播放器、手机、
电视基本都能播。H.265 居中。路径上看到「推荐」是说本机有对应的硬件编码器。

**关于编码方式**：「自动」会优先用硬件编码器，没有可用的才退到软件；
「硬件编码」强制用硬件，本机没有就会报错（不会偷偷换软件，免得你以为硬件跑通了）；
「软件编码」强制用 CPU，画质与体积可能略好，但速度约为硬件的十分之一。

**关于画质档位**：五档的 CQ 数值是在 NVIDIA 硬件编码器上实测标定的
（CQ 34 对应 VMAF 94）。AMD / Intel 的硬件编码器与软件编码沿用同一组数值 ——
各家的 CQ 刻度并不完全等价，用这两类编码器时观感可能比标定值偏轻或偏重，
觉得不合适就自己在界面上调一档。

> 「跳过门槛」与「最小收益」是两个独立的判断：前者避免白跑一遍，
> 后者防止跑完发现没省下空间。两者都可调，调宽后会有更多文件参与压缩。

规则列表：1 条默认规则（不可删除，可修改、可恢复默认）+ 最多 10 条自定义规则。
新建的路径默认继承「默认」规则。可新建、复制、改名、删除。
编辑后点「保存」生效；有未保存修改时切换规则会提示确认。

### 四、处理报告

查看某条路径的逐文件明细。

- 顶部显示 `N 文件 / N 成功 / N 跳过 / N 失败`，以及整批完成时的运行指标。
- 表格四列：文件名、状态、原始大小、压缩后体积、耗时。
- 任务尚未跑完时，报告标注"当前进度快照"，完成后需重新查看。

### 五、应用设置

- **语言**：简体中文 / 繁體中文 / English / 日本語，切换后立即生效。
- **启动**：开机自动启动、启动后最小化到托盘、启动后自动继续未完成任务。
  （标注"待实现"的项目尚未接入后端，勾选不会生效。）
- **性能**：并发数，同时影响编码与扫描进程。
  默认值按本机的硬件编码器与 CPU 核心数自动推算，可随时调整。
- **外观**：浅色 / 深色 / 跟随系统 / 自定义四种模式。
  「自定义」可分别指定背景色、强调色与文字色，强调色会用在选中项、
  按钮和状态标记上。强调色调得较亮时，压在它上面的文字会自动转深色，
  保证读得清。
- **数据清理**：清理采样缓存、任务状态等运行数据。

### 输出文件

成果放在**源文件夹下**的 `vsOutput` 子目录，例如：

```
D:\视频\2024旅行\          ← 源文件夹（原文件不动）
├── a.mp4
├── b.mkv
└── vsOutput\             ← 输出目录
    ├── a.mp4
    └── b.mkv
```

只处理所选文件夹**这一层**的视频，不递归进入子文件夹。

### 界面语言

四种语言可在「应用设置 → 语言」中切换，立即生效，无需重启。
程序运行日志保持中文，那是给排查问题用的，不参与界面翻译。

## 常见问题 | FAQ

**问题：双击后没反应，或窗口一闪就没了**
解答：先看 `logs\session.log` 末尾的报错。如果弹出「缺少 ffmpeg」，
按提示把 `ffmpeg.exe` 和 `ffprobe.exe` 放进程序目录的 `bin` 文件夹即可
（见上面「系统要求」里的下载地址）。
另外检查是否已有实例在托盘里运行 —— 本程序单实例，重复启动只会唤起已有窗口。

**问题：提示「缺少 ffmpeg」但我明明下载了**
解答：多半是放错了位置。程序找它的顺序是：
① `程序目录\bin\ffmpeg.exe`；② `程序目录\某个子文件夹\bin\ffmpeg.exe`；
③ 系统 PATH。最快的方法是**把下载包里的 `bin` 文件夹整个复制到程序目录**，
这样第②条就能找到。另外确认放的是 `ffmpeg.exe` 而不是安装包本身。

**问题：提示「没有可用的编码器」怎么办**
解答：先去「压缩规则 → 编码格式」看三个格式的徽标。「不支持」表示本机找不到该格式的
硬件编码器。两种办法：换一个标「可用」的格式；或在「编码方式」里选「软件编码」——
软件编码不挑硬件，任何电脑都能跑，只是慢一些。

**问题：AMD 显卡 / Intel 核显能用吗**
解答：能。AMD 走 AMF，Intel 走 QSV，NVIDIA 走 NVENC，三家谁有就用谁。
即使都没有，软件编码同样可以压缩。具体能不能用不看型号 ——
程序会实测编一帧，结果直接显示在「编码格式」的徽标上。

**问题：为什么「推荐」标记落在某个格式上**
解答：表示本机有该格式的硬件编码器。AV1 体积最小但要求最新一代硬件，
H.265 覆盖最广，H.264 兼容性最好但体积约为 AV1 的两倍。

**问题：扫描后显示"跳过"的文件比预期多**
解答：跳过表示该文件压了也省不下空间（体积节省不足），或画质已经达标。
两个判据在「压缩规则 → 两道门槛」里，可放宽后再扫描一次。

**问题：压完的文件比原来还大**
解答：检查「跳过处理」是否设成了"原样复制"或"转成 MP4"，那会把跳过的文件也写一份到输出目录。
若压后体积确实偏大，可把画质档位调低一档，或提高清晰度的限制。

**问题：`vsOutput` 里出现了奇怪名字的文件**
解答：那是本次运行中已完成的部分成果，属于正常现象。程序只在确认文件能播放后才给正式文件名，
带临时后缀的文件可以删除。

**问题：能不能把 `vsOutput` 里的成品直接剪切回去覆盖原片？**
解答：可以，这正是设计意图。但**务必等这批任务跑完**再操作 —— 跑到一半时，
尚未处理完的文件还在 `vsOutput` 里没有对应成果。

**问题：勾了「完成后关机」但没关机**
解答：该开关只在本次运行生效，且要求所有任务都到达终态（完成或失败）。
中途暂停或取消不会触发。若想在倒计时期间取消，点浮窗上的「取消关机」。

**问题：压缩时还能用电脑吗**
解答：可以。程序会自动阻止系统休眠，但不影响其它操作。
若觉得卡顿，在「应用设置 → 性能」里把并发数调低。

**问题：输出目录可以改吗**
解答：不可以。输出位置固定为源文件夹下的 `vsOutput`，这样成品的归属关系一目了然。

## 反馈 | Feedback

遇到问题请提交 Issue，附上以下信息便于定位：

1. 复现步骤、期望结果、实际结果
2. `logs\session.log` 文件
3. 出问题的源文件基本信息（分辨率、码率、编码格式）
4. 显卡型号与驱动版本

Issue 地址：<https://github.com/DestroyerCN/Vidslim/issues>

---

Copyright © 2026. 保留所有权利。本程序为私有项目，未提供开源许可证。
Copyright © 2026. All rights reserved. This is a private project without an open-source license.
