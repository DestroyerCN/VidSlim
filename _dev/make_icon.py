# -*- coding: utf-8 -*-
"""
生成程序图标（标准多尺寸 .ico）—— 胶片 + 两侧锯齿（表示被挤压）。

设计来自用户 2026-09-27 的示意图：一卷胶片，左右两条锯齿表示"被压"，
胶片中心写软件名。

两条设计规矩（不是为了省事）：
  1. **小尺寸必须减细节**。16/24px 下软件名只有 1~2px 高，照画就是一道糊痕。
     标准做法是缩小就砍细节 —— 文字只在 >= 64px 出现，16px 留"胶片+锯齿"剪影。
  2. **8 倍超采样再缩**。PIL 直接按目标尺寸画圆角和斜线会出锯齿，
     16px 尤其糊。先按 8 倍画、再 LANCZOS 缩，边缘才干净。

用法：
    python _dev/make_icon.py             # 出预览图 + 写 _dev/vidslim.ico
    python _dev/make_icon.py --preview   # 只出预览图（挑配色时用）
"""

import os
import sys

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ICO_PATH = os.path.join(ROOT, "_dev", "vidslim.ico")
PREVIEW_DIR = os.path.join(ROOT, "_dev", "_iconshot")

# 换软件名时改这里（顺便改 build.py 的 --name、config.APP_NAME）
WORDMARK = "VidSlim"

ICO_SIZES = [16, 24, 32, 48, 64, 128, 256]
SUPER = 8                      # 超采样倍数

FONT_FILES = ["segoeuib.ttf", "arialbd.ttf", "segoeui.ttf", "arial.ttf"]

# ---------------- 256×256 设计稿坐标（其余尺寸按比例缩放） ----------------

PLATE_BOX = (6, 6, 250, 250)        # 底板（圆角方形）
PLATE_R = 50

FILM_BOX = (68, 46, 188, 210)       # 胶片外框
FILM_R = 15
FILM_SW = 8                         # 外框线宽

WIN_BOX = (78, 89, 178, 167)        # 中间的"片窗"
WIN_R = 9
WIN_SW = 6

# 齿孔：上下各一排。竖向要留出间距，否则孔会跟胶片外框黏在一起，
# 上排变成"一把梳子"而不是 4 个方孔（第一版就踩了这个）。
# 胶片内区 54..202 = 148 高，分配为 10 + 16 + 9 + 78 + 9 + 16 + 10。
SPR_Y0 = 64                         # 上排起始 y（下排 = 256 - 64 - 16）
SPR_H = 16
SPR_W = 17
SPR_X0 = 78
SPR_SPAN = 100                      # 齿孔横向总跨度

SAW_X_OUT = 30                      # 锯齿最外侧 x
SAW_X_IN = 56                       # 锯齿最内侧 x（尖端朝胶片 = 在挤它）
SAW_Y0, SAW_Y1 = 58, 202
SAW_SW = 9

# ---------------- 配色 ----------------
# ink 固定是白色（片窗里的字、胶片、锯齿都用它），只有底板颜色不同。

PALETTES = {
    "blue": {"label": "品牌蓝（沿用现在这个配色）",
             "top": (0x15, 0x78, 0xBA), "bottom": (0x09, 0x4B, 0x78)},
    "dark": {"label": "深灰（更贴近你的示意图）",
             "top": (0x2C, 0x31, 0x3B), "bottom": (0x17, 0x1A, 0x21)},
}

# 打包时用哪个配色 —— 换配色只改这一行（build.py 会读它）
DEFAULT_PALETTE = "blue"


def _px(v: float, k: float) -> int:
    """设计稿坐标 → 像素。"""
    return int(round(v * k))


def _font_path() -> str:
    for name in FONT_FILES:
        p = os.path.join(r"C:\Windows\Fonts", name)
        if os.path.exists(p):
            return p
        p2 = os.path.join(os.environ.get("WINDIR", r"C:\Windows"),
                          "Fonts", name)
        if os.path.exists(p2):
            return p2
    raise FileNotFoundError("找不到可用字体")


