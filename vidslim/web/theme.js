/* ============================================================
   配色

   两层：
     主题模式   dark / light / system —— 决定 --surface 方向和文字明暗
     自定义色   background / accent —— 只覆盖两个源色，其余由 CSS 算

   **真正干活的只有 CSS**：这里只负责往 <html> 上挂属性、写变量。
   灰阶、提亮层、悬停态全在 style.css 里用 color-mix 从源色派生，
   前端一个字都不用算 —— 算的话浅色模式会出现两套颜色不一致。
   ============================================================ */

(function () {
  'use strict';

  var THEME_KEY = 'vidslim.theme';
  var BG_KEY = 'vidslim.customBg';
  var ACCENT_KEY = 'vidslim.customAccent';

  var mql = window.matchMedia
    ? window.matchMedia('(prefers-color-scheme: light)')
    : null;

  /* 当前实际该用深色还是浅色。
     system 时读系统偏好，其余直接用设置值。 */
  function resolveMode() {
    var t = document.documentElement.dataset.themeChoice || 'dark';
    if (t === 'system') {
      return (mql && mql.matches) ? 'light' : 'dark';
    }
    return t === 'light' ? 'light' : 'dark';
  }

  /* 把两个自定义色写进 <html>。
     空值 = 跟随明暗模式，此时清掉内联变量，让 CSS 的默认值生效。 */
  function applyCustomColors(bg, accent) {
    var root = document.documentElement;
    if (bg) root.style.setProperty('--bg-base', bg);
    else root.style.removeProperty('--bg-base');
    if (accent) root.style.setProperty('--accent-source', accent);
    else root.style.removeProperty('--accent-source');
  }

  function applyMode() {
    var mode = resolveMode();
    var root = document.documentElement;
    root.dataset.theme = mode;
    /* 给浏览器自己也报一声：原生控件（滚动条、下拉、取色器）跟着变 */
    root.style.colorScheme = mode;
    // 换模式后通知外层滚动条重算（它按颜色画轨道）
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
      applyCustomColors(cfg.custom_bg || '', cfg.custom_accent || '');
      applyMode();
      try {
        localStorage.setItem(THEME_KEY, choice);
        localStorage.setItem(BG_KEY, cfg.custom_bg || '');
        localStorage.setItem(ACCENT_KEY, cfg.custom_accent || '');
      } catch (e) { /* 隐私模式写不进去，不影响使用 */ }
    },

    /* 启动时先按缓存上一份，避免闪一下默认色再变。
       后端设置回来后会覆盖成权威值。 */
    bootstrapFromCache: function () {
      try {
        var choice = localStorage.getItem(THEME_KEY) || 'dark';
        document.documentElement.dataset.themeChoice = choice;
        applyCustomColors(localStorage.getItem(BG_KEY) || '',
                          localStorage.getItem(ACCENT_KEY) || '');
        applyMode();
      } catch (e) {
        document.documentElement.dataset.themeChoice = 'dark';
        applyMode();
      }
    },

    current: function () {
      return document.documentElement.dataset.themeChoice || 'dark';
    },

    /* 只改模式，不落盘（落盘由调用方走 set_setting） */
    preview: function (choice) {
      document.documentElement.dataset.themeChoice = choice;
      applyMode();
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
