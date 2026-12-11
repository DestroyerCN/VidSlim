/* ============================================================
   调试通道（前端侧）

   两件事，都受设置页「调试工具」里的开关控制：

     1. 采集操作事件 → 攒成一批推给后端 → 后端写 logs\debug\events.jsonl
     2. 轮询后端下发的指令 → 在页面里执行 JS → 回写结果

   **默认全关**。总开关不打开时，这个文件的所有函数第一句就 return，
   连事件监听都不挂 —— 不打开就没有任何运行时开销。

   为什么不用 socket：见 vidslim/debugtap.py 开头的说明。简单说，
   本机端口会让同一台电脑上的任意程序拿到"以 VidSlim 身份操作文件"
   的能力，而文件目录的权限跟着文件系统走，不额外给任何人东西。

   延迟：轮询 220ms。改 bug 够用，不值得为毫秒级引入端口。
   ============================================================ */

(function () {
  'use strict';

  var POLL_MS = 220;
  var FLUSH_MS = 200;      // 攒一小段时间再推，避免每个事件一次 IPC
  var MAX_QUEUE = 200;     // 攒太多说明后端堵了，丢掉最旧的，别把内存吃穿
  var MAX_DEPTH = 6;       // 调用栈截断深度，再深也看不出什么

  var CFG = null;          // 后端给的通道配置
  var QUEUE = [];          // 待推送的事件
  var LAST_DONE = '';      // 已执行完的指令 id，防止同一条被反复执行
  var LAST_SNAP_KEY = '';  // 上一份快照的内容指纹，用来去重
  var LAST_SNAP_AT = 0;    // 上一份快照的时间，用来兜底"心跳式"记录
  var pollTimer = null;
  var flushTimer = null;
  var installed = false;

  function on() {
    return !!(CFG && CFG.channel);
  }

  function kindOn(k) {
    return !!(on() && CFG.kinds && CFG.kinds[k]);
  }

  /* ---------- 采集 ---------- */

  function now() {
    var d = new Date();
    function p(n) { return (n < 10 ? '0' : '') + n; }
    return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate())
      + ' ' + p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds())
      + '.' + ('00' + d.getMilliseconds()).slice(-3);
  }

  function push(kind, data) {
    if (!kindOn(kind)) return;
    QUEUE.push({ t: now(), kind: kind, data: data });
    // 队列积压说明后端没跟上，丢最旧的保住内存
    if (QUEUE.length > MAX_QUEUE) QUEUE.splice(0, QUEUE.length - MAX_QUEUE);
    scheduleFlush();
  }

  function scheduleFlush() {
    if (flushTimer) return;
    flushTimer = setTimeout(function () {
      flushTimer = null;
      flush();
    }, FLUSH_MS);
  }

  function flush() {
    if (!on() || !QUEUE.length) return;
    if (typeof VSACT === 'undefined' || !VSACT.debugTapPush) {
      QUEUE.length = 0;
      return;
    }
    var batch = QUEUE.splice(0, QUEUE.length);
    VSACT.debugTapPush(batch).catch(function () { /* 通道断了就丢，不重试 */ });
  }

  /* ---------- 事件监听 ---------- */

  /* 元素的简短描述。用 tag + id/class + 文本片段，
     一看就知道点的是哪儿，比整条 outerHTML 有用 */
  function describe(el) {
    if (!el || el === document) return '(document)';
    if (el === window) return '(window)';
    var parts = [el.tagName ? el.tagName.toLowerCase() : '?'];
    if (el.id) parts.push('#' + el.id);
    var cls = (el.className || '').toString().trim().split(/\s+/).filter(Boolean);
    if (cls.length) parts.push('.' + cls.slice(0, 2).join('.'));
    var txt = (el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 40);
    if (txt) parts.push('"' + txt + '"');
    return parts.join('');
  }

  function installListeners() {
    if (installed) return;
    installed = true;

    /* 点击：捕获阶段记，这样即使 handler 里 stopPropagation 也拦不住 */
    document.addEventListener('click', function (e) {
      if (!kindOn('click')) return;
      var path = [];
      var n = e.target;
      for (var i = 0; i < 4 && n && n !== document; i++) {
        path.push(describe(n));
        n = n.parentElement;
      }
      push('click', {
        target: path[0] || '',
        up: path.slice(1).join(' < '),
        x: e.clientX, y: e.clientY
      });
    }, true);

    window.addEventListener('error', function (e) {
      if (!kindOn('error')) return;
      push('error', {
        scope: 'error',
        message: e.message || '',
        source: (e.filename || '') + ':' + (e.lineno || 0) + ':' + (e.colno || 0),
        stack: (e.error && e.error.stack ? String(e.error.stack) : '').slice(0, 1200)
      });
    });

    window.addEventListener('unhandledrejection', function (e) {
      if (!kindOn('error')) return;
      var r = e.reason;
      push('error', {
        scope: 'promise',
        message: (r && r.message) ? r.message : String(r),
        stack: (r && r.stack ? String(r.stack) : '').slice(0, 1200)
      });
    });
  }

  /* ---------- 轮询指令 ---------- */

  function runCommand(cmd) {
    if (!cmd || !cmd.js) return;
    var res;
    try {
      /* 用 Function 而不是 eval：不污染当前作用域，出错也好抓。
         `return` 可以在指令里用，方便直接取值。 */
      var fn = new Function(cmd.js);
      res = fn();
      // 结果必须能 JSON 序列化，否则后端写文件会炸
      try {
        res = JSON.parse(JSON.stringify(res === undefined ? null : res));
      } catch (e2) {
        res = '(无法序列化: ' + (e2 && e2.message) + ')';
      }
      sendResult(cmd.id, true, res, '');
    } catch (e) {
      sendResult(cmd.id, false, null, (e && (e.message + '\n' + e.stack)) || String(e));
    }
  }

  function sendResult(id, ok, value, err) {
    LAST_DONE = id;
    if (typeof VSACT === 'undefined' || !VSACT.debugTapResult) return;
    VSACT.debugTapResult(id, ok, value, err).catch(function () {});
  }

  function poll() {
    if (!on()) return;
    if (typeof VSACT === 'undefined' || !VSACT.debugTapPoll) return;
    VSACT.debugTapPoll().then(function (r) {
      if (!r || !r.cmd) return;
      /* 后端已经判断过 allow_eval 了，这里再判一次 ——
         万一后端那条判断被改坏，前端也不会执行。 */
      if (!CFG.allow_eval) return;
      if (r.cmd.id === LAST_DONE) return;
      runCommand(r.cmd);
    }).catch(function () {});
  }

  /* ---------- 对外 ---------- */

  window.VSDebugTap = {
    /* 后端把通道配置推过来（settings 或 tap_state） */
    apply: function (cfg) {
      var wasOn = on();
      CFG = cfg || null;

      if (on()) {
        installListeners();
        if (!pollTimer) {
          pollTimer = setInterval(poll, POLL_MS);
        }
      } else if (wasOn) {
        /* 关掉：停轮询、清队列。监听器留着不摘 —— 它们第一句就查 kindOn，
           关着时等于空跑，摘了再挂容易漏。 */
        if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
        QUEUE.length = 0;
        if (flushTimer) { clearTimeout(flushTimer); flushTimer = null; }
      }
    },

    /* 后端调用打点。由 bridge.js 的 call() 调用 —— 那里是所有
       api 方法的唯一入口，包一层就能覆盖全部，不用逐个方法埋。

       参数只在开启 api 采集时才序列化：默认关着时这一步几乎是空函数，
       不会给每次调用增加开销。 */
    apiCall: function (method, args, ms, ok, result) {
      if (!kindOn('api')) return;
      var a = '';
      try {
        a = JSON.stringify(args);
        if (a && a.length > 400) a = a.slice(0, 400) + '…';
      } catch (e) { a = '(无法序列化)'; }
      var r = '';
      try {
        r = JSON.stringify(result);
        if (r && r.length > 600) r = r.slice(0, 600) + '…';
      } catch (e) { r = '(无法序列化)'; }
      push('api', { method: method, args: a, ms: ms,
                    ok: ok, result: r });
    },

    /* 状态快照打点。由 applySnapshot 在末尾调用，
       只记关键变量，不记整个 snap（那个几十 KB，写进日志没法看）。
       **自己做节流**：applySnapshot 每 500ms 一次，不节流的话一小时
       七千多条，真问题会被冲掉。只在内容变化或距上次超过 5 秒时记一条。 */
    snap: function (info) {
      if (!kindOn('snapshot')) return;
      var key = '';
      try { key = JSON.stringify(info); } catch (e) { key = String(Date.now()); }
      var nowMs = Date.now();
      if (key === LAST_SNAP_KEY && (nowMs - LAST_SNAP_AT) < 5000) return;
      LAST_SNAP_KEY = key;
      LAST_SNAP_AT = nowMs;
      push('snapshot', info || {});
    },

    /* 页面切换打点。由 activateView 调用 */
    view: function (id) {
      if (!kindOn('view')) return;
      push('view', { view: id });
    },

    current: function () { return CFG; },
    queueLen: function () { return QUEUE.length; },

    /* 报告页/表格重绘这类"状态变了"的时机，由调用方显式打点 */
    note: function (kind, data) { push(kind, data || {}); }
  };
})();
