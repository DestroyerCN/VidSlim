/* ============================================================
   配色

   四种模式并列：深色 / 浅色 / 跟随系统 / 自定义
     深色、浅色   固定的两套
     跟随系统     读系统偏好，动态切
     自定义       用户给背景色和强调色，程序据此判断该配深字还是浅字

   **自定义模式下明暗怎么定**：看背景色的相对亮度（WCAG 公式）。
   亮背景配深色文字，暗背景配浅色文字 —— 用户给什么背景色都不会糊。

   **真正干活的只有 CSS**：这里只负责往 <html> 上挂属性、写变量。
   灰阶、提亮层、悬停态全在 style.css 里用 color-mix 从源色派生。
   ============================================================ */

(function () {
  'use strict';

  var THEME_KEY = 'vidslim.theme';
  var BG_KEY = 'vidslim.customBg';
  var ACCENT_KEY = 'vidslim.customAccent';
  var TEXT_KEY = 'vidslim.customText';

  var mql = window.matchMedia
    ? window.matchMedia('(prefers-color-scheme: light)')
    : null;

  /* #rrggbb → 相对亮度（WCAG 2.x）。决定自定义背景该配深字还是浅字。 */
  function luminance(hex) {
    var m = /^#?([0-9a-f]{6})$/i.exec(hex || '');
    if (!m) return null;
    var v = m[1];
    var rgb = [
      parseInt(v.slice(0, 2), 16),
      parseInt(v.slice(2, 4), 16),
      parseInt(v.slice(4, 6), 16)
    ].map(function (c) {
      c = c / 255;
      return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2];
  }

  /* 当前实际该用深色还是浅色（写到 data-theme）。
     custom 模式下由背景亮度决定；没给背景就按深色兜底。 */
  function resolveMode() {
    var root = document.documentElement;
    var t = root.dataset.themeChoice || 'dark';

    if (t === 'system') {
      return (mql && mql.matches) ? 'light' : 'dark';
    }
    if (t === 'custom') {
      var lum = luminance(root.dataset.customBg || '');
      if (lum === null) return 'dark';
      // 亮度超过这个阈值就当作浅色底，配深色文字
      return lum > 0.35 ? 'light' : 'dark';
    }
    return t === 'light' ? 'light' : 'dark';
  }

  /* 用户存过的自定义色。**不能从 CSS 变量里读** ——
     切到深色模式时变量已经被清掉了，再切回自定义就读不回来。 */
  var STASH = {bg: '', accent: '', text: ''};

  /* 把自定义色写进 <html>。空值 = 清掉内联变量，让 CSS 默认值生效。

     **只有 custom 模式下才真正写入** —— 自定义色和深浅并列，
     选了深色/浅色/跟随系统时自定义配色应当完全不生效（界面上也置灰），
     否则用户会看到"我明明选了深色，背景却被自定义色改了"。 */
  function applyCustomColors(bg, accent, text, reset) {
    var root = document.documentElement;
    /* STASH 记的是"用户存过的自定义色"，切到别的模式时也要能拿回来。
       所以**传了才覆盖，传空串不清空** —— 原来是无条件赋空，
       后果：任何一次带着空 custom_bg 的 apply()（比如切语言时
       applySettingsToUi 用的是不含自定义色的快照）都会把 STASH 洗掉，
       之后切回"自定义"就恢复不了，界面看起来像被重置了。
       真要清空（用户点"恢复默认"）走 reset=true 那条路径。 */
    if (reset) {
      STASH = {bg: '', accent: '', text: ''};
    } else {
      if (bg) STASH.bg = bg;
      if (accent) STASH.accent = accent;
      if (text) STASH.text = text;
    }

    var active = (root.dataset.themeChoice || 'dark') === 'custom';
    var c = active ? STASH : {bg: '', accent: '', text: ''};

    if (c.bg) {
      root.style.setProperty('--bg-base', c.bg);
      root.dataset.customBg = c.bg;
    } else {
      root.style.removeProperty('--bg-base');
      delete root.dataset.customBg;
    }
    if (c.accent) root.style.setProperty('--accent-source', c.accent);
    else root.style.removeProperty('--accent-source');
    if (c.text) root.style.setProperty('--text-source', c.text);
    else root.style.removeProperty('--text-source');
  }

  /* ---- 压在强调色上的文字颜色 ----
     原来 --on-accent 在 style.css 里写死 #fff。深色强调色当然没问题，
     但用户能把强调色调成任意颜色（含浅黄、浅绿），白字压上去直接糊成一片
     —— 分段控件的选中项尤其明显（2026-12-13 用户报）。

     改成按强调色自身的亮度自动选黑或白，用 WCAG 的相对亮度系数。
     取 0.55 作分界：略偏保守，宁可早点转黑字也不要白字糊掉。 */
  function _parseColor(str) {
    if (!str) return null;
    str = String(str).trim();
    var m = str.match(/^#([0-9a-f]{3}|[0-9a-f]{6})$/i);
    if (m) {
      var h = m[1];
      if (h.length === 3) h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2];
      return [parseInt(h.slice(0, 2), 16),
              parseInt(h.slice(2, 4), 16),
              parseInt(h.slice(4, 6), 16)];
    }
    m = str.match(/^rgba?\(([^)]+)\)$/i);
    if (m) {
      var p = m[1].split(',').map(function (x) { return parseFloat(x); });
      if (p.length >= 3) return [p[0], p[1], p[2]];
    }
    return null;
  }

  function _luminance(rgb) {
    /* WCAG 2.x：先做 sRGB 反伽马，再加权。人眼对绿最敏感、蓝最不敏感 */
    var a = rgb.map(function (v) {
      v = v / 255;
      return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * a[0] + 0.7152 * a[1] + 0.0722 * a[2];
  }

  /* 读实际生效的强调色（可能是 --accent-source，也可能来自内置主题） */
  /* 把任意 CSS 颜色表达式算成 [r,g,b]。
     要处理三种情况：
       1. 直接是 #hex / rgb()  → 正则解析
       2. color-mix(in srgb, A p%, B)  → **自己算**，不指望浏览器
       3. 其它（color(srgb …)）       → 挂临时元素让浏览器求值

     为什么 color-mix 要自己算：把 `color-mix(...)` 赋给临时元素的 color
     再读 computedStyle，在部分 WebView2 / headless 环境下拿回来仍是
     原表达式（没求值），解析直接失败。整个可读性调整就静默失效，
     界面上一点异常都看不出来（2026-12-13 折腾了很久才发现）。
     srgb 空间的混合是线性加权，自己算既准又不依赖渲染。 */
  var _cvEl = null;

  /* 把一段 css 里的 var(--x) 全部换成它的实际值。
     只为解析 color-mix 用 —— 百分比本身经常也是 var 来的，例如
       --text-2: color-mix(in srgb, var(--text-source) var(--text-2-mix), var(--bg-base))
     不展开的话 "var(--text-2-mix)" 会被当成一个颜色，权重算成 1/3。
     （2026-12-13 code review 的 A-1。当前 _resolveColor 的调用点都
     不经过 color-mix，所以是潜伏缺陷，趁早补上。） */
  function _expandVars(str) {
    var root = document.documentElement;
    return String(str).replace(
      /var\(\s*(--[\w-]+)\s*(?:,\s*([^)]*))?\)/g,
      function (whole, name, fallback) {
        var v = getComputedStyle(root).getPropertyValue(name).trim();
        if (!v && fallback !== undefined) v = String(fallback).trim();
        /* 展开结果里可能还有 var（嵌套），递归一次；防死循环限深度 */
        if (/var\(/.test(v) && v !== whole) return _expandVars(v);
        return v || whole;
      });
  }

  function _mixColor(raw) {
    var str = _expandVars(raw);
    var m = str.match(/^color-mix\(\s*in\s+srgb\s*,\s*(.+)\)$/i);
    if (!m) return null;
    /* 拆成若干「颜色 百分比」项。颜色里不会有逗号（hex / rgb 除外），
       本项目只用 hex —— var() 已经在上面展开掉了。 */
    var parts = m[1].match(/([^,\s]+)\s*([\d.]+%)?/g);
    if (!parts || parts.length < 2) return null;
    var acc = [0, 0, 0], total = 0;
    for (var i = 0; i < parts.length; i++) {
      var pm = parts[i].trim().match(/^(.+?)\s*([\d.]+%)?$/);
      if (!pm) return null;
      var c = _parseColor(pm[1].trim());
      if (!c) {
        /* 可能是 rgb()/color() 这类，交给浏览器求值后再解析 */
        c = _resolveViaDom(pm[1].trim());
        if (!c) return null;
      }
      var w = pm[2] ? parseFloat(pm[2]) / 100 : (100 / parts.length) / 100;
      acc[0] += c[0] * w; acc[1] += c[1] * w; acc[2] += c[2] * w;
      total += w;
    }
    if (total <= 0) return null;
    return [acc[0] / total, acc[1] / total, acc[2] / total];
  }

  function _resolveViaDom(cssColor) {
    if (!cssColor) return null;
    if (!_cvEl) {
      _cvEl = document.createElement('span');
      _cvEl.style.cssText =
        'position:absolute;left:-9999px;top:0;width:0;height:0';
      document.body.appendChild(_cvEl);
    }
    _cvEl.style.color = '';
    _cvEl.style.color = cssColor;
    return _parseColor(getComputedStyle(_cvEl).color);
  }

  function _resolveColor(cssColor) {
    if (!cssColor) return null;
    cssColor = String(cssColor).trim();
    var direct = _parseColor(cssColor);
    if (direct) return direct;
    /* var(--x) 先换成实际值再递归 */
    var vm = cssColor.match(/^var\(\s*(--[\w-]+)\s*(?:,\s*(.+))?\)$/);
    if (vm) {
      var vv = getComputedStyle(document.documentElement)
        .getPropertyValue(vm[1]).trim();
      if (!vv && vm[2]) vv = vm[2].trim();
      return vv ? _resolveColor(vv) : null;
    }
    var mixed = _mixColor(cssColor);
    if (mixed) return mixed;
    return _resolveViaDom(cssColor);
  }

  function _currentAccent() {
    var v = getComputedStyle(document.documentElement)
      .getPropertyValue('--accent-source').trim();
    if (!v) v = getComputedStyle(document.documentElement)
      .getPropertyValue('--accent').trim();
    return v;
  }

  function syncOnAccent() {
    var root = document.documentElement;
    var rgb = _resolveColor(_currentAccent());
    /* 拿不到颜色就别乱改，退回白字（深色强调是默认情况） */
    var onAccent = '#ffffff';
    if (rgb) onAccent = _luminance(rgb) > 0.55 ? '#101216' : '#ffffff';
    root.style.setProperty('--on-accent', onAccent);
  }

  /* ---- 强调色只做一件事：保证"压在它上面的文字"读得清 ----
     ⚠️ 不要去改 --accent 本身。
     曾经做过"对比度不够就把强调色往黑压"，结果是用户选的亮色
     （比如天蓝）被压成暗蓝，颜色白选了 —— 自定义强调色的意义就没了
     （2026-12-13 用户指出）。

     正确分工：
       · 强调色（--accent）   → 原样用，用户选什么就是什么
       · 压在它上面的文字     → 由 --on-accent 按亮度自动取黑/白
     内置强调色都是中等偏深的蓝，白字够对比；用户选亮色时，
     这个函数会把文字换成深色，色块本身保持不变。
     这是唯一需要控制的地方，其余控件一律不动。 */
  /* ---- --accent-ink：强调色"当文字用"时的版本 ----
     大量控件把强调色直接当前景色用（选中项文字、徽章、链接、状态字…），
     约 20 处。用户把强调色调成亮色后这些字在白底上就消失。

     ⚠️ 关键：**不动 --accent 本身**。
     曾经试过"对比度不够就把 --accent 压深"，结果用户选的亮色被压成暗色，
     等于自定义白选了（2026-12-13 用户指出）。

     现在的分工：
       --accent      色块、描边、对勾底色 → 原样，用户选什么就是什么
       --accent-ink  强调色当**文字**时 → 保证可读，必要时向黑/白压
     两者色相一致，只是亮度按需调整。CSS 里把 `color:var(--accent)`
     换成 `color:var(--accent-ink)` 即可，色块那边一行都不用动。 */
  function _bgBase() {
    var v = getComputedStyle(document.documentElement)
      .getPropertyValue('--bg').trim();
    var rgb = _resolveColor(v);
    if (rgb) return rgb;
    var light = document.documentElement.dataset.theme === 'light';
    return light ? [244, 245, 247] : [26, 28, 31];
  }

  function _ratio(a, b) {
    var L1 = _luminance(a), L2 = _luminance(b);
    var hi = Math.max(L1, L2), lo = Math.min(L1, L2);
    return (hi + 0.05) / (lo + 0.05);
  }

  function _toHex(rgb) {
    return '#' + rgb.map(function (v) {
      var s = Math.max(0, Math.min(255, Math.round(v))).toString(16);
      return s.length < 2 ? '0' + s : s;
    }).join('');
  }

  function syncAccentInk() {
    var root = document.documentElement;
    var accent = _resolveColor(getComputedStyle(root)
      .getPropertyValue('--accent').trim());
    if (!accent) { root.style.removeProperty('--accent-ink'); return; }

    var base = _resolveColor(getComputedStyle(root)
      .getPropertyValue('--bg').trim()) || _bgBase();

    /* 前提：强调色与底色的对比已经够（内置色、或用户选的深色），
       直接原样用，不要无端改变观感。 */
    if (_ratio(accent, base) >= 4.5) {
      root.style.removeProperty('--accent-ink');
      return;
    }

    /* 不够就调亮度：浅底往黑压、深底往白提。
       每一步 8%，最多 12 步。找到第一个达标的就停 —— 尽量贴近原色。 */
    var towardLight = _luminance(base) < 0.5;   // 深底 → 提亮
    var best = accent;
    for (var i = 1; i <= 12; i++) {
      var k = i * 0.08;
      var cand = accent.map(function (v) {
        return towardLight ? v + (255 - v) * k : v * (1 - k);
      });
      best = cand;
      if (_ratio(cand, base) >= 4.5) break;
    }
    root.style.setProperty('--accent-ink', _toHex(best));
  }

  function applyMode() {
    var mode = resolveMode();
    var root = document.documentElement;
    root.dataset.theme = mode;
    /* 给浏览器自己也报一声：原生控件（滚动条、下拉）跟着变 */
    root.style.colorScheme = mode;
    /* 主题一定，强调色就定了，压在它上面的文字颜色跟着算一次。
       放这里是因为所有切主题的路径最终都会走 applyMode ——
       散在各处调容易漏（尤其自定义强调色那条）。 */
    try { syncOnAccent(); } catch (e) { /* 算不出来就用 CSS 里的默认值 */ }
    /* 强调色当文字用时的可读版本（只影响 color，色块一律不动） */
    try { syncAccentInk(); } catch (e) { /* 同上 */ }
    if (window.dispatchEvent) {
      window.dispatchEvent(new CustomEvent('vidslim:themechange',
        {detail: {mode: mode}}));
    }
  }

  /* ---- 对外 ---- */

  var Theme = {
    /* 从后端设置里同步过来。值都可能是空串 */
    apply: function (cfg) {
      if (!cfg) return;
      var choice = cfg.theme || 'dark';
      document.documentElement.dataset.themeChoice = choice;
      /* 自定义色先归位再算明暗。顺序不能反：applyCustomColors 里要读
         themeChoice 判断"当前是不是自定义模式"，而 resolveMode() 又要读
         它写好的 customBg。 */
      applyCustomColors(cfg.custom_bg || '', cfg.custom_accent || '',
                        cfg.custom_text || '');
      applyMode();
      try {
        localStorage.setItem(THEME_KEY, choice);
        /* 缓存也要跟着写完整。原来这里写的是 cfg 里的值（可能为空串），
           下次 bootstrapFromCache 读出来就只剩空 —— 表现为重启后自定义色丢失。 */
        if (STASH.bg) localStorage.setItem(BG_KEY, STASH.bg);
        if (STASH.accent) localStorage.setItem(ACCENT_KEY, STASH.accent);
        if (STASH.text) localStorage.setItem(TEXT_KEY, STASH.text);
      } catch (e) { /* 隐私模式写不进去，不影响使用 */ }
    },

    /* 启动时先按缓存上一份，避免闪一下默认色再变。
       后端设置回来后会覆盖成权威值。 */
    bootstrapFromCache: function () {
      try {
        var choice = localStorage.getItem(THEME_KEY) || 'dark';
        document.documentElement.dataset.themeChoice = choice;
        applyCustomColors(localStorage.getItem(BG_KEY) || '',
                          localStorage.getItem(ACCENT_KEY) || '',
                          localStorage.getItem(TEXT_KEY) || '');
        applyMode();
      } catch (e) {
        document.documentElement.dataset.themeChoice = 'dark';
        applyMode();
      }
    },

    current: function () {
      return document.documentElement.dataset.themeChoice || 'dark';
    },

    /* 只改模式，不落盘（落盘由调用方走 set_setting）。
       切换模式要重新写一遍自定义变量：从"自定义"切走时得把覆盖去掉，
       切回"自定义"时又得把用户存过的色装回去。 */
    preview: function (choice) {
      document.documentElement.dataset.themeChoice = choice;
      var c = Theme.colors();
      applyCustomColors(c.bg, c.accent, c.text);
      applyMode();
    },

    /* 只改自定义色，不落盘。取色器拖动时用，要能立刻看到效果。
       传 undefined 表示"该项不变"，传空串表示"清掉"。 */
    previewColors: function (bg, accent, text) {
      var cur = Theme.colors();
      /* 传空串 = 这一项要清掉（取色器里的"恢复默认"）。
         applyCustomColors 现在不会因为收到空串就清 STASH，
         所以这里先把要清的那几项从 STASH 里摘掉，再让它整体重算。 */
      if (bg === '') STASH.bg = '';
      if (accent === '') STASH.accent = '';
      if (text === '') STASH.text = '';
      applyCustomColors(bg === undefined ? cur.bg : (bg || ''),
                        accent === undefined ? cur.accent : (accent || ''),
                        text === undefined ? cur.text : (text || ''));
      // 自定义模式下背景变了，明暗判断要跟着重算
      if (Theme.current() === 'custom') applyMode();
    },

    /* 用户存过的自定义色（不论当前是不是自定义模式都返回）。
       取色器和"切回自定义"都要靠它。 */
    colors: function () {
      return {bg: STASH.bg, accent: STASH.accent, text: STASH.text};
    }
  };

  /* 系统主题变了：只有选了"跟随系统"才需要重算 */
  if (mql) {
    var onSystemChange = function () {
      if (Theme.current() === 'system') applyMode();
    };
    if (mql.addEventListener) mql.addEventListener('change', onSystemChange);
    else if (mql.addListener) mql.addListener(onSystemChange);
  }

  window.VSTheme = Theme;
})();
