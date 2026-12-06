/**
 * 悬浮滚动条（overlay scrollbar）。
 *
 * 要解决的问题：系统滚动条一旦出现就会占掉 10px 宽度，表格跟着缩 ——
 * 行数变化时界面跳一下，而且右侧永远缺一块。
 *
 * 做法：把系统滚动条宽度设成 0（不占布局、但仍可滚动），
 * 然后在容器右侧**浮一根细条**，位置只跟滚动位置有关。
 * 表格宽度怎么算和它完全无关 —— 这正是腾讯文档、飞书表格的做法。
 *
 * 细条在以下情况变亮：滚动中、鼠标悬停在容器上、拖动细条本身。
 * 平时淡出，不抢视线。
 */
(function () {
  'use strict';

  var THUMB_MIN = 28;      // 细条最短长度（太短就没法抓了）
  var WIDTH = 8;           // 细条视觉宽度
  var FADE_DELAY = 900;    // 多久没操作就淡出

  function makeOverlay(box) {
    if (!box || box.__ovl) return box && box.__ovl;

    var bar = document.createElement('div');
    bar.className = 'ovl-scrollbar';
    var thumb = document.createElement('div');
    thumb.className = 'ovl-scrollbar-thumb';
    bar.appendChild(thumb);
    // 浮在容器内部：父级要 relative（CSS 里已保证）
    box.appendChild(bar);

    var state = { dragging: false, dragY: 0, dragTop: 0, hideTimer: 0 };

    function overflow() {
      return Math.max(0, box.scrollHeight - box.clientHeight);
    }

    /** 按滚动位置摆细条。没得滚就整根藏起来。 */
    function sync() {
      var over = overflow();
      if (over <= 1) {
        bar.classList.remove('show');
        bar.style.display = 'none';
        return;
      }
      bar.style.display = '';
      var track = bar.clientHeight;
      var h = Math.max(THUMB_MIN, Math.round(track * track / box.scrollHeight));
      var maxTop = track - h;
      var top = Math.round(maxTop * (box.scrollTop / over));
      thumb.style.height = h + 'px';
      thumb.style.transform = 'translateY(' + top + 'px)';
    }

    function show() {
      clearTimeout(state.hideTimer);
      bar.classList.add('show');
      sync();
    }

    function scheduleHide() {
      clearTimeout(state.hideTimer);
      state.hideTimer = setTimeout(function () {
        if (!state.dragging) bar.classList.remove('show');
      }, FADE_DELAY);
    }

    // 滚动：立刻显示，停手后淡出
    box.addEventListener('scroll', function () {
      show();
      scheduleHide();
    }, { passive: true });

    // 鼠标进容器：显示（和编辑器一致，鼠标在表格上就能看到位置）
    box.addEventListener('mouseenter', show);
    box.addEventListener('mouseleave', function () {
      if (!state.dragging) scheduleHide();
    });
    // 内容变化（增删行）后要重新算，否则细条长度不更新
    if (typeof ResizeObserver !== 'undefined') {
      new ResizeObserver(function () { sync(); }).observe(box);
    }

    // ---- 拖动细条 ----
    thumb.addEventListener('mousedown', function (e) {
      e.preventDefault();
      e.stopPropagation();
      state.dragging = true;
      state.dragY = e.clientY;
      state.dragTop = box.scrollTop;
      thumb.classList.add('dragging');
      show();
      document.addEventListener('mousemove', onDrag, true);
      document.addEventListener('mouseup', onDragEnd, true);
    });

    function onDrag(e) {
      if (!state.dragging) return;
      var over = overflow();
      var track = bar.clientHeight;
      var h = Math.max(THUMB_MIN, Math.round(track * track / box.scrollHeight));
      var maxTop = track - h;
      if (maxTop <= 0) return;
      var delta = e.clientY - state.dragY;
      // 细条位移 → 内容位移，按比例换算
      box.scrollTop = state.dragTop + delta * (over / maxTop);
    }

    function onDragEnd() {
      state.dragging = false;
      thumb.classList.remove('dragging');
      document.removeEventListener('mousemove', onDrag, true);
      document.removeEventListener('mouseup', onDragEnd, true);
      scheduleHide();
    }

    // 点空白轨道：翻页
    bar.addEventListener('mousedown', function (e) {
      if (e.target === thumb) return;
      var r = thumb.getBoundingClientRect();
      var dir = e.clientY < r.top ? -1 : 1;
      box.scrollTop += dir * box.clientHeight * 0.9;
      show();
      scheduleHide();
    });

    var api = { sync: sync, show: show, refresh: function () { sync(); } };
    box.__ovl = api;
    return api;
  }

  /** 给所有需要悬浮滚动条的容器装上。重复调用安全。 */
  function bindAll() {
    var sels = ['#draft-wrap', '#queue-grid', '.report-list',
                '.rule-list', '.rule-content', '.settings-content'];
    sels.forEach(function (sel) {
      document.querySelectorAll(sel).forEach(function (el) {
        makeOverlay(el);
        el.__ovl.sync();
      });
    });
  }

  window.OverlayScroll = { bindAll: bindAll, of: makeOverlay };
  if (document.readyState !== 'loading') bindAll();
  else document.addEventListener('DOMContentLoaded', bindAll);
})();
