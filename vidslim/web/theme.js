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
  function _currentAccent() {
    var v = getComputedStyle(document.documentElement)
      .getPropertyValue('--accent-source').trim();
    if (!v) v = getComputedStyle(document.documentElement)
      .getPropertyValue('--accent').trim();
    return v;
  }

  function syncOnAccent() {
    var root = document.documentElement;
    var rgb = _parseColor(_currentAccent());
    /* 拿不到颜色就别乱改，退回白字（深色强调是默认情况） */
    var onAccent = '#ffffff';
    if (rgb) onAccent = _luminance(rgb) > 0.55 ? '#101216' : '#ffffff';
    root.style.setProperty('--on-accent', onAccent);
  }

  /* ---- 强调色当文字用时的可读性 ----
     选中项（.nav-item.active / .n-item.active）的**文字就是强调色本身**。
     用户把强调色调成浅色（浅黄、淡粉）后，这些字在白底上直接消失
     —— 与"--on-accent"是同一个病的另一面：那个是"压在强调色上的字"，
     这个是"把强调色当字"。2026-12-13 用户连着报了两处。

     做法：量强调色与当前页面底色的对比度，不足 4.5:1 就逐步压深
     （向黑色混），直到达标或到底。压深而不是换色 —— 保持色相不变，
     用户选的还是那个颜色，只是深了一点。 */
  function _bgBase() {
    var v = getComputedStyle(document.documentElement)
      .getPropertyValue('--bg').trim();
    var rgb = _parseColor(v);
    if (rgb) return rgb;
    /* 取不到就按主题猜：浅色 #f4f5f7，深色 #1a1c21 */
    var light = document.documentElement.dataset.theme === 'light';
    return light ? [244, 245, 247] : [26, 28, 31];
  }

  function _ratio(a, b) {
    var L1 = _luminance(a), L2 = _luminance(b);
    var hi = Math.max(L1, L2), lo = Math.min(L1, L2);
    return (hi + 0.05) / (lo + 0.05);
  }

  function syncAccentReadable() {
    var root = document.documentElement;
    var base = _bgBase();
    var src = _parseColor(getComputedStyle(root)
      .getPropertyValue('--accent-source').trim());

    /* 没自定义就用 CSS 里那套（内置强调色已经调好，别多此一举） */
    if (!src) {
      root.style.removeProperty('--accent');
      return;
    }

    /* 从原色开始，每次向黑压 8%，最多 12 步（96% 压深，几乎到黑） */
    var best = src;
    for (var i = 0; i <= 12; i++) {
      var k = 1 - i * 0.08;
      var cand = [src[0] * k, src[1] * k, src[2] * k];
      if (_ratio(cand, base) >= 4.5) { best = cand; break; }
      best = cand;
    }
    var hex = '#' + best.map(function (v) {
      var s = Math.max(0, Math.min(255, Math.round(v))).toString(16);
      return s.length < 2 ? '0' + s : s;
    }).join('');
    root.style.setProperty('--accent', hex);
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
    /* 强调色当文字用时的可读性也要跟着算（用户自定义浅色强调色时必需） */
    try { syncAccentReadable(); } catch (e) { /* 同上 */ }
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
