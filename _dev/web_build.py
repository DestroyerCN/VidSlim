"""
把 vidslim/web 下的三份文件合成一个独立的 index.html。

为什么合成单个文件
------------------
pywebview 加载本地文件时，file:// 下外链 CSS/JS 在某些 WebView2 版本会被
安全策略拦掉（CORS 对 file:// 的处理不一致）。合成单文件最稳，也省得
PyInstaller 打包时漏掉资源。

用法：
    python _dev/web_build.py          # 生成 vidslim/web/index.html
"""
import io
import os
import sys

WEB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "vidslim", "web")


def read(name: str) -> str:
    return io.open(os.path.join(WEB, name), encoding="utf-8").read()


def read_data_url(name: str, mime: str) -> str:
    """把 vidslim/web 下的图片读成 data URL（内联用，不额外管资源）。

    赞助二维码走这里：单文件 index.html 里直接 base64 嵌入，
    file:// 下不受 CORS 影响，PyInstaller 也不用多带一份图片。
    文件不存在时返回空串（让界面显示占位，不崩）。
    """
    import base64
    path = os.path.join(WEB, name)
    if not os.path.isfile(path):
        return ""
    raw = open(path, "rb").read()
    return "data:%s;base64,%s" % (mime, base64.b64encode(raw).decode("ascii"))


def main() -> int:
    style = read("style.css")
    # 配色要**最先**跑：首帧就得知道用深色还是浅色，
    # 晚了会先闪一下默认色再变（尤其浅色模式下很明显）。
    theme = read("theme.js")
    # 通知层单独一个文件：它不依赖别的模块，先加载，
    # 后面的 app.js / bridge.js 才能直接用 notify()
    notify = read("notify.js")
    script = read("app.js")
    # 草稿区 + 任务队列的渲染，依赖 app.js 里的 t() 和 RULES
    qscript = read("queue.js")
    # 队列拖拽排序。要在 queue.js 之后：它调用 queue.js 导出的
    # renderTasksNow / reorderTasks（运行时才用，所以顺序上先定义即可）
    drag = read("dragsort.js")
    # 悬浮滚动条：必须在 queue.js 之后（它要 bind 渲染出来的容器）
    ovl = read("overlayscroll.js")
    # 接入层要在 app.js 之后：它依赖 app.js 里的 renderTable 等函数
    glue = read("bridge.js")
    # 外观设置：三段模式 + 两个取色器。要在 bridge.js 之后（用 VSACT）
    appearance = read("appearance.js")
    # 调试通道：采集操作事件、轮询指令。放最后 —— 它要挂全局监听，
    # 且只依赖 VSACT，晚加载不影响别的模块
    debugtap = read("debugtap.js")
    body = read("body.html")

    wechat_qr = read_data_url("sponsor_wechat.png", "image/png")
    alipay_qr = read_data_url("sponsor_alipay.png", "image/png")
    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>VidSlim</title>
<script>
/* 赞助二维码（内联 data URL）。由 web_build.py 注入 —— 图片在
   vidslim/web/ 下，单文件 index.html 直接 base64 嵌入，方便打包。 */
window.__SPONSOR_QR = {{
  wechat: "{wechat_qr}",
  alipay: "{alipay_qr}",
}};
</script>
<script>
{theme}
</script>
<style>
{style}
</style>
</head>
<body>
{body}
<script>
{notify}
</script>
<script>
{script}
</script>
<script>
{qscript}
</script>
<script>
{drag}
</script>
<script>
{ovl}
</script>
<script>
{glue}
</script>
<script>
/* 首帧先按缓存上一份配色，避免闪；后端设置回来会覆盖成权威值 */
if (window.VSTheme) window.VSTheme.bootstrapFromCache();
</script>
<script>
{appearance}
</script>
<script>
{debugtap}
</script>
</body>
</html>
"""
    out = os.path.join(WEB, "index.html")
    io.open(out, "w", encoding="utf-8").write(html)
    print(f"已生成 {out}（{len(html)} 字符）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
