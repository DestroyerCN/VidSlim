/* ============================================================
   外观设置的交互

   四种显示模式 + 两个自定义色。取值都走后端 set_setting 存盘，
   本地只负责"立刻看到效果"。

   取色弹层是**自己画的**（HSV 方块 + 色相条 + HEX），不用原生
   <input type="color">：原生弹窗是系统控件，不受主题控制，
   在自定义配色下会格格不入。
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

  /* 设置改成功后，把新值写回 bridge 那份快照。
     LAST_CFG 是 bridge 的私有变量，切语言时它会被拿来重跑
     applySettingsToUi —— 不同步的话，切一次语言就把刚改的外观
     回退成启动时那份（用户 2026-12-10 报的那个"变回启动时的模式"）。 */
  function _patchCfg(patch) {
    if (typeof window.vsPatchCfg === 'function') window.vsPatchCfg(patch);
  }

  function norm(v) {
    v = (v || '').trim();
    if (!HEX.test(v)) return '';
    if (v.length === 4) {
      v = '#' + v[1] + v[1] + v[2] + v[2] + v[3] + v[3];
    }
    return v.toLowerCase();
  }

  /* ---- 颜色换算 ---- */

  function hexToRgb(hex) {
    var v = norm(hex);
    if (!v) return null;
    return [parseInt(v.slice(1, 3), 16),
            parseInt(v.slice(3, 5), 16),
            parseInt(v.slice(5, 7), 16)];
  }

  function rgbToHex(r, g, b) {
    function h(n) {
      n = Math.max(0, Math.min(255, Math.round(n)));
      return (n < 16 ? '0' : '') + n.toString(16);
    }
    return '#' + h(r) + h(g) + h(b);
  }

  function rgbToHsv(r, g, b) {
    r /= 255; g /= 255; b /= 255;
    var max = Math.max(r, g, b), min = Math.min(r, g, b);
    var h = 0, s = 0, v = max;
    var d = max - min;
    if (max !== 0) s = d / max;
    if (d !== 0) {
      if (max === r) h = ((g - b) / d + (g < b ? 6 : 0));
      else if (max === g) h = (b - r) / d + 2;
      else h = (r - g) / d + 4;
      h *= 60;
    }
    return {h: h, s: s, v: v};
  }

  function hsvToRgb(h, s, v) {
    var c = v * s;
    var x = c * (1 - Math.abs((h / 60) % 2 - 1));
    var m = v - c;
    var r = 0, g = 0, b = 0;
    if (h < 60) { r = c; g = x; }
    else if (h < 120) { r = x; g = c; }
    else if (h < 180) { g = c; b = x; }
    else if (h < 240) { g = x; b = c; }
    else if (h < 300) { r = x; b = c; }
    else { r = c; b = x; }
    return [(r + m) * 255, (g + m) * 255, (b + m) * 255];
  }

  function hsvToHex(h, s, v) {
    var rgb = hsvToRgb(h, s, v);
    return rgbToHex(rgb[0], rgb[1], rgb[2]);
  }

  /* ---- 显示模式 ---- */

  function syncThemeSeg(choice) {
    var seg = document.getElementById('seg-theme');
    if (!seg) return;
    seg.querySelectorAll('button').forEach(function (b) {
      b.classList.toggle('active', b.dataset.themeChoice === choice);
    });
    // 未选「自定义」时，下面的自定义配色整块置灰不可点
    var box = document.getElementById('custom-colors');
    if (box) box.classList.toggle('is-off', choice !== 'custom');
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
          return;
        }
        /* 存成功了要把这份快照同步过去。
           LAST_CFG 是启动时那一份，切语言时 applyLanguage 会拿它重跑
           applySettingsToUi —— 不同步的话，界面会回到"启动时的主题"
           （用户 2026-12-10 报：启动时浅色，切语言又变回浅色，
           即使中途改过别的模式）。 */
        _patchCfg({theme: choice});
      }).catch(function () {
        window.VSTheme.preview(prev);
        syncThemeSeg(prev);
      });
    });
  }

  /* ---- 取色弹层 ----
     一个弹层服务两个色块：打开时记住 kind，拖动时改对应变量。 */

  var POP = null;      // 弹层根节点
  var POP_KIND = '';   // 'bg' | 'accent'
  var POP_HSV = {h: 220, s: 1, v: 1};
  var POP_DOM = {};

  function buildPop() {
    if (POP) return POP;
    POP = document.createElement('div');
    POP.className = 'color-pop';
    POP.innerHTML =
      '<div class="cp-sv">' +
        '<div class="cp-sv-w"></div>' +
        '<div class="cp-sv-k"></div>' +
        '<div class="cp-dot"></div>' +
      '</div>' +
      '<div class="cp-hue"><div class="cp-hue-dot"></div></div>' +
      '<div class="cp-foot">' +
        '<div class="cp-preview"></div>' +
        '<input class="cp-hex" maxlength="7" spellcheck="false">' +
      '</div>';
    document.body.appendChild(POP);

    POP_DOM.sv = POP.querySelector('.cp-sv');
    POP_DOM.svW = POP.querySelector('.cp-sv-w');
    POP_DOM.svK = POP.querySelector('.cp-sv-k');
    POP_DOM.dot = POP.querySelector('.cp-dot');
    POP_DOM.hue = POP.querySelector('.cp-hue');
    POP_DOM.hueDot = POP.querySelector('.cp-hue-dot');
    POP_DOM.preview = POP.querySelector('.cp-preview');
    POP_DOM.hex = POP.querySelector('.cp-hex');

    bindSvDrag();
    bindHueDrag();
    POP_DOM.hex.addEventListener('input', function () {
      var v = norm(POP_DOM.hex.value);
      if (!v) return;
      var rgb = hexToRgb(v);
      var hsv = rgbToHsv(rgb[0], rgb[1], rgb[2]);
      // 灰阶的色相保持原值，否则拖一下 Hue 就跳
      if (hsv.s > 0) POP_HSV.h = hsv.h;
      POP_HSV.s = hsv.s;
      POP_HSV.v = hsv.v;
      paintPop();
      liveApply(v);
    });
    POP_DOM.hex.addEventListener('change', function () {
      var v = norm(POP_DOM.hex.value);
      if (!v) { POP_DOM.hex.value = currentValue(); return; }
      POP_DOM.hex.value = v;
      commit(v);
    });

    // 点弹层外面就关掉
    document.addEventListener('mousedown', function (e) {
      if (!POP.classList.contains('open')) return;
      if (POP.contains(e.target)) return;
      if (e.target.closest && e.target.closest('.color-chip')) return;
      closePop();
    });
    return POP;
  }

  function paintPop() {
    var h = POP_HSV.h, s = POP_HSV.s, v = POP_HSV.v;
    // 方块底色用当前色相的纯色，再叠白（横向）与黑（纵向）
    POP_DOM.sv.style.background =
      'hsl(' + h + ',100%,50%)';
    POP_DOM.dot.style.left = (s * 100) + '%';
    POP_DOM.dot.style.top = ((1 - v) * 100) + '%';
    POP_DOM.hueDot.style.left = (h / 360 * 100) + '%';
    var hex = hsvToHex(h, s, v);
    POP_DOM.preview.style.background = hex;
    if (document.activeElement !== POP_DOM.hex) POP_DOM.hex.value = hex;
    POP_DOM.hex.dataset.value = hex;
  }

  function currentValue() {
    var c = window.VSTheme.colors();
    return c[POP_KIND] || '';
  }

  /* 拖动时只改本地、不存盘 */
  function liveApply(hex) {
    var c = window.VSTheme.colors();
    if (POP_KIND === 'bg') window.VSTheme.previewColors(hex, undefined, undefined);
    else if (POP_KIND === 'accent') window.VSTheme.previewColors(undefined, hex, undefined);
    else window.VSTheme.previewColors(undefined, undefined, hex);
    syncChip(POP_KIND, hex);
  }

  /* 松手才存盘 */
  var KEY_OF = {bg: 'custom_bg', accent: 'custom_accent', text: 'custom_text'};

  function commit(hex) {
    var key = KEY_OF[POP_KIND] || 'custom_bg';
    liveApply(hex);
    call('set_setting', key, hex).then(function (r) {
      if (r && r.ok) {
        syncChip(POP_KIND, r.value || '');
        /* 同步到快照 —— 否则切语言时 applySettingsToUi 拿旧快照
           重跑一遍，刚选的颜色会被回退成启动时那份（同 theme 那个坑）。 */
        var patch = {};
        patch[key] = r.value || '';
        _patchCfg(patch);
        if (r.value) {
          var rgb = hexToRgb(r.value);
          var hsv = rgbToHsv(rgb[0], rgb[1], rgb[2]);
          if (hsv.s > 0) POP_HSV.h = hsv.h;
          POP_HSV.s = hsv.s;
          POP_HSV.v = hsv.v;
          paintPop();
        }
      }
    });
  }

  function bindSvDrag() {
    var dragging = false;
    function pick(e) {
      var r = POP_DOM.sv.getBoundingClientRect();
      var s = (e.clientX - r.left) / r.width;
      var v = 1 - (e.clientY - r.top) / r.height;
      POP_HSV.s = Math.max(0, Math.min(1, s));
      POP_HSV.v = Math.max(0, Math.min(1, v));
      paintPop();
      liveApply(hsvToHex(POP_HSV.h, POP_HSV.s, POP_HSV.v));
    }
    POP_DOM.sv.addEventListener('mousedown', function (e) {
      dragging = true;
      pick(e);
      e.preventDefault();
    });
    document.addEventListener('mousemove', function (e) {
      if (dragging) pick(e);
    });
    document.addEventListener('mouseup', function () {
      if (!dragging) return;
      dragging = false;
      commit(hsvToHex(POP_HSV.h, POP_HSV.s, POP_HSV.v));
    });
  }

  function bindHueDrag() {
    var dragging = false;
    function pick(e) {
      var r = POP_DOM.hue.getBoundingClientRect();
      var h = (e.clientX - r.left) / r.width * 360;
      POP_HSV.h = Math.max(0, Math.min(360, h));
      paintPop();
      liveApply(hsvToHex(POP_HSV.h, POP_HSV.s, POP_HSV.v));
    }
    POP_DOM.hue.addEventListener('mousedown', function (e) {
      dragging = true;
      pick(e);
      e.preventDefault();
    });
    document.addEventListener('mousemove', function (e) {
      if (dragging) pick(e);
    });
    document.addEventListener('mouseup', function () {
      if (!dragging) return;
      dragging = false;
      commit(hsvToHex(POP_HSV.h, POP_HSV.s, POP_HSV.v));
    });
  }

  function openPop(kind, chip) {
    buildPop();
    POP_KIND = kind;
    // 从当前生效值起步；没有自定义值就用明暗模式的默认色
    var start = currentValue();
    if (!start) {
      var dark = document.documentElement.dataset.theme !== 'light';
      if (kind === 'bg') start = dark ? '#141518' : '#f4f5f7';
      else if (kind === 'accent') start = '#2f7cf6';
      else start = dark ? '#e9ebef' : '#1a1c21';
    }
    var rgb = hexToRgb(start);
    var hsv = rgbToHsv(rgb[0], rgb[1], rgb[2]);
    POP_HSV.h = hsv.h;
    POP_HSV.s = hsv.s;
    POP_HSV.v = hsv.v;
    paintPop();
    POP.classList.add('open');

    // 定位：**放在色块这一整行控件的右侧**，避开同一行的"恢复"按钮。
    // 只按色块右缘算会正好压住恢复按钮（量过：色块 636~688，
    // 恢复按钮 696~741）。所以取整行最右那个控件的右缘做起点。
    var r = chip.getBoundingClientRect();
    var row = chip.closest('.color-field');
    var anchorRight = r.right;
    if (row) {
      var kids = row.querySelectorAll('button');
      for (var i = 0; i < kids.length; i++) {
        var kr = kids[i].getBoundingClientRect();
        if (kr.right > anchorRight) anchorRight = kr.right;
      }
    }

    var w = POP.offsetWidth, h = POP.offsetHeight;
    var left = anchorRight + 10;
    var top = r.top - 6;

    if (left + w > window.innerWidth - 8) {
      // 右侧放不下 → 放左侧（弹层右缘对齐色块左缘）
      left = r.left - w - 10;
      if (left < 8) {
        // 左右都放不下 → 退回色块下方
        left = Math.max(8, Math.min(r.left, window.innerWidth - w - 8));
        top = r.bottom + 8;
        if (top + h > window.innerHeight - 8) top = r.top - h - 8;
      }
    }
    top = Math.max(8, Math.min(top, window.innerHeight - h - 8));
    POP.style.left = Math.max(8, left) + 'px';
    POP.style.top = Math.max(8, top) + 'px';
  }

  function closePop() {
    if (POP) POP.classList.remove('open');
    POP_KIND = '';
  }

  /* ---- 色块按钮 ---- */

  function syncChip(kind, value) {
    var chip = document.getElementById('pick-' + kind);
    if (!chip) return;
    if (value) {
      chip.style.background = value;
      chip.title = value;
    } else {
      // 没有自定义值时显示"当前模式"的代表色，看着不空
      chip.style.background = kind === 'bg' ? 'var(--bg-base)'
        : kind === 'accent' ? 'var(--accent-source)'
        : 'var(--text-source)';
      // 文字色没自定义时，色块显示的是"当前模式自动用的那个颜色"，
      // 不要写死白色 —— 浅色模式下默认文字是深色，显示白会误导。
      chip.title = '';
    }
  }

  function bindChip(kind) {
    var chip = document.getElementById('pick-' + kind);
    var reset = document.getElementById('reset-' + kind);
    if (!chip || !reset || chip.dataset.bound) return;
    chip.dataset.bound = '1';
    reset.dataset.bound = '1';

    chip.addEventListener('click', function () {
      if (POP && POP.classList.contains('open') && POP_KIND === kind) {
        closePop();
        return;
      }
      openPop(kind, chip);
    });

    // 恢复 = 清空，交还给当前模式的默认色
    reset.addEventListener('click', function () {
      var key = KEY_OF[kind] || 'custom_bg';
      if (kind === 'bg') window.VSTheme.previewColors('', undefined, undefined);
      else if (kind === 'accent') window.VSTheme.previewColors(undefined, '', undefined);
      else window.VSTheme.previewColors(undefined, undefined, '');
      syncChip(kind, '');
      closePop();
      call('set_setting', key, '').then(function (r) {
        // 同上：清空也要同步，否则切语言会把刚清掉的颜色又装回去
        if (r && r.ok) {
          var patch = {};
          patch[key] = '';
          _patchCfg(patch);
        }
      });
    });
  }

  /* ---- 从设置同步过来 ---- */

  function applyFromSettings(cfg) {
    if (!cfg) return;
    var choice = cfg.theme || 'dark';
    window.VSTheme.apply(cfg);
    syncThemeSeg(choice);
    syncChip('bg', cfg.custom_bg || '');
    syncChip('accent', cfg.custom_accent || '');
    syncChip('text', cfg.custom_text || '');
  }

  function init() {
    bindThemeSeg();
    bindChip('bg');
    bindChip('accent');
    bindChip('text');
    // 页面刚起来时后端设置可能还没回来，先按缓存同步一次，
    // 否则四个模式按钮全都不高亮（看着像"没选中任何一项"）。
    var choice = window.VSTheme ? window.VSTheme.current() : 'dark';
    syncThemeSeg(choice);
    var c = window.VSTheme
      ? window.VSTheme.colors() : {bg: '', accent: '', text: ''};
    syncChip('bg', c.bg);
    syncChip('accent', c.accent);
    syncChip('text', c.text);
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
