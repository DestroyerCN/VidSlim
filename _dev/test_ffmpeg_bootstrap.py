"""启动前置检查与 ffmpeg 获取说明（2026-12-13）。

用户提出：本程序不捆绑 ffmpeg，用户拿到的是一个空 bin 目录，
如果什么都没放会怎样？—— 之前答案是「程序照常打开，点开始才失败，
错误埋在日志里」，等于让用户自己猜。

这里守住三件事：
  1. GUI 启动时会检查 ffmpeg，缺失时界面照常打开并给出引导（2026-12-27 起
     不再弹 MessageBox 退出，「应用设置 → 环境检查」卡片负责下载/安装引导）
  2. 启动检查失败时不阻塞、只记日志
  3. 文档里给了下载链接（README + USER_GUIDE），不是只写"自行下载"
"""
import io
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PASS = FAIL = 0


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print("  [OK]   %s" % name)
    else:
        FAIL += 1
        print("  [FAIL] %s  %s" % (name, detail))


def read(*parts):
    return io.open(os.path.join(ROOT, *parts), encoding="utf-8").read()


def main():
    web_app = read("vidslim", "web_app.py")
    config = read("vidslim", "config.py")

    print("[1] GUI 启动时会检查 ffmpeg")
    check("有检查函数", "def _check_ffmpeg_or_explain" in web_app)
    # 必须在 main() 里被调用，且早于建窗口
    i_main = web_app.find("def main()")
    i_call = web_app.find("_check_ffmpeg_or_explain()", i_main)
    check("main 里调用了", i_call > 0)
    # 早于 create_window
    i_win = web_app.find("app.create_window()", i_main)
    check("早于创建窗口", 0 < i_call < i_win,
          "call=%d window=%d" % (i_call, i_win))
    # 2026-12-27 起：检查失败不阻塞启动，界面照常打开，由环境检查卡片引导
    check("失败时不阻塞（只记日志、不 return）",
          "return 0" not in web_app[i_call:i_call + 250])

    print("\n[2] 启动检查的实现要点")
    seg = web_app[web_app.find("def _check_ffmpeg_or_explain"):
                  web_app.find("def main()")]
    check("同时检查 ffmpeg 与 ffprobe", "ffprobe" in seg)
    check("失败时记日志", "logger.warn" in seg)
    check("不再弹窗退出", "ctypes.windll.user32.MessageBoxW" not in seg
          and "return False" in seg)

    print("\n[3] 配置里有下载渠道常量")
    check("FFMPEG_DOWNLOAD_URL", "FFMPEG_DOWNLOAD_URL" in config)
    check("指向 gyan.dev", "gyan.dev" in config)
    check("提示 full 包名", "ffmpeg-release-full" in config)

    print("\n[4] 文档给了下载链接（不是只写「自行下载」）")
    readme = read("README.md")
    guide = read("USER_GUIDE.md")
    url = "https://www.gyan.dev/ffmpeg/builds/"
    check("README 有链接", url in readme)
    check("USER_GUIDE 有链接", url in guide)
    check("README 说明 full 版", "ffmpeg-release-full" in readme)
    check("USER_GUIDE 说明 full 版", "ffmpeg-release-full" in guide)
    # 旧的错误说法必须消失
    check("README 不再说 bin 已包含 ffmpeg",
          "已经包含 ffmpeg" not in readme)
    check("GUIDE 不再说 bin 已包含 ffmpeg",
          "已包含 ffmpeg" not in guide, "文档还在说自带了")

    print("\n[5] 日志记录 ffmpeg 版本（排查版本不一致用）")
    log = read("vidslim", "logger.py")
    check("记录 ffmpeg_version", "ffmpeg_version=" in log)
    check("失败时不炸", "ffmpeg 版本读取失败" in log)

    print("\n[6] 不捆绑 ffmpeg（体积考虑，明确写在文档里）")
    check("README 说明不捆绑", "不捆绑" in readme)
    check("GUIDE 说明不自带", "不自带" in guide)

    print()
    print("=" * 60)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
