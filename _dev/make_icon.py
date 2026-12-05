# -*- coding: utf-8 -*-
"""
生成程序图标（标准多尺寸 .ico）—— V + 两条下压弧线 + 底线。

设计来自用户 2026-12-05 给的图：蓝色圆角方块，中间一个白色 V，
下面是两条弧线和一条横杠，表示"被一层层压下去"。

两条设计规矩（不是为了省事）：
  1. **小尺寸必须减细节**。24px 下三条线挤在一起会糊成一块灰。
     缩小到 32px 及以下就砍成"V + 一根横杠"（用户 2026-12-05 定的）。
  2. **8 倍超采样再缩**。PIL 直接按目标尺寸画斜线和弧线会出锯齿，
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

ICO_SIZES = [16, 24, 32, 48, 64, 128, 256]
SUPER = 8                      # 超采样倍数

# ---------------- 256×256 设计稿坐标 ----------------
# 数值来自对用户提供原图的逐行扫描（1000×1000 → 除以 3.906）。

PLATE_BOX = (0, 0, 256, 256)        # 底板铺满
PLATE_R = 54                        # 圆角

# V：外沿范围 x 74~182、y 52~132（原图 290~709 / 204~516 换算）
# 用两条粗线拼而不是套字体 —— 字体里的大写 V 比例各不相同，
# 对不上原图这个"开口大、笔画粗、平顶"的形态。
V_TOP_Y = 52.0
V_BOT_Y = 145.0
V_LEFT = 74.0
V_RIGHT = 182.0
V_STROKE = 26.5                     # 笔画**水平**宽度（原图实测 100px / 3.906）
V_APEX = 128.0                      # V 尖端的 x

# 两条弧线：上弧从 y133 起、下垂 30；下弧从 y172 起、下垂 20。
ARC1_Y = 143.0
ARC1_DROP = 21.0
ARC2_Y = 177.0
ARC2_DROP = 16.5
ARC_X0, ARC_X1 = 53.0, 203.0
ARC_STROKE = 15.4

# 底线：y 207~221
BAR_Y0, BAR_Y1 = 207.0, 221.0

# 精简版（<=32px）：只留 V + 一根横杠。横杠下移一点，和 V 拉开距离
SIMPLE_BAR_Y0, SIMPLE_BAR_Y1 = 203.0, 222.0
SIMPLE_V_TOP = 44.0
SIMPLE_V_BOT = 128.0

# ---------------- 配色 ----------------
# ink 固定是白色（V、弧线、底线都用它），只有底板颜色不同。

PALETTES = {
    "blue": {"label": "品牌蓝（用户 2026-12-05 提供的图）",
             "top": (0x29, 0x9C, 0xFE), "bottom": (0x11, 0x76, 0xEA)},
}

# 打包时用哪个配色 —— 换配色只改这一行（build.py 会读它）
DEFAULT_PALETTE = "blue"


def _px(v: float, k: float) -> float:
    return v * k


def _plate(size_px: int, k: float, pal: dict) -> Image.Image:
    """圆角底板。原图基本是纯色，这里做一点竖向渐变，
    纯色在深色任务栏上会显得很平。"""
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


def _draw_v(d: ImageDraw.ImageDraw, k: float, top: float, bot: float,
            stroke: float) -> None:
    """画 V：**外三角挖掉内三角**。

    V 是非凸的连通区域，直接 polygon 填顶点一定成梯形
    （试过 6 种顶点顺序，全错）。正确做法是画一个实心大三角，
    再用底板色挖掉中间的小三角 —— 剩下的就是 V 的两条臂。
    挖空用 0（蒙版里就是透明），不是画白色，所以能直接叠在渐变底板上。
    """
    # 外三角：左上、右上、尖端
    outer = [
        (_px(V_LEFT, k),   _px(top, k)),
        (_px(V_RIGHT, k),  _px(top, k)),
        (_px(V_APEX, k),   _px(bot, k)),
    ]
    # 内三角：两条内沿的交点。挖空后剩下的两臂厚度正好是 stroke。
    inner = [
        (_px(V_LEFT + stroke, k),  _px(top, k)),
        (_px(V_RIGHT - stroke, k), _px(top, k)),
        # 内三角的顶点高度决定尖端厚度：越高越厚。
        # stroke / 0.92 是让尖端在缩图后仍显得实心（薄了会被 LANCZOS 削掉）。
        (_px(V_APEX, k), _px(bot - stroke * 1.02, k)),
    ]
    d.polygon(outer, fill=255)
    d.polygon(inner, fill=0)


def _draw_arc(d: ImageDraw.ImageDraw, k: float, y0: float, drop: float,
              stroke: float) -> None:
    """画一条向下弯的弧。

    PIL 没有"画粗弧"的接口（arc() 不能定粗细），
    所以用抛物线采样成折线 + round joint 连起来。
    两端在 y0，中间下垂 drop。
    """
    import math
    n = 48
    pts = []
    for i in range(n + 1):
        t = i / n
        x = ARC_X0 + (ARC_X1 - ARC_X0) * t
        # 曲线用 sin：圆顺的单弧，视觉上最接近原图。
        # 试过 sin^1.4（按单点采样拟合"两端慢起步"），中段被压得太平，
        # 整条弧看着像 W，反而更不像 —— 单点拟合不可靠，要看整体。
        y = y0 + drop * math.sin(math.pi * t)
        pts.append((_px(x, k), _px(y, k)))
    w = max(1, int(round(_px(stroke, k))))
    d.line(pts, fill=255, width=w, joint="curve")


def draw(size: int, pal: dict) -> Image.Image:
    """画一个指定边长的图标。"""
    W = size * SUPER
    k = W / 256.0
    img = _plate(W, k, pal)

    # 图形统一画成白色蒙版再贴上去
    mask = Image.new("L", (W, W), 0)
    md = ImageDraw.Draw(mask)

    # 缩小就减细节（用户 2026-12-05 定）：
    #   >= 48   完整图形：V + 两条弧 + 底线
    #   <= 32   三条线挤不下 —— 砍成 V + 一根横杠
    simple = size <= 32

    if simple:
        # 小尺寸整体加粗一档，否则缩下去笔画会虚
        _draw_v(md, k, SIMPLE_V_TOP, SIMPLE_V_BOT, V_STROKE * 1.2)
        md.rectangle([_px(ARC_X0, k), _px(SIMPLE_BAR_Y0, k),
                      _px(ARC_X1, k), _px(SIMPLE_BAR_Y1, k)], fill=255)
    else:
        _draw_v(md, k, V_TOP_Y, V_BOT_Y, V_STROKE)
        _draw_arc(md, k, ARC1_Y, ARC1_DROP, ARC_STROKE)
        _draw_arc(md, k, ARC2_Y, ARC2_DROP, ARC_STROKE)
        md.rectangle([_px(ARC_X0, k), _px(BAR_Y0, k),
                      _px(ARC_X1, k), _px(BAR_Y1, k)], fill=255)

    glyph = Image.new("RGBA", (W, W), (255, 255, 255, 0))
    glyph.putalpha(mask)
    img.alpha_composite(glyph)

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
    """预览图：左半浅色底、右半深色底，各放一个 256 大图 + 一排尺寸阶梯。

    阶梯横排在同一基线上，标签写在图标**下方**并留出固定行高 ——
    纵排 + 累加高度容易越界（前一版就把 32/24/16 挤到画布外了）。
    """
    LIGHT = (242, 243, 245)
    DARK = (27, 29, 33)
    PW, PH = 780, 330
    LADDER = [128, 96, 64, 48, 32, 24, 16]
    GAP = 10

    try:
        lab = ImageFont.truetype(
            os.path.join(r"C://Windows//Fonts", "msyh.ttc"), 13)
    except Exception:
        lab = ImageFont.load_default()

    canvas = Image.new("RGB", (PW * 2, PH), LIGHT)

    for idx, bg in enumerate((LIGHT, DARK)):
        panel = Image.new("RGB", (PW, PH), bg)
        pd = ImageDraw.Draw(panel)
        fg = (105, 110, 120) if bg is LIGHT else (165, 170, 180)

        # 大图
        big = draw(256, PALETTES[DEFAULT_PALETTE]).resize((150, 150),
                                                          Image.LANCZOS)
        panel.paste(big, (24, 60), big)
        pd.text((24, 216), "256 完整图形", font=lab, fill=fg)

        # 尺寸阶梯：横排，底部对齐
        x = 196
        base_y = 210                       # 阶梯的底边
        for s in LADDER:
            ic = draw(s, PALETTES[DEFAULT_PALETTE])
            y = base_y - s
            panel.paste(ic, (x, y), ic)
            tw = pd.textlength(f"{s}", font=lab)
            pd.text((x + s / 2 - tw / 2, base_y + 8), f"{s}", font=lab, fill=fg)
            x += s + GAP
            if x > PW - 40:
                break

        canvas.paste(panel, (idx * PW, 0))

    canvas.save(out_path)
    print("预览图：" + out_path)


def build_pixel_sheet(out_path: str) -> None:
    """小尺寸的实际像素放大图（看会不会糊）。"""
    SIZES_SMALL = [16, 24, 32, 48]
    Z = 8
    canvas = Image.new("RGB", (420, sum(s for s in SIZES_SMALL) * Z
                               + len(SIZES_SMALL) * 24 + 20), (30, 33, 40))
    d = ImageDraw.Draw(canvas)
    try:
        lab = ImageFont.truetype(os.path.join(r"C:\Windows\Fonts", "msyh.ttc"), 16)
    except Exception:
        lab = ImageFont.load_default()
    y = 10
    for s in SIZES_SMALL:
        ic = draw(s, PALETTES[DEFAULT_PALETTE])
        big = ic.resize((s * Z, s * Z), Image.NEAREST)
        canvas.paste(big, (110, y))
        d.text((10, y + s * Z // 2 - 8), f"{s}px", font=lab, fill=(200, 205, 215))
        y += s * Z + 24
    canvas.save(out_path)
    print("像素图：" + out_path)


def main() -> int:
    os.makedirs(PREVIEW_DIR, exist_ok=True)
    if "--preview" not in sys.argv:
        write_ico(PALETTES[DEFAULT_PALETTE])

    build_sheet(os.path.join(PREVIEW_DIR, "sizes.png"))
    build_pixel_sheet(os.path.join(PREVIEW_DIR, "pixels.png"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
