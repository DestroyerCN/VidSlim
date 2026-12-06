/**
 * 队列拖拽排序。
 *
 * 行为按「操作规范」实现，但**视觉参数按本项目的深色主题调整**
 * （参考文档的 #f2f3f5 占位块、纯白浮起态是浅色主题的取法）。
 *
 * 关键点：
 *   - 只有抓手能拖，其余区域照常点击
 *   - 按下不算拖拽，位移超 4px 才进入 Dragging
 *   - 提起后行脱离文档流跟着光标，原位置留占位块（列表高度不塌陷）
 *   - 让位只动 transform，不动 height/margin（否则会抖）
 *   - 中途按 Esc / 失焦 / 数据刷新 → 回原位，数据不变
 *   - 落点没变化 → 不提交，省一次写盘
 */
(function () {
  'use strict';

  var THRESHOLD = 4;        // 位移超过这个才算拖拽，否则视为点击
  var EDGE = 40;            // 距容器上下边缘多少开始自动滚动
  var MAX_SPEED = 600;      // 自动滚动最高速度 px/s

  var drag = null;          // 当前拖拽状态
  var rafId = 0;

  function rows() {
    var box = document.getElementById('queue-tbody');
    return box ? Array.prototype.slice.call(box.querySelectorAll('.queue-row')) : [];
  }

  /* 列表顺序：只取可排序的行（未锁定）。已跑完/跑中的不参与。 */
  function sortableRows() {
    return rows().filter(function (r) { return r.dataset.sortable === '1'; });
  }

  function clearTransitions(list) {
    list.forEach(function (r) { r.style.transition = 'none'; });
    // 强制重排后再恢复，避免下一次 transform 变化带着旧过渡
    void document.body.offsetHeight;
    list.forEach(function (r) { r.style.transition = ''; });
  }

  function start(e, row, handle) {
    if (row.dataset.sortable !== '1') return;
    // 删除模式下不拖：那个位置已经换成删除按钮了，抓不到抓手。
    // 这层判断是双保险（按钮替换后本来就点不到 grip）。
    if (document.getElementById('queue-grid') &&
        document.getElementById('queue-grid').classList.contains('del-mode')) return;
    var list = sortableRows();
    if (list.length < 2) return;

    e.preventDefault();

    var rect = row.getBoundingClientRect();
    var box = document.getElementById('queue-tbody');

    // 占位块：和行同高，插在原地，保证列表高度不塌陷
    var ph = document.createElement('div');
    ph.className = 'drag-placeholder';
    ph.style.height = rect.height + 'px';
    row.parentNode.insertBefore(ph, row);

    // 浮起态：改成 fixed 跟随光标，免得被容器裁剪
    row.classList.add('dragging');
    row.style.width = rect.width + 'px';
    row.style.left = rect.left + 'px';
    row.style.top = rect.top + 'px';

    var others = sortableRows().filter(function (r) { return r !== row; });
    // 每行的原始位置（相对容器），让位时按它算偏移量
    var baseTops = {};
    list.forEach(function (r) {
      baseTops[r.dataset.task] = r.getBoundingClientRect().top;
    });

    drag = {
      row: row,
      handle: handle,
      placeholder: ph,
      startY: e.clientY,
      offsetY: e.clientY - rect.top,
      rowH: rect.height + 8,      // 含行间距（gap）
      baseTops: baseTops,
      box: box,
      started: false,
      moved: false,
      lastClientY: e.clientY,
      scrollDir: 0,
      lastScroll: 0,
      initialIndex: list.indexOf(row)
    };

    window.addEventListener('mousemove', onMove, true);
    window.addEventListener('mouseup', onUp, true);
    window.addEventListener('keydown', onKey, true);
    window.addEventListener('blur', onCancel, true);
    document.addEventListener('visibilitychange', onVisibility, true);

    handle.style.cursor = 'grabbing';
  }

  function onMove(e) {
    if (!drag) return;
    var dy = e.clientY - drag.startY;

    if (!drag.started) {
      if (Math.abs(dy) < THRESHOLD) return;
      drag.started = true;
      drag.row.classList.add('lifted');
      document.body.classList.add('queue-dragging');
      // 让位动画要能跑起来，先把提起那一下的过渡关掉
      drag.row.style.transition = '';
    }

    drag.moved = true;
    drag.lastClientY = e.clientY;
    // 只改 transform，不改 top —— 改 top 会触发重排，拖起来一顿一顿的。
    // row 的 top 已经是提起时的 fixed 定位值，所以这里只补光标相对起点的位移。
    var delta = e.clientY - drag.startY;
    drag.row.style.transform = 'translate3d(0,' + delta + 'px,0) scale(1.02)';

    updatePlaceholder();
    updateAutoScroll(e.clientY);
  }

  /* 被拖行的**中心线**越过哪一行中线，就把占位块挪到那里。
     中心线用"光标位置 - 按下时光标在行内的偏移 + 半个行高"算，
     不去读被拖行的 rect —— 它是 fixed + transform，读出来的坐标
     在不同缩放/滚动下会漂，实测导致占位块一动不动（踩过）。 */
  function updatePlaceholder() {
    if (!drag || !drag.placeholder.parentNode) return;
    var centerY = drag.lastClientY - drag.offsetY + drag.rowH / 2;

    var host = drag.placeholder.parentNode;
    var list = Array.prototype.slice.call(
      host.querySelectorAll('.queue-row')).filter(function (r) {
        return r !== drag.row && r.dataset.sortable === '1';
      });

    var target = null;
    for (var i = 0; i < list.length; i++) {
      var rect = list[i].getBoundingClientRect();
      if (centerY < rect.top + rect.height / 2) { target = list[i]; break; }
    }

    var ref = target || null;
    if (ref) {
      if (drag.placeholder.nextElementSibling === ref) return;   // 位置没变
    } else {
      var last = list[list.length - 1];
      if (!last || drag.placeholder.previousElementSibling === last) return;
    }

    // ---- FLIP：先记下每个受影响行的旧位置，移动后反向补偿，再滑回去 ----
    // 直接 insertBefore 会让行"瞬移"，多行同时让位时看起来就是闪一下。
    // 只需要记录"会被挤动"的行：就是可排序的那几条
    var moved = list.slice();
    var before = new Map();
    moved.forEach(function (el) {
      before.set(el, el.getBoundingClientRect().top);
    });

    if (ref) host.insertBefore(drag.placeholder, ref);
    else host.insertBefore(drag.placeholder, last.nextElementSibling);

    moved.forEach(function (el) {
      var oldTop = before.get(el);
      if (oldTop === undefined) return;
      var delta = oldTop - el.getBoundingClientRect().top;
      if (!delta) return;

      // 先瞬间挪回旧位置（此时不能有过渡），下一帧再滑到 0
      el.style.transition = 'none';
      el.style.transform = 'translate3d(0,' + delta + 'px,0)';
    });

    // 强制重排，让上面的"瞬移"先落地，否则下面改回 0 会被合并、看不到动画
    void host.offsetHeight;

    moved.forEach(function (el) {
      if (!el.style.transform) return;
      el.style.transition = 'transform .16s cubic-bezier(.2,.8,.2,1)';
      el.style.transform = '';
    });
  }

  function updateAutoScroll(clientY) {
    var box = document.getElementById('wrap-queue') || document.scrollingElement;
    var rect = box.getBoundingClientRect();
    var dir = 0;
    if (clientY < rect.top + EDGE) dir = -1;
    else if (clientY > rect.bottom - EDGE) dir = 1;

    if (dir !== drag.scrollDir) {
      drag.scrollDir = dir;
      drag.lastScroll = performance.now();
      if (dir && !rafId) rafId = requestAnimationFrame(scrollStep);
    }
  }

  function scrollStep(now) {
    rafId = 0;
    if (!drag || !drag.scrollDir) return;
    var box = document.getElementById('wrap-queue') || document.scrollingElement;
    var rect = box.getBoundingClientRect();
    var dt = Math.min(now - drag.lastScroll, 50) / 1000;
    drag.lastScroll = now;

    // 速度随"离边缘多近"线性增长，最高 600px/s
    var dist = drag.scrollDir < 0
      ? (drag.startY - rect.top)
      : (rect.bottom - drag.startY);
    var ratio = Math.max(0, Math.min(1, (EDGE - dist) / EDGE));
    box.scrollTop += drag.scrollDir * MAX_SPEED * ratio * dt;

    // 滚动后位置变了，占位块要重新判定
    if (drag.started) updatePlaceholder();
    rafId = requestAnimationFrame(scrollStep);
  }

  function finish(animate) {
    if (!drag) return;
    var d = drag;
    drag = null;
    if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }

    window.removeEventListener('mousemove', onMove, true);
    window.removeEventListener('mouseup', onUp, true);
    window.removeEventListener('keydown', onKey, true);
    window.removeEventListener('blur', onCancel, true);
    document.removeEventListener('visibilitychange', onVisibility, true);

    if (d.handle) d.handle.style.cursor = '';

    // 按 DOM 里的当前顺序拼出新序列：占位块的位置就是"被拖行要落的地方"。
    // 注意被拖行自己**不在这段 DOM 里**（提起时已经脱离文档流），
    // 所以不能指望在遍历里读到它 —— 直接把占位块当成它。
    var host = d.placeholder.parentNode;
    var ids = [];
    var newIndex = -1;
    if (host) {
      Array.prototype.slice.call(host.children).forEach(function (el) {
        if (el === d.placeholder) {
          newIndex = ids.length;
          ids.push(d.row.dataset.task);
        } else if (el !== d.row && el.classList
                   && el.classList.contains('queue-row')
                   && el.dataset.sortable === '1') {
          // 被拖行仍然在 DOM 里（只是 fixed 脱离了流），必须显式排除，
          // 否则它会以原位置的身份再进一次列表 —— 出现两次同一个 id
          ids.push(el.dataset.task);
        }
      });
    }


    // 归位：占位块移除、行恢复成普通流内元素
    document.body.classList.remove('queue-dragging');
    d.row.classList.remove('dragging', 'lifted');
    d.row.style.cssText = '';
    if (d.placeholder.parentNode) d.placeholder.parentNode.removeChild(d.placeholder);

    if (!d.started || !d.moved || newIndex === d.initialIndex || newIndex < 0) {
      // 没真拖起来 / 位置没变 → 不提交数据
      if (window.renderTasksNow) window.renderTasksNow();
      return;
    }

    // 提交：把所有可排序行按新顺序一次性交给后端
    if (window.reorderTasks) window.reorderTasks(ids);
  }

  function onUp() { finish(true); }

  function onKey(e) {
    if (e.key === 'Escape' || e.key === 'Esc') {
      e.preventDefault();
      e.stopPropagation();
      finish(false);
    }
  }

  function onCancel() { if (drag && drag.started) finish(false); }

  function onVisibility() {
    if (document.hidden && drag && drag.started) finish(false);
  }

  window.QueueDrag = {
    bind: function (handle, row) {
      handle.addEventListener('mousedown', function (e) {
        if (e.button !== 0) return;
        start(e, row, handle);
      });
    },
    cancel: function () { if (drag) finish(false); }
  };
})();
