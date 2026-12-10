# -*- coding: utf-8 -*-
"""
配色回归测试。

  1. 深色模式：仍是改造前的观感（源色没被动过）
  2. 浅色模式：底色 / 文字 / 灰阶都翻过来，且没有深色残留
  3. 自定义色：只改两个源色，灰阶跟着变
  4. 跟随系统：读系统偏好
  5. 后端：色值校验、主题枚举校验

用法：python _dev/test_theme.py
"""
import os
import re
import html
import json
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

SRC = os.path.join(ROOT, "vidslim", "web", "index.html")
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"

PASS = 0
FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  [OK]   " + name)
    else:
        FAIL += 1
        print("  [FAIL] " + name + "  " + str(detail))


def run_probe(theme, bg="", accent="", text="", system_light=False):
    """在无头浏览器里按指定配置跑一遍，返回各变量的解析值。"""
    s = open(SRC, encoding="utf-8").read()
    preset = ("<script>try{"
              "localStorage.setItem('vidslim.theme','%s');"
              "localStorage.setItem('vidslim.customBg','%s');"
              "localStorage.setItem('vidslim.customAccent','%s');"
              "localStorage.setItem('vidslim.customText','%s');"
              "}catch(e){}</script>") % (theme, bg, accent, text)
    page = s.replace("<head>", "<head>" + preset, 1)

    probe = """
<script>
window.addEventListener('load', function () {
  setTimeout(function () {
    if (window.VSTheme) window.VSTheme.apply({theme:'%s', custom_bg:'%s',
                                              custom_accent:'%s',
                                              custom_text:'%s'});
    setTimeout(function () {
      var box = document.createElement('div');
      box.style.position = 'absolute'; box.style.left = '-9999px';
      document.body.appendChild(box);
      var keys = ['--bg-base','--surface','--bg','--window','--panel','--card',
                  '--border','--accent-source','--accent','--text','--ok'];
      var out = {mode: document.documentElement.dataset.theme};
      keys.forEach(function (k) {
        box.style.backgroundColor = 'var(' + k + ')';
        out[k] = getComputedStyle(box).backgroundColor;
      });
      var pre = document.createElement('pre');
      pre.id = 'P'; pre.textContent = JSON.stringify(out);
      document.body.appendChild(pre);
    }, 400);
  }, 400);
});
</script>""" % (theme, bg, accent, text)
    page = page.replace("</body>", probe + "</body>")

    p = os.path.join(tempfile.gettempdir(), "th_probe.html")
    open(p, "w", encoding="utf-8").write(page)
    args = [EDGE, "--headless=new", "--disable-gpu", "--no-sandbox",
            "--disable-extensions", "--window-size=1080,820",
            "--virtual-time-budget=8000",
            "--user-data-dir=" + os.path.join(tempfile.gettempdir(), "vedge_tp"),
            "--dump-dom", "file:///" + p.replace("\\", "/")]
    if system_light:
        args.insert(1, "--force-prefers-color-scheme=light")
    r = subprocess.run(args, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=150)
    m = re.search(r'<pre id="P">(.*?)</pre>', r.stdout or "", re.S)
    return json.loads(html.unescape(m.group(1))) if m else {}


def rgb_of(value):
    """从 rgb(...) / color(srgb ...) 里取三个 0-255 分量。"""
    m = re.match(r"rgba?\((\d+),\s*(\d+),\s*(\d+)", value)
    if m:
        return tuple(int(x) for x in m.groups())
    m = re.match(r"color\(srgb ([\d.]+) ([\d.]+) ([\d.]+)\)", value)
    if m:
        return tuple(round(float(x) * 255) for x in m.groups())
    return None


def lum(c):
    """粗略亮度，0-255。"""
    return sum(c) / 3 if c else None


def _light_vars(css):
    """
    从 style.css 里抠出 `:root[data-theme="light"]` 那一块的变量。

    只认 `--key:#rrggbb;` 和 `--key:N%;` 两种形式 —— 够用，也不至于
    要引入 CSS 解析器。`var(...)` 引用一律跳过。
    """
    import re
    m = re.search(r':root\[data-theme="light"\]\s*\{(.*?)\n\}', css, re.S)
    body = m.group(1) if m else ""
    out = {}
    for k, v in re.findall(r'(--[\w-]+)\s*:\s*([^;]+);', body):
        v = v.strip()
        if v.startswith("#") and len(v) == 7:
            out[k[2:]] = v
        elif re.fullmatch(r'\d+(\.\d+)?%', v):
            out[k[2:]] = v
    return out


