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

  function applyMode() {
    var mode = resolveMode();
    var root = document.documentElement;
    root.dataset.theme = mode;
    /* 给浏览器自己也报一声：原生控件（滚动条、下拉）跟着变 */
    root.style.colorScheme = mode;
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