def _plate(size_px: int, k: float, pal: dict) -> Image.Image:
    """圆角底板，带一点竖向渐变（纯色在深色任务栏上会显平）。"""
    grad = Image.new("RGB", (1, size_px))
    for y in range(size_px):
        t = y / max(1, size_px - 1)
        grad.putpixel((0, y), tuple(
            int(round(a + (b - a) * t))
            for a, b in zip(pal["top"], pal["bottom"])))
    grad = grad.resize((size_px, size_px), Image.BILINEAR)

    mask = Image.new("L", (size_px, size_px), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [_px(v, k) for v in PLATE_BOX], radius=max(1, _px(PLATE_R, k)), fill=255)

    out = Image.new("RGBA", (size_px, size_px), (0, 0, 0, 0))
    out.paste(grad, (0, 0), mask)
    return out


def _sprocket_xs(n: int):
    """n 个齿孔在片宽里均分，返回 [(x, 宽), ...]。"""
    if n <= 0:
        return []
    w = 22.0 if n == 3 else float(SPR_W)
    gap = (SPR_SPAN - n * w) / (n - 1) if n > 1 else 0.0
    return [(SPR_X0 + i * (w + gap), w) for i in range(n)]


def _saw_points(k: float, segs: int, x_out: float, x_in: float):
    """左右两条锯齿的折线点。seg 段 = seg/2 个尖。"""
    step = (SAW_Y1 - SAW_Y0) / segs

    def one(mirror: bool):
        pts = []
        y = SAW_Y0
        for i in range(segs + 1):
            x = x_out if i % 2 == 0 else x_in
            pts.append((_px(256 - x if mirror else x, k), _px(y, k)))
            y += step
        return pts

    return one(False), one(True)


def _draw_wordmark(img: Image.Image, k: float, text: str, pad: float = 4) -> None:
    """把文字放进片窗，字号自动缩到刚好放得下（宽高双约束、不越界）。

    pad 是片窗内的留白（设计稿单位）：越小字越大。单字符 "V" 只受
    **高度**限制（宽度富余），只看宽会把字撑到超出片窗 —— 老版本就是
    这么写的，多字符时凑巧没事。
    """
    win = [_px(v, k) for v in WIN_BOX]
    frame = max(_px(WIN_SW, k), SUPER)
    inner_w = (win[2] - win[0]) - 2 * frame - _px(pad, k)
    inner_h = (win[3] - win[1]) - 2 * frame - _px(pad, k)

    path = _font_path()
    ref = ImageFont.truetype(path, 100)
    bb = ref.getbbox(text)
    w100 = max(1, bb[2] - bb[0])
    h100 = max(1, bb[3] - bb[1])
    size = max(8, int(100 * min(inner_w / w100, inner_h / h100)))

    # 上面是按参考尺寸估的，±2 内微调到真正装得下
    font = None
    for try_size in range(size + 2, max(7, size - 4), -1):
        f = ImageFont.truetype(path, try_size)
        b = f.getbbox(text)
        if b[2] - b[0] <= inner_w and b[3] - b[1] <= inner_h:
            font = f
            break
    if font is None:
        font = ImageFont.truetype(path, max(8, size - 3))

    # 按**字形** bbox 居中，不用 anchor="mm"：后者按字体的行高中点算，
    # 单个大写 V 没有下伸部，看上去会明显偏上。
    b = font.getbbox(text)
    cx = (win[0] + win[2]) / 2
    cy = (win[1] + win[3]) / 2
    ImageDraw.Draw(img).text(
        (cx - (b[0] + b[2]) / 2, cy - (b[1] + b[3]) / 2), text,
        font=font, fill=(255, 255, 255, 255))


