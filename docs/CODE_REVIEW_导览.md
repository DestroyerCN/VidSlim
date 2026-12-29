# Code Review 导览

给 review agent 的项目结构与路径说明。**请先读本文再读代码**。

---

## 0. 代码在哪

```
项目根目录：      .
后端源码：        ./vidslim/
前端源码：        ./vidslim/web/
构建与测试：      ./_dev/
文档：            ./docs/
```

## 1. 项目概览

VidSlim 是 Windows 平台的批量视频压缩工具：
- 后端：Python 3.13
- 界面：pywebview（WebView2）+ 手写前端（HTML / CSS / JS，无框架）
- 打包：PyInstaller onedir
- 依赖：ffmpeg / ffprobe（放在 `bin/` 下）

## 2. 目录与模块

| 路径 | 说明 |
|---|---|
| `vidslim/engine.py` | 调度核心：扫描、采样、任务队列、编码派发 |
| `vidslim/bridge.py` | 前端与后端之间的桥接接口 |
| `vidslim/web_app.py` | 应用入口、窗口创建、启动检查 |
| `vidslim/web/` | 前端源码：`body.html` / `style.css` / `app.js` / `bridge.js` |
| `vidslim/config.py` | 所有校准参数与默认值 |
| `vidslim/rules.py` | 分辨率、帧率决策与粗算公式 |
| `vidslim/sampler.py` | 精细采样 |
| `vidslim/encoder.py` | 拼 ffmpeg 命令 |
| `vidslim/probe.py` | ffprobe 探测 |
| `vidslim/verify.py` | 成品校验 |
| `vidslim/power.py` | 防休眠（`SetThreadExecutionState`） |
| `vidslim/envcheck.py` | 环境检查（WebView2 / ffmpeg） |

## 3. 数据文件

| 文件 | 说明 |
|---|---|
| `rules.json` | 压缩配置（画质、分辨率、帧率、音频、字幕等） |
| `runtime.json` | 应用配置（语言、编码器、并发、优先级） |
| `queue.json` | 任务队列（重启恢复用） |
| `logs/state.json` | 已完成记录 |
| `logs/cache.json` | 采样缓存 |

运行时数据目录为 `logs/`；输出目录为源目录下的 `vsOutput/`。

## 4. 关键约束

1. 输出文件只有确认成功才有正式文件名，`vsOutput` 只允许出现能播放的文件。
2. 失败不产出任何文件。
3. 不修改源文件。
4. 改前端后必须运行 `_dev/web_build.py` 重新组装 `index.html`。

## 5. 文档

- `CHANGELOG.md` — 版本更新记录
- `README.md` — 开发文档
- `USER_GUIDE.md` — 用户手册
- `docs/` — 设计阶段的方案稿
