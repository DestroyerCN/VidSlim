/**
 * 悬浮滚动条（overlay scrollbar）。
 *
 * 要解决的问题：系统滚动条一旦出现就会占掉 10px 宽度，表格跟着缩 ——
 * 行数变化时界面跳一下，而且右侧永远缺一块。
 *
 * 做法：把系统滚动条宽度设成 0（不占布局、但仍可滚动），
 * 然后在容器**外面**盖一层绝对定位的浮条，位置只跟滚动位置有关。
 * 表格宽度怎么算和它完全无关 —— 这正是腾讯文档、飞书表格的做法。
 *
 * 结构（关键）：
 *   .ovl-host   ← 只负责定位，透明层、不参与任何布局
 *     .ovl-scrollbar        ← 视觉轨道
 *       .ovl-scrollbar-thumb ← 滑块
 *
 * 挂到 body 上而不是容器内部，是因为：
 *   - 容器内部任何子元素都会参与布局。float / sticky 会占掉行内空间，
 *     表现为"某一行右侧缺一块"（2026-12-07 踩过）；
 *   - absolute 挂在容器里又会被内容一起卷走，方向就反了（2026-12-06 踩过）。
 * 挂 body + 每次滚动按容器的 getBoundingClientRect 重算，两个问题一起解决。
 *
 * 显示规则（用户 2026-12-07 定）：**不做淡出**。
 * 内容溢出（条目多到显示不过来）时细条出现，出现后一直亮着，不消失。
 * 没得滚（内容装得下）时整根藏起来。
 */
(function () {
  'use strict';

  var THUMB_MIN = 28;      // 滑块最短长度（太短就没法抓了）
  var INSET = 4;           // 轨道上下各内缩多少

  function makeOverlay(box) {
    if (!box || box.__ovl) return box && box.__ovl;

    var host = document.createElement('div');
    host.className = 'ovl-host';
    var bar = document.createElement('div');
    bar.className = 'ovl-scrollbar';
    var thumb = document.createElement('div');
    thumb.className = 'ovl-scrollbar-thumb';
    bar.appendChild(thumb);
    host.appendChild(bar);
    document.body.appendChild(host);

    var state = { dragging: false, dragY: 0, dragTop: 0, trackH: 0 };

    function overflow() {
      return Math.max(0, box.scrollHeight - box.clientHeight);
    }

    /** 按容器的视口位置摆轨道、按滚动位置摆滑块。没得滚就整根藏起来。 */
    function sync() {
      var over = overflow();
      // 容器不可见时（未激活的页面、display:none）不摆，避免算出 0 高度。
      // 溢出容差取 1px 不够：行高是小数累加，两行也能凑出 2~3px 的假溢出，
      // 于是一条内容明显装得下的列表仍顶着根几乎撑满的条（2026-12-07 踩过）。
      if (over <= 4 || box.clientHeight <= 0 || !box.offsetParent) {
        host.style.display = 'none';
        return;
      }
      host.style.display = '';

      // 轨道贴着容器内沿，上下各内缩 INSET
      var r = box.getBoundingClientRect();
      host.style.left = (r.left + window.scrollX) + 'px';
      host.style.top = (r.top + window.scrollY + INSET) + 'px';
      host.style.width = r.width + 'px';
      host.style.height = (r.height - INSET * 2) + 'px';

      var trackH = r.height - INSET * 2;
      state.trackH = trackH;
      if (trackH <= 0) return;
      var h = Math.max(THUMB_MIN, Math.round(trackH * (box.clientHeight / box.scrollHeight)));
      var maxTop = trackH - h;
      var top = Math.round(maxTop * (box.scrollTop / over));
      thumb.style.height = h + 'px';
      thumb.style.transform = 'translate3d(0,' + top + 'px,0)';
    }

    // 滚动：滑块跟着走
    box.addEventListener('scroll', sync, { passive: true });

    // 内容变化（增删行）后要重新算，否则滑块长度不更新（踩过：
    // 删到只剩两条，滑块还是长条，滚动一下才刷新）
    if (typeof ResizeObserver !== 'undefined') {
      new ResizeObserver(sync).observe(box);
    }
    // 窗口尺寸变化、页面切换后容器位置也会变
    window.addEventListener('resize', sync, { passive: true });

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
        box.scrollTop = target;
        e.preventDefault();
        sync();   // 不等下一帧的 scroll 事件
        return;
      }
      // 已经到顶/到底：**不拦**，让滚轮冒泡给外层（和系统的行为一致）
    }, { passive: false });

    // ---- 拖动滑块 ----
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
      var trackH = state.trackH;
      if (trackH <= 0) return;
      var h = Math.max(THUMB_MIN, Math.round(trackH * (box.clientHeight / box.scrollHeight)));
      var maxTop = trackH - h;
      if (maxTop <= 0) return;
      var delta = e.clientY - state.dragY;
      // 滑块位移 → 内容位移，按比例换算
      box.scrollTop = state.dragTop + delta * (over / maxTop);
      sync();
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

    var api = { sync: sync, show: sync, refresh: sync };
    box.__ovl = api;
    box.__ovlHost = host;   // 反查用（调试/测试），也便于容器移除时清理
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