def _mix(fg_hex, bg_hex, pct):
    """模拟 color-mix(in srgb, fg pct%, bg)。"""
    f = [int(fg_hex[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(bg_hex[i:i + 2], 16) for i in (1, 3, 5)]
    return [round(f[i] * pct / 100 + b[i] * (1 - pct / 100)) for i in range(3)]


def _contrast(fg_rgb, bg_hex):
    """WCAG 对比度。"""
    def _lum(c):
        v = c / 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    b = [int(bg_hex[i:i + 2], 16) for i in (1, 3, 5)]
    l1 = 0.2126 * _lum(fg_rgb[0]) + 0.7152 * _lum(fg_rgb[1]) + 0.0722 * _lum(fg_rgb[2])
    l2 = 0.2126 * _lum(b[0]) + 0.7152 * _lum(b[1]) + 0.0722 * _lum(b[2])
    if l1 < l2:
        l1, l2 = l2, l1
    return (l1 + 0.05) / (l2 + 0.05)


def main():
    print("[1] 深色模式（默认，应与改造前一致）")
    d = run_probe("dark")
    check("mode 是 dark", d.get("mode") == "dark", d.get("mode"))
    check("底色接近 #141518", rgb_of(d.get("--bg-base", "")) == (20, 21, 24),
          d.get("--bg-base"))
    check("文字是浅色", lum(rgb_of(d.get("--text", ""))) > 180,
          d.get("--text"))
    check("卡片比底色亮", lum(rgb_of(d.get("--card", ""))) >
          lum(rgb_of(d.get("--bg-base", ""))), "灰阶方向反了")

    print("\n[2] 浅色模式")
    li = run_probe("light")
    check("mode 是 light", li.get("mode") == "light", li.get("mode"))
    check("底色是浅色", lum(rgb_of(li.get("--bg-base", ""))) > 220,
          li.get("--bg-base"))
    check("文字是深色", lum(rgb_of(li.get("--text", ""))) < 80,
          li.get("--text"))
    check("卡片比底色暗（方向翻转）",
          lum(rgb_of(li.get("--card", ""))) <
          lum(rgb_of(li.get("--bg-base", ""))), "浅色下灰阶还是往亮走")

    print("\n[3] 自定义模式：只动源色")
    # 自定义色只在 theme=custom 时生效（和深浅并列，选了深浅就不该被覆盖）
    cu = run_probe("custom", bg="#1a2332", accent="#e0685a")
    bg = rgb_of(cu.get("--bg-base", ""))
    check("底色变成自定义值", bg == (26, 35, 50), bg)
    card = rgb_of(cu.get("--card", ""))
    check("卡片由新底色派生（比底色亮）", card and card[0] > 26,
          card)
    acc = rgb_of(cu.get("--accent-source", ""))
    check("强调色变成自定义值", acc == (224, 104, 90), acc)
    check("自定义深背景 → 自动用深色模式", cu.get("mode") == "dark",
          cu.get("mode"))

    print("\n[3b] 自定义浅背景 → 自动切浅色（文字跟着变深）")
    cu2 = run_probe("custom", bg="#f0f0f0")
    check("亮背景被判为 light 模式", cu2.get("mode") == "light",
          cu2.get("mode"))
    check("文字自动变深色", lum(rgb_of(cu2.get("--text", ""))) < 100,
          cu2.get("--text"))

    print("\n[3c] 非自定义模式不受自定义色污染")
    cu3 = run_probe("dark", bg="#f0f0f0", accent="#ff0000")
    check("深色模式底色不被改", rgb_of(cu3.get("--bg-base", "")) == (20, 21, 24),
          cu3.get("--bg-base"))
    check("深色模式强调色不被改",
          rgb_of(cu3.get("--accent-source", "")) == (47, 124, 246),
          cu3.get("--accent-source"))

    print("\n[3d] 自定义文字色")
    cu4 = run_probe("custom", bg="#1a2332", text="#ffcc00")
    check("文字色生效",
          rgb_of(cu4.get("--text", "")) == (255, 204, 0), cu4.get("--text"))

    print("\n[4] 跟随系统")
    sy = run_probe("system")
    check("system 能解析成具体模式",
          sy.get("mode") in ("dark", "light"), sy.get("mode"))

    print("\n[5] 后端校验")
    from vidslim import runtime
    c = runtime.RuntimeConfig()
    check("theme 默认 dark", c.theme == "dark", c.theme)
    check("custom_bg 默认空", c.custom_bg == "", c.custom_bg)
    for bad in ("red", "#12", "#12345", "javascript:alert(1)", None, 123):
        cc, _ = runtime.sanitize(runtime.RuntimeConfig(custom_bg=bad))
        check("非法色值 %r 被清空" % (bad,), cc.custom_bg == "", cc.custom_bg)
    cc, _ = runtime.sanitize(runtime.RuntimeConfig(custom_bg="#ABC"))
    check("#ABC 展开成 #aabbcc", cc.custom_bg == "#aabbcc", cc.custom_bg)
    cc, _ = runtime.sanitize(runtime.RuntimeConfig(theme="rainbow"))
    check("非法 theme 回退 dark", cc.theme == "dark", cc.theme)

    print("\n[开关的勾选态选择器]")
    # input 和 .switch-track 之间可能插了别的元素（底栏的 ⓘ、文字），
    # 用相邻兄弟选择器 `+` 就够不到轨道 —— 表现为点了没视觉变化，
    # 但 change 事件照常触发、后端状态是对的，所以很难发现（踩过）。
    css = open(os.path.join(ROOT, "vidslim", "web", "style.css"),
               encoding="utf-8").read()
    check("无 input:checked + .switch-track",
          "input:checked + .switch-track" not in css,
          "必须用 ~ 才能穿过中间元素")
    check("用 ~ 选到轨道", "input:checked ~ .switch-track" in css)
    check("圆点位移也用 ~",
          "input:checked ~ .switch-track .switch-knob" in css)

    print("\n[浅色模式文字对比度]")
    # 2026-12-10：浅色模式下 text-3 只有 2.46:1，说明文字/表头/底栏都"靠色"。
    # 这里按同样公式复算，防止以后调颜色又掉回去。
    # 标准：正文 4.5:1（WCAG AA），次级文字放宽到 4.0:1（字号偏小但可读）。
    light = _light_vars(css)
    check("取到浅色模式的底色", light.get("bg-base") is not None, light.keys())
    check("取到浅色模式的文字色", light.get("text-source") is not None)
    if light.get("bg-base") and light.get("text-source"):
        bg, src = light["bg-base"], light["text-source"]
        for key, floor in (("text-2-mix", 4.5), ("text-3-mix", 4.0)):
            pct = float(light.get(key, "0%").rstrip("%"))
            c = _contrast(_mix(src, bg, pct), bg)
            check("%s(%d%%) 对比度 >= %.1f:1" % (key, pct, floor),
                  c >= floor, "%.2f:1" % c)
        # 三档之间要留层级差，不能挤成一片
        p2 = float(light.get("text-2-mix", "100%").rstrip("%"))
        p3 = float(light.get("text-3-mix", "0%").rstrip("%"))
        check("text-2 比 text-3 深至少 10 个百分点", p2 - p3 >= 10,
              "%d vs %d" % (p2, p3))

    print("\n[路径不能拼进内联 onclick]")
    # 2026-12-10 用户报"报告点不开"：路径被拼进 onclick="openReport('G:\Videos\folder-c')"，
    # JS 解析字符串字面量时把 \毛 吃成 毛、\2 吃成 \u0002，DATA.find 匹配不上，
    # 于是静默 return —— 点了完全没反应，连报错都没有。
    # 正确做法是放 data-* 属性（HTML 属性不解析转义），靠事件委托取。
    app_src = open(os.path.join(ROOT, "vidslim", "web", "app.js"),
                   encoding="utf-8").read()
    # 先剥掉块注释和行注释，只查真正执行的代码 ——
    # 注释里会引用旧写法做说明，不剥掉会误判。
    import re as _re
    code_only = _re.sub(r"/\*.*?\*/", "", app_src, flags=_re.S)
    code_only = _re.sub(r"(?m)^\s*//.*$", "", code_only)
    check("报告行不用内联 onclick 传路径",
          'onclick="openReport(' not in code_only)
    check("报告行把 id 放 data-report-id",
          'data-report-id="${escapeHtml(p.id)}"' in app_src)
    check("有点击委托读 dataset",
          "data-report-id]" in app_src and ".dataset.reportId" in app_src)

    print("\n[外观设置改完要同步到设置快照]")
    # 2026-12-10 用户报：启动时浅色，中途改成深色/自定义，一换语言又变回
    # 启动时那个模式。根因是 LAST_CFG 只在启动时赋值一次，切语言时
    # applyLanguage 拿它重跑 applySettingsToUi，改过的设置没同步回去就被覆盖了。
    # 这条盯住"每个写入设置的地方都要回写快照"。
    web = os.path.join(ROOT, "vidslim", "web")
    src = {}
    for name in ("app.js", "appearance.js", "bridge.js"):
        with open(os.path.join(web, name), encoding="utf-8") as fh:
            src[name] = fh.read()
    check("bridge 暴露了 vsPatchCfg",
          "window.vsPatchCfg = function" in src["bridge.js"])
    check("主题存盘后同步快照",
          "_patchCfg({theme: choice})" in src["appearance.js"])
    check("自定义色存盘后同步快照",
          'patch[key] = r.value' in src["appearance.js"])
    check("恢复默认后同步快照",
          "patch[key] = ''" in src["appearance.js"])
    check("通用保存入口 applySetting 同步快照",
          "window.vsPatchCfg(patch)" in src["app.js"])
    # 外观模块拿不到 bridge 的私有 LAST_CFG，直写会是空操作 —— 盯住别退回去
    check("appearance 不直接写 LAST_CFG",
          "LAST_CFG.theme = choice" not in src["appearance.js"]
          and "LAST_CFG[key]" not in src["appearance.js"])

    print("\n" + "=" * 56)
    print("结果：通过 %d　失败 %d" % (PASS, FAIL))
    print("=" * 56)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
