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
 * 显示规则（用户 2026-12-07 定）：**不做淡出**。
 * 内容溢出（条目多到显示不过来）时细条出现，出现后一直亮着，不消失。
 * 没得滚（内容装得下）时整根藏起来。
 */
(function () {
  'use strict';

  var THUMB_MIN = 28;      // 细条最短长度（太短就没法抓了）

  function makeOverlay(box) {
    if (!box || box.__ovl) return box && box.__ovl;

    var bar = document.createElement('div');
    bar.className = 'ovl-scrollbar';
    var thumb = document.createElement('div');
    thumb.className = 'ovl-scrollbar-thumb';
    bar.appendChild(thumb);
    // 细条是容器的第一个子元素，CSS 里用 position:sticky 贴在视口上。
    // 关键：它必须是滚动容器**内部**的 sticky 子元素，才能在滚动时钉住；
    // 放外面（absolute 相对父级）或放内容末尾都钉不住。
    box.insertBefore(bar, box.firstChild);

    var state = { dragging: false, dragY: 0, dragTop: 0 };

    function overflow() {
      return Math.max(0, box.scrollHeight - box.clientHeight);
    }

    /** 按滚动位置摆细条。没得滚就整根藏起来；有得滚就常亮。 */
    function sync() {
      var over = overflow();
      if (over <= 1) {
        bar.style.display = 'none';
        return;
      }
      // 先让它参与布局再量高度：display:none 时 clientHeight 是 0，
      // 拿它算出来的细条长度和位移全会是 0（踩过）。
      bar.style.display = '';
      bar.classList.add('show');   // 常亮：溢出即显示，不淡出
      var track = bar.clientHeight;
      if (track <= 0) return;
      var h = Math.max(THUMB_MIN, Math.round(track * track / box.scrollHeight));
      var maxTop = track - h;
      var top = Math.round(maxTop * (box.scrollTop / over));
      thumb.style.height = h + 'px';
      thumb.style.transform = 'translate3d(0,' + top + 'px,0)';
    }

    // 滚动：细条跟着走（sticky 保证它钉在视口，只改 thumb 位移）
    box.addEventListener('scroll', function () {
      sync();
    }, { passive: true });

    // 内容变化（增删行）后要重新算，否则细条长度不更新
    if (typeof ResizeObserver !== 'undefined') {
      new ResizeObserver(function () { sync(); }).observe(box);
    }

    // ---- 滚轮 ----
    // 系统滚动条宽度设为 0 之后，Chromium 在某些版本下不再响应滚轮
    // （程序设 scrollTop 能滚，物理滚轮不动）。这里自己接管：
    // 只在"浏览器没滚"时补一手，绝不重复滚两次。
    box.addEventListener('wheel', function (e) {
      if (e.ctrlKey) return;              // Ctrl+滚轮 是缩放，不拦
      var dy = e.deltaY;
      if (e.deltaMode === 1) dy *= 16;    // 行模式 → 像素
      else if (e.deltaMode === 2) dy *= box.clientHeight;
      if (!dy) return;

      var before = box.scrollTop;
      var max = overflow();
      var target = Math.max(0, Math.min(max, before + dy));

      if (target !== before) {
        // 还有内容可滚：自己滚，并拦掉默认行为，
        // 否则浏览器会再滚一次（变成两倍速度）。
        box.scrollTop = target;
        e.preventDefault();
        sync();   // 与拖动一致：立即摆细条，不等下一帧的 scroll 事件
        return;
      }
      // 已经到顶/到底：**不拦**，让滚轮冒泡给外层（和系统的行为一致）
    }, { passive: false });

    // ---- 拖动细条 ----
    thumb.addEventListener('mousedown', function (e) {
      e.preventDefault();
      e.stopPropagation();
      state.dragging = true;
      state.dragY = e.clientY;
      state.dragTop = box.scrollTop;
      thumb.classList.add('dragging');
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
      sync();   // scroll 事件要下一帧才派发，这里同步补一次，拖动不跳
    }

    function onDragEnd() {
      state.dragging = false;
      thumb.classList.remove('dragging');
      document.removeEventListener('mousemove', onDrag, true);
      document.removeEventListener('mouseup', onDragEnd, true);
    }

    // 点空白轨道：翻页
    bar.addEventListener('mousedown', function (e) {
      if (e.target === thumb) return;
      var r = thumb.getBoundingClientRect();
      var dir = e.clientY < r.top ? -1 : 1;
      box.scrollTop += dir * box.clientHeight * 0.9;
      sync();
    });

    var api = { sync: sync, show: sync, refresh: function () { sync(); } };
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
