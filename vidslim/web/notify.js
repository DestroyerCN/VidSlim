/*
 * 悬浮通知层。
 *
 * 从右边缘滑入，停几秒后向上淡出；新的从下方顶上来。
 * 只报"完成时"的事件（已创建 / 已完成 / 失败 / 跳过 / 已保存）——
 * "进行时"的状态留在对应行里（正在创建…、压缩中 45%），
 * 因为行内要持续可见，而通知是瞬时的。
 *
 * 用法：
 *   notify('扫描完成', 'ok');
 *   notify('文件有变化，需要重新扫描', 'warn');
 *   notify('压缩失败：' + reason, 'err');
 *   notify('设置已保存');                    // 中性
 *
 * 每条通知独立显示，不合并计数。
 */
(function () {
  'use strict';

  // 每条停留时长（毫秒）
  var HOLD_MS = 3000;
  // 进入 / 退出动画时长，与 CSS 里保持一致
  var ANIM_MS = 220;
  // 同类合并窗口：这个时间内再来的同类消息只累加计数
  // 默认堆叠上限，设置页可覆盖（4~12）
  var DEFAULT_MAX = 6;

  var stack = null;
  var maxVisible = DEFAULT_MAX;
  // 活跃的条目：{ el, kind, text, timer }
  var entries = [];

  function ensureStack() {
    if (stack && document.body.contains(stack)) return stack;
    stack = document.createElement('div');
    stack.id = 'vs-notify-stack';
    stack.className = 'vs-notify-stack';
    document.body.appendChild(stack);
    return stack;
  }

  /** 把某条通知从队列里摘掉并播放退出动画。 */
  function drop(entry) {
    if (!entry || entry.dropped) return;
    entry.dropped = true;
    clearTimeout(entry.timer);
    var idx = entries.indexOf(entry);
    if (idx >= 0) entries.splice(idx, 1);

    entry.el.classList.add('out');
    // 高度归零，让下面的条目平滑顶上
    entry.el.style.marginBottom = '0px';
    setTimeout(function () {
      if (entry.el.parentNode) entry.el.parentNode.removeChild(entry.el);
    }, ANIM_MS + 20);
  }

  /** 超过上限时从最旧的开始丢。 */
  function trim() {
    while (entries.length > maxVisible) {
      drop(entries[0]);
    }
  }

  function renderText(entry) {
    var body = entry.el.querySelector('.vs-notify-text');
    if (!body) return;
    body.textContent = entry.text;
  }

  function arm(entry) {
    clearTimeout(entry.timer);
    entry.timer = setTimeout(function () { drop(entry); }, HOLD_MS);
  }

  /**
   * 弹一条通知。
   * @param {string} text 正文，尽量短（一行放得下）
   * @param {string} [kind] ok / warn / err / info，默认 info
   */
  function notify(text, kind) {
    if (!text) return;
    kind = kind || 'info';
    ensureStack();

    /* 不合并同类通知：每次调用都是一条独立的。
       以前 2 秒内同类会累加成"xxx（3）"，用户明确要求不要折叠 —— 每条
       都单独显示，数字收敛靠"同时显示条数"上限自然淘汰最早的。 */
    var now = Date.now();

    var el = document.createElement('div');
    el.className = 'vs-notify ' + kind;
    el.innerHTML =
      '<span class="vs-notify-dot"></span>' +
      '<span class="vs-notify-text"></span>';
    el.querySelector('.vs-notify-text').textContent = text;

    var entry = {
      el: el, kind: kind, text: text,
      timer: null, dropped: false
    };
    entries.push(entry);
    stack.appendChild(el);

    // 下一帧再加 in 类，否则 transition 不会触发
    requestAnimationFrame(function () {
      requestAnimationFrame(function () { el.classList.add('in'); });
    });

    arm(entry);
    trim();
    return entry;
  }

  /** 设置堆叠上限（4~12）。 */
  function setMaxVisible(n) {
    var v = parseInt(n, 10);
    if (isNaN(v)) return;
    maxVisible = Math.min(12, Math.max(4, v));
    trim();
  }

  /** 全部清掉（切语言、退出时用）。 */
  function clearAll() {
    entries.slice().forEach(drop);
  }

  window.notify = notify;
  window.notifySetMax = setMaxVisible;
  window.notifyClear = clearAll;

  // 兼容老的 toast(text) 调用点：先统一到新系统，
  // 之后逐个换成带 kind 的 notify()
  window.toast = function (text) { return notify(text, 'info'); };
})();