def draw(size: int, pal: dict, wordmark: str = WORDMARK) -> Image.Image:
    """画一个指定边长的图标。"""
    W = size * SUPER
    k = W / 256.0
    img = _plate(W, k, pal)

    # 缩小就减细节（用户 2026-09-27 定的档）：
    #   >=64    写全名 VidSlim（片窗放得下）
    #   48/32   片窗只有十几像素，全名必糊 —— 只放一个 V
    #   24      同上，实心胶片 + 挖出片窗，V 再小一号
    #   16      连 V 都糊，留"胶片 + 锯齿"剪影，不写字
    if size >= 64:
        mode, holes = "outline", 4
        mark, mark_pad = wordmark, 4
    elif size >= 32:
        mode, holes = "outline", 3
        mark, mark_pad = "V", 3
    elif size >= 24:
        mode, holes = "filled", 3
        mark, mark_pad = "V", 4
    else:
        mode, holes = "filled", 0
        mark, mark_pad = "", 0
    segs = 6 if size >= 32 else 4

    film = [_px(v, k) for v in FILM_BOX]
    win = [_px(v, k) for v in WIN_BOX]
    r_film = max(1, _px(FILM_R, k))
    r_win = max(1, _px(WIN_R, k))

    # 图形统一画成一张白色蒙版：实心处 255，挖空处 0。
    # 好处是"挖空"能直接露出底板（连渐变都对得上），不用去凑颜色。
    mask = Image.new("L", (W, W), 0)
    md = ImageDraw.Draw(mask)

    if mode == "outline":
        md.rounded_rectangle(film, radius=r_film, outline=255,
                             width=max(_px(FILM_SW, k), SUPER))
        md.rounded_rectangle(win, radius=r_win, outline=255,
                             width=max(_px(WIN_SW, k), SUPER))
        hole_fill = 255
    else:
        # 太小的尺寸画不了空心的框：改成实心胶片 + 挖出片窗
        md.rounded_rectangle(film, radius=r_film, fill=255)
        md.rounded_rectangle(win, radius=r_win, fill=0)
        hole_fill = 0

    r_hole = max(1, _px(3, k))
    for x, w in _sprocket_xs(holes):
        md.rounded_rectangle(
            [_px(x, k), _px(SPR_Y0, k), _px(x + w, k), _px(SPR_Y0 + SPR_H, k)],
            radius=r_hole, fill=hole_fill)
        md.rounded_rectangle(
            [_px(x, k), _px(256 - SPR_Y0 - SPR_H, k),
             _px(x + w, k), _px(256 - SPR_Y0, k)],
            radius=r_hole, fill=hole_fill)

    if size >= 24:
        saw_out, saw_in, saw_min = SAW_X_OUT, SAW_X_IN, 1.0
    else:
        # 16/24px 下按原比例画的锯齿会碎成几个孤点，认不出来。
        # 给它加宽（振幅更大）又加粗（最少 1.5 像素），才读得成"被压出来的一排褶"。
        saw_out, saw_in, saw_min = 26, 58, 1.5

    saw_w = max(_px(SAW_SW, k), int(SUPER * saw_min))
    for pts in _saw_points(k, segs, saw_out, saw_in):
        md.line(pts, fill=255, width=saw_w, joint="curve")

    glyph = Image.new("RGBA", (W, W), (255, 255, 255, 0))
    glyph.putalpha(mask)
    img.alpha_composite(glyph)

    if mark:
        _draw_wordmark(img, k, mark, mark_pad)

    return img.resize((size, size), Image.LANCZOS)


def write_ico(pal: dict) -> None:
    imgs = [draw(s, pal) for s in ICO_SIZES]      # 升序，最后一个是 256
    base, rest = imgs[-1], imgs[:-1][::-1]
    base.save(ICO_PATH, format="ICO",
              sizes=[(s, s) for s in sorted(ICO_SIZES, reverse=True)],
              append_images=rest)

    with Image.open(ICO_PATH) as chk:
        got = sorted(chk.info.get("sizes", []))
    want = sorted((s, s) for s in ICO_SIZES)
    ok = got == want
    print(f"图标已写：{ICO_PATH}  ({os.path.getsize(ICO_PATH) / 1024:.1f} KB)")
    print(f"  内含尺寸 {[w for w, _ in got]}  {'✓ 齐全' if ok else '✗ 缺！'}")
    if not ok:
        raise SystemExit("ICO 尺寸不全，别拿去打包")


