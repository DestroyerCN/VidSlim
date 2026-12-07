/* ============================================================
   外观设置的交互

   三段模式 + 两个取色器。取值都走后端 set_setting 存盘，
   本地只负责"立刻看到效果"。
   ============================================================ */

(function () {
  'use strict';

  var HEX = /^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/;

  function call(method, key, value) {
    if (typeof VSACT === 'undefined' || typeof window.pywebview === 'undefined') {
      return Promise.resolve({ok: true});
    }
    return VSACT.saveSetting(key, value);
  }

  /* ---- 显示模式 ---- */

  function syncThemeSeg(choice) {
    var seg = document.getElementById('seg-theme');
    if (!seg) return;
    seg.querySelectorAll('button').forEach(function (b) {
      b.classList.toggle('active', b.dataset.themeChoice === choice);
    });
  }

  function bindThemeSeg() {
    var seg = document.getElementById('seg-theme');
    if (!seg || seg.dataset.bound) return;
    seg.dataset.bound = '1';
    seg.addEventListener('click', function (e) {
      var btn = e.target.closest('button[data-theme-choice]');
      if (!btn) return;
      var choice = btn.dataset.themeChoice;
      var prev = window.VSTheme.current();
      // 先预览，失败再弹回去 —— 让用户立刻看到效果
      window.VSTheme.preview(choice);
      syncThemeSeg(choice);
      call('set_setting', 'theme', choice).then(function (r) {
        if (!r || !r.ok) {
          window.VSTheme.preview(prev);
          syncThemeSeg(prev);
        }
      }).catch(function () {
        window.VSTheme.preview(prev);
        syncThemeSeg(prev);
      });
    });
  }

  /* ---- 取色器 ----
     三个入口都要能用：色块、文本框、恢复按钮。
     文本框允许中途输入不完整，只在合法时才应用。 */

  function norm(v) {
    v = (v || '').trim();
    if (!HEX.test(v)) return '';
    if (v.length === 4) {
      v = '#' + v[1] + v[1] + v[2] + v[2] + v[3] + v[3];
    }
    return v.toLowerCase();
  }

  function applyColors(bg, accent) {
    var root = document.documentElement;
    if (bg) root.style.setProperty('--bg-base', bg);
    else root.style.removeProperty('--bg-base');
    if (accent) root.style.setProperty('--accent-source', accent);
    else root.style.removeProperty('--accent-source');
  }

  /* 把当前值同步到两个控件上。
     color 输入不能为空，所以空值时禁用 + 显示默认色。 */
  function syncColorField(kind, value) {
    var pick = document.getElementById('pick-' + kind);
    var text = document.getElementById('text-' + kind);
    if (!pick || !text) return;
    text.value = value || '';
    if (value) {
      pick.value = value;
      pick.disabled = false;
    } else {
      // 没有自定义值时，取色器停在一个代表性颜色上但不生效
      pick.value = kind === 'bg'
        ? (document.documentElement.dataset.theme === 'light'
            ? '#f4f5f7' : '#141518')
        : '#2f7cf6';
      pick.disabled = false;
    }
  }

  function currentColors() {
    var bg = document.getElementById('text-bg');
    var accent = document.getElementById('text-accent');
    return {
      bg: bg ? norm(bg.value) : '',
      accent: accent ? norm(accent.value) : ''
    };
  }

  function saveColor(kind, value) {
    var key = kind === 'bg' ? 'custom_bg' : 'custom_accent';
    var c = currentColors();
    applyColors(c.bg, c.accent);
    call('set_setting', key, value).then(function (r) {
      if (r && r.ok) {
        syncColorField(kind, r.value || '');
      }
    });
  }

  function bindColorField(kind) {
    var pick = document.getElementById('pick-' + kind);
    var text = document.getElementById('text-' + kind);
    var reset = document.getElementById('reset-' + kind);
    if (!pick || !text || !reset) return;
    if (pick.dataset.bound) return;
    pick.dataset.bound = '1';
    text.dataset.bound = '1';
    reset.dataset.bound = '1';

    // 拖色块：input 事件持续触发，只改本地，松手（change）才存盘
    pick.addEventListener('input', function () {
      var v = pick.value;
      text.value = v;
      var c = currentColors();
      applyColors(kind === 'bg' ? v : c.bg, kind === 'accent' ? v : c.accent);
    });
    pick.addEventListener('change', function () {
      saveColor(kind, pick.value);
    });

    // 手打色值：合法就应用，不合法不报错（用户可能正在敲）
    text.addEventListener('input', function () {
      var v = norm(text.value);
      if (!v) return;
      var c = currentColors();
      applyColors(kind === 'bg' ? v : c.bg, kind === 'accent' ? v : c.accent);
    });
    text.addEventListener('change', function () {
      var v = norm(text.value);
      if (!v) {
        // 敲完还是非法：回滚到当前生效值
        syncColorField(kind, '');
        var c = currentColors();
        applyColors(c.bg, c.accent);
        return;
      }
      text.value = v;
      saveColor(kind, v);
    });

    // 恢复 = 清空，交还明暗模式的默认色
    reset.addEventListener('click', function () {
      text.value = '';
      saveColor(kind, '');
      syncColorField(kind, '');
    });
  }

  /* ---- 从设置同步过来 ---- */

  function applyFromSettings(cfg) {
    if (!cfg) return;
    var choice = cfg.theme || 'dark';
    syncThemeSeg(choice);
    syncColorField('bg', cfg.custom_bg || '');
    syncColorField('accent', cfg.custom_accent || '');
    window.VSTheme.apply(cfg);
  }

  function init() {
    bindThemeSeg();
    bindColorField('bg');
    bindColorField('accent');
    // 页面刚起来时后端设置可能还没回来，先按缓存同步一次，
    // 否则三个模式按钮全都不高亮（看着像"没选中任何一项"）。
    syncThemeSeg(window.VSTheme ? window.VSTheme.current() : 'dark');
  }

  window.VSAppearance = {
    init: init,
    apply: applyFromSettings
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