def build_sheet(out_path: str) -> None:
    """挑配色用的对比图：两种配色 × 浅色/深色背景，各带一行小尺寸。"""
    LIGHT = (242, 243, 245, 255)
    DARK = (27, 29, 33, 255)
    CW, CH = 624, 356
    canvas = Image.new("RGBA", (CW * 2, CH * 2), LIGHT)

    try:
        lab = ImageFont.truetype(
            os.path.join(r"C:\Windows\Fonts", "msyh.ttc"), 20)
    except Exception:
        lab = ImageFont.load_default()

    ladder = [128, 64, 48, 32, 24, 16]
    cells = [("blue", True), ("dark", True), ("blue", False), ("dark", False)]

    for idx, (key, light) in enumerate(cells):
        ox, oy = (idx % 2) * CW, (idx // 2) * CH
        bg = LIGHT if light else DARK
        canvas.paste(bg, (ox, oy, ox + CW, oy + CH))

        pal = PALETTES[key]
        fg = (40, 44, 52, 255) if light else (232, 236, 242, 255)
        d = ImageDraw.Draw(canvas)
        d.text((ox + 26, oy + 18),
               f"{pal['label']}　／　{'浅色背景' if light else '深色背景'}",
               font=lab, fill=fg)

        big = draw(256, pal)
        canvas.paste(big, (ox + 26, oy + 60), big)

        x, y = ox + 320, oy + 60
        for s in (128, 64):
            ic = draw(s, pal)
            canvas.paste(ic, (x, y), ic)
            y += s + 24

        x, y = ox + 320, oy + 300
        for s in (48, 32, 24, 16):
            ic = draw(s, pal)
            canvas.paste(ic, (x, y), ic)
            x += s + 22

    canvas.convert("RGB").save(out_path)
    print(f"预览图：{out_path}")


def build_pixel_sheet(out_path: str) -> None:
    """把最小几个尺寸按原始像素放大贴出来 —— 16px 好不好认只能这样看。"""
    LIGHT = (242, 243, 245, 255)
    DARK = (27, 29, 33, 255)
    ZOOM = 10
    sizes = [48, 32, 24, 16]
    keys = ("blue", "dark")
    GAP = 24
    PAD = 30

    # 每个尺寸占一格，格宽 = 两个配色并排 + 间距
    cols = [s * ZOOM * len(keys) + GAP * (len(keys) - 1) + 60 for s in sizes]
    row_h = max(sizes) * ZOOM + 108
    canvas = Image.new("RGBA", (sum(cols) + PAD, row_h * 2 + PAD), LIGHT)

    try:
        lab = ImageFont.truetype(
            os.path.join(r"C:\Windows\Fonts", "msyh.ttc"), 18)
    except Exception:
        lab = ImageFont.load_default()

    for row, light in enumerate((True, False)):
        y0 = row * row_h
        canvas.paste(LIGHT if light else DARK,
                     (0, y0, canvas.width, y0 + row_h))
        fg = (40, 44, 52, 255) if light else (232, 236, 242, 255)
        d = ImageDraw.Draw(canvas)
        d.text((PAD, y0 + 12),
               f"{'浅色' if light else '深色'}背景　放大 {ZOOM}×（按点看）",
               font=lab, fill=fg)

        x = PAD
        for s, cw in zip(sizes, cols):
            for key in keys:
                ic = draw(s, PALETTES[key]).resize(
                    (s * ZOOM, s * ZOOM), Image.NEAREST)
                canvas.paste(ic, (x, y0 + 46), ic)
                d.text((x, y0 + 46 + s * ZOOM + 8), f"{s}px · {key}",
                       font=lab, fill=fg)
                x += s * ZOOM + GAP
            x += 60 - GAP

    canvas.convert("RGB").save(out_path)
    print(f"像素级预览：{out_path}")


def main() -> int:
    os.makedirs(PREVIEW_DIR, exist_ok=True)
    build_sheet(os.path.join(PREVIEW_DIR, "icon_配色对比.png"))
    build_pixel_sheet(os.path.join(PREVIEW_DIR, "icon_小尺寸像素.png"))

    if "--preview" in sys.argv:
        return 0

    write_ico(PALETTES[DEFAULT_PALETTE])
    return 0


if __name__ == "__main__":
    sys.exit(main())
