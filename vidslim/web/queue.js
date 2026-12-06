/*
 * 两个页面的渲染：添加路径（草稿区）与任务队列。
 *
 * 分工：
 *   草稿区  —— 可改规则、可移除、可「加入压缩任务」（触发扫描）
 *   任务队列 —— 已扫完，可调顺序、可移除；锁定的那条不能动
 *
 * 数据都来自 bridge 的 queue()，这里是纯渲染，不自己算数字。
 */
(function () {
  'use strict';

  var state = {
    drafts: [],
    tasks: [],
    stats: { pending: 0, running: 0, done: 0, stale: 0 },
    tab: 'pending',
    // 正在扫描的路径：行内显示"正在创建…"，和 queue() 的 state 合并使用
    scanning: {}
  };

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  /** 规则下拉：草稿区用，选完立即记到草稿（不扫描）。 */
  function ruleSelectHtml(path, ruleId) {
    var opts = (window.RULES || []).map(function (r) {
      return '<div class="opt' + (r.id === ruleId ? ' active' : '') +
        '" data-value="' + esc(r.id) + '">' + esc(r.name) + '</div>';
    }).join('');
    var cur = (window.RULES || []).find(function (r) { return r.id === ruleId; });
    var label = cur ? cur.name : ((window.RULES || [])[0] || {}).name || '';
    return '<div class="select rule-select" data-draft-rule="' + esc(path) + '">' +
      '<div class="select-box sm"><span>' + esc(label) + '</span>' +
      '<span class="chev">\u25BC</span></div>' +
      '<div class="select-menu">' + opts + '</div></div>';
  }

  /** 文件大小：与界面其他处一致，用 MB / GB。 */
  function fmtBytes(n) {
    n = Number(n) || 0;
    if (n >= 1024 * 1024 * 1024) return (n / 1073741824).toFixed(1) + ' GB';
    if (n >= 1024 * 1024) return (n / 1048576).toFixed(1) + ' MB';
    if (n >= 1024) return Math.round(n / 1024) + ' KB';
    return n + ' B';
  }

  // ---------------------------------------------------------------- 草稿区

  var DRAFT_STATE_KEY = {
    idle: 'web.drafts.state_idle',
    scanning: 'web.drafts.state_scanning',
    queued: 'web.drafts.state_queued'
  };

  /* 展开状态：路径 → {open: bool, files: [...]}。
     草稿区可以展开（用户要确认里面到底有什么），任务队列不展开。 */
  var expanded = {};

  /* 队列的"删除模式"开关。
     false（默认）：每行右侧是拖拽抓手，可以调顺序。
     true        ：同一位置换成删除按钮，**此时不能拖**。
     两者互斥 —— 一只手不该同时做两件事，而且隔着同一块区域点删除
     和抓起来太容易误操作。 */
  var deleteMode = false;

  function renderDrafts() {
    var tbody = document.getElementById('draft-tbody');
    var empty = document.getElementById('draft-empty');
    var wrap = document.getElementById('draft-wrap');
    if (!tbody) return;

    if (!state.drafts.length) {
      tbody.innerHTML = '';
      if (empty) empty.style.display = '';
      if (wrap) wrap.style.display = 'none';
      return;
    }
    if (empty) empty.style.display = 'none';
    if (wrap) wrap.style.display = '';

    tbody.innerHTML = state.drafts.map(function (d) {
      var busy = d.state === 'scanning';
      var stKey = DRAFT_STATE_KEY[d.state] || DRAFT_STATE_KEY.idle;
      var stText = busy ? t('web.drafts.state_scanning') : t(stKey);
      var stCls = busy ? 'draft-state scanning' : 'draft-state';
      var p = esc(d.path).replace(/'/g, "\\'");
      var isOpen = !!(expanded[d.path] && expanded[d.path].open);

      // 扫描中不许再改规则、不许重复加入；但「取消」要能点
      var action = busy
        ? '<button class="btn sm danger-soft" data-act="cancel">' +
          esc(t('web.drafts.cancel')) + '</button>'
        : '<button class="btn sm primary" data-act="enqueue">' +
          esc(t('web.drafts.enqueue')) + '</button>' +
          (armedPaths[d.path]
            ? '<button class="btn sm danger" data-armed="1" data-act="remove">' +
              esc(t('web.drafts.confirm_remove_btn')) + '</button>'
            : '<button class="btn sm danger-soft" data-armed="0" data-act="remove">' +
              esc(t('web.drafts.remove')) + '</button>');

      // 文件数 / 总体积：来自后端只看属性的快速统计。
      // 两列分开、各自居中 —— 合在一格里时数字右对齐、体积紧跟，
      // 两个值宽度不同就永远对不齐（踩过）
      var cnt = d.file_count || 0;
      var cntHtml = cnt
        ? '<span class="draft-count">' + cnt + '</span>'
        : '<span class="draft-count dim">0</span>';
      var sizeHtml = cnt
        ? '<span class="draft-size">' + esc(d.size_text || '') + '</span>'
        : '<span class="draft-size">—</span>';

      var main = '<div class="draft-row' + (isOpen ? ' open' : '') +
        '" data-path="' + esc(d.path) + '">' +
        '<div class="path-cell">' +
        '<span class="expander' + (cnt ? '' : ' disabled') + '" data-expand="' +
        esc(d.path) + '">' +
        '<svg class="i i-xs"><use href="#i-chevron-right"/></svg></span>' +
        '<span class="path-text" title="' + esc(d.path) + '">' +
        esc(d.path) + '</span></div>' +
        '<div class="c c-count">' + cntHtml + '</div>' +
        '<div class="c c-size">' + sizeHtml + '</div>' +
        '<div class="c-rule">' +
        (busy ? esc(d.rule_name) : ruleSelectHtml(d.path, d.rule_id)) + '</div>' +
        '<div class="c ' + stCls + '">' + esc(stText) + '</div>' +
        '<div class="c c-act">' + action + '</div>' +
        '</div>';

      if (!isOpen) return main;

      // ---- 展开的文件列表：**独立子容器，自己的列宽** ----
      // 不跟路径行共用列宽 —— 路径行是"路径/文件数/体积/规则/状态/操作"，
      // 文件行是"文件名/类型/大小/分辨率/时长"，关心的东西完全不同。
      var sortKey = fileSort.key;
      var sortDir = fileSort.dir;
      var files = (expanded[d.path].files || []).slice();
      files.sort(function (a, b) {
        var va, vb;
        if (sortKey === 'name') { va = a.name.toLowerCase(); vb = b.name.toLowerCase(); }
        else if (sortKey === 'ext') { va = a.ext || ''; vb = b.ext || ''; }
        else if (sortKey === 'size') { va = a.size || 0; vb = b.size || 0; }
        else if (sortKey === 'res') { va = (a.width * a.height) || 0; vb = (b.width * b.height) || 0; }
        else if (sortKey === 'dur') { va = a.dur_sec || 0; vb = b.dur_sec || 0; }
        else { va = 0; vb = 0; }
        if (va < vb) return sortDir === 'asc' ? -1 : 1;
        if (va > vb) return sortDir === 'asc' ? 1 : -1;
        return 0;
      });

      // 文件名列左对齐（长文件名居中反而难扫读），其余列居中
      function fth(key, label) {
        var active = (sortKey === key);
        var arrow = active ? (sortDir === 'asc' ? ' ▲' : ' ▼') : '';
        var cls = (key === 'name') ? 'fth' : 'fth c';
        return '<div class="' + cls + (active ? ' active' : '') +
          '" data-sort="' + key + '">' + esc(label) + arrow + '</div>';
      }

      var head = '<div class="file-head">' +
        fth('name', t('web.drafts.file_name')) +
        fth('ext', t('web.drafts.file_type')) +
        fth('size', t('web.drafts.file_size')) +
        fth('res', t('web.drafts.file_res')) +
        fth('dur', t('web.drafts.file_dur')) +
        '</div>';

      var body;
      if (expanded[d.path].loading) {
        // 还没拿到数据：先占位，不挡着用户看别的
        body = '<div class="file-row dim"><div class="f-name">' +
          esc(t('web.drafts.loading')) + '</div>' +
          '<div>-</div><div>-</div><div>-</div><div>-</div></div>';
      } else if (!files.length) {
        body = '<div class="file-row dim"><div class="f-name">' +
          esc(t('web.drafts.no_files')) + '</div>' +
          '<div></div><div></div><div></div><div></div></div>';
      } else {
        // 空串 = 还在探测，显示"获取中"而不是横杠 ——
        // 一打开全是一排 "-"，用户会以为这些文件都读不出来。
        var pending = esc(t('web.drafts.fetching'));
        function cell(v) {
          return v ? esc(v) : '<span class="f-pending">' + pending + '</span>';
        }
        body = files.map(function (f) {
          return '<div class="file-row">' +
            '<div class="f-name" title="' + esc(f.name) + '">' +
            esc(f.name) + '</div>' +
            '<div class="c">' + esc(f.ext || '-') + '</div>' +
            '<div class="c num">' + esc(f.size_text || '-') + '</div>' +
            '<div class="c num">' + cell(f.res_text) + '</div>' +
            '<div class="c num">' + cell(f.dur_text) + '</div>' +
            '</div>';
        }).join('');
      }

      return main + '<div class="file-list">' + head + body + '</div>';
    }).join('');

    /* 行内按钮统一在这里绑。**不能往 onclick 里拼路径** ——
       Windows 路径带反斜杠，写进 HTML 属性会被转义吃掉，
       点了就是没反应（这就是"移除无效"的真因）。 */
    tbody.querySelectorAll('.draft-row').forEach(function (tr) {
      var dpath = tr.dataset.path;
      tr.querySelectorAll('button[data-act]').forEach(function (btn) {
        btn.addEventListener('click', function (e) {
          e.stopPropagation();
          var act = btn.dataset.act;
          if (act === 'enqueue') window.enqueueDraft(dpath);
          else if (act === 'remove') window.armRemove(btn, dpath);
          else if (act === 'cancel') window.cancelDraft(dpath);
        });
      });
    });

    // 文件表头：点一下切换排序。同列再点反转方向
    tbody.querySelectorAll('.fth[data-sort]').forEach(function (th) {
      th.addEventListener('click', function (e) {
        e.stopPropagation();
        var k = th.dataset.sort;
        if (fileSort.key === k) {
          fileSort.dir = (fileSort.dir === 'asc') ? 'desc' : 'asc';
        } else {
          fileSort.key = k;
          // 数值列默认降序（最占地方的在前），文本列默认升序
          fileSort.dir = (k === 'size' || k === 'res' || k === 'dur') ? 'desc' : 'asc';
        }
        renderDrafts();
      });
    });

    // 展开箭头：渲染后绑，和右键一样不拼字符串
    tbody.querySelectorAll('[data-expand]').forEach(function (el) {
      el.addEventListener('click', function (e) {
        e.stopPropagation();
        window.toggleDraftExpand(el.dataset.expand);
      });
    });

    // 右键菜单：渲染后统一绑，不往 HTML 里拼事件（拼接引号太容易出错）
    tbody.querySelectorAll('.draft-row').forEach(function (tr) {
      var d = state.drafts.find(function (x) { return x.path === tr.dataset.path; });
      if (!d) return;
      tr.addEventListener('contextmenu', function (e) {
        window.showQueueCtx(e, {
          kind: 'draft', path: d.path, subdirs: d.subdirs || []
        });
      });
    });

    // 绑定规则下拉
    tbody.querySelectorAll('[data-draft-rule]').forEach(function (sel) {
      // 展开/收起。这部分不能靠 app.js 的 bindStaticSelects —— 那个只在
      // 页面加载时跑一次，而草稿行是每次渲染重建的（踩过：点不开）
      var box = sel.querySelector('.select-box');
      if (box) {
        box.addEventListener('click', function (e) {
          e.stopPropagation();
          var wasOpen = sel.classList.contains('open');
          if (typeof closeAllSelect === 'function') closeAllSelect();
          if (!wasOpen && typeof openSelect === 'function') openSelect(sel);
        });
      }
    });
  }

  /* 规则下拉的选项：事件委托到 document。
     不能逐个绑 —— 菜单打开时会被移到 body 下（见 app.js 的 adoptMenu），
     那时 opt 已经不在草稿行了，直接绑的监听器对不上（踩过：选规则没反应）。
     用菜单的 _owner 反查是不是规则下拉。 */
  if (!document.body.dataset.draftRuleDelegated) {
    document.body.dataset.draftRuleDelegated = '1';
    document.addEventListener('click', function (e) {
      var opt = e.target.closest('.opt');
      if (!opt) return;
      var menu = opt.closest('.select-menu');
      if (!menu) return;
      var owner = menu._owner;
      if (!owner || !owner.dataset || !owner.dataset.draftRule) return;

      e.stopPropagation();
      var path = owner.dataset.draftRule;
      var rid = opt.dataset.value;
      var label = opt.textContent;
      if (typeof closeAllSelect === 'function') closeAllSelect();
      VSACT.setDraftRule(path, rid).then(function (r) {
        if (r && r.ok) {
          var span = owner.querySelector('.select-box span');
          if (span) span.textContent = label;
        }
      });
    });
  }

  // ---------------------------------------------------------------- 任务队列

  var TASK_STATE = {
    pending: { key: 'web.queue.state_pending', cls: 'task-state' },
    running: { key: 'web.queue.state_running', cls: 'task-state running' },
    done: { key: 'web.queue.state_done', cls: 'task-state done' },
    // 复核发现文件变了：标黄，提示重新扫描
    stale: { key: 'web.queue.state_stale', cls: 'task-state stale' }
  };

  function currentList() {
    if (state.tab === 'done') {
      return state.tasks.filter(function (x) { return x.state === 'done'; });
    }
    // 待执行页：排队中 + 跑着 + 需重新扫描（都是"还没处理完"）
    return state.tasks.filter(function (x) {
      return x.state === 'pending' || x.state === 'running' || x.state === 'stale';
    });
  }

  function renderTasks() {
    var tbody = document.getElementById('queue-tbody');
    var empty = document.getElementById('empty-state');
    var wrap = document.getElementById('table-wrap');
    if (!tbody) return;

    var list = currentList();
    if (!list.length) {
      tbody.innerHTML = '';
      if (empty) {
        empty.style.display = '';
        var big = empty.querySelector('.big');
        if (big) {
          big.textContent = state.tab === 'done'
            ? t('web.queue.empty_done')
            : t('web.queue.empty_pending');
        }
      }
      if (wrap) wrap.style.display = 'none';
    } else {
      if (empty) empty.style.display = 'none';
      if (wrap) wrap.style.display = '';
      tbody.innerHTML = list.map(function (v, i) {
        return renderTaskRow(v, i, list.length);
      }).join('');
    }

    // 行内按钮：和草稿区一样统一绑事件
    if (tbody) {
      tbody.querySelectorAll('.queue-row').forEach(function (tr) {
        var tid = tr.dataset.task;
        tr.querySelectorAll('button[data-tact]').forEach(function (btn) {
          btn.addEventListener('click', function (e) {
            e.stopPropagation();
            var act = btn.dataset.tact;
            if (act === 'remove') window.armRemoveTask(btn, tid);
            else if (act === 'rescan') window.rescanTask(tid);
            else if (act === 'report') window.openTaskReport(tid);
          });
        });

        // 勾选：只切换"参与排队"，不改变顺序
        var cb = tr.querySelector('[data-tcheck]');
        if (cb) {
          cb.addEventListener('click', function (e) {
            e.stopPropagation();
            VSACT.setTaskChecked(tid, cb.checked);
          });
        }

        // 拖拽抓手
        var grip = tr.querySelector('[data-grip]');
        if (grip && window.QueueDrag) window.QueueDrag.bind(grip, tr);
      });
    }

    // 表头全选
    var allBox = document.getElementById('q-all');
    if (allBox) {
      var pending = list.filter(function (v) {
        return v.state !== 'done' && v.state !== 'running';
      });
      var on = pending.filter(function (v) { return v.checked !== false; }).length;
      allBox.checked = pending.length > 0 && on === pending.length;
      allBox.indeterminate = on > 0 && on < pending.length;
      if (!allBox.dataset.bound) {
        allBox.dataset.bound = '1';
        allBox.addEventListener('change', function () {
          var want = allBox.checked;
          (state.tasks || []).forEach(function (v) {
            if (v.state === 'done' || v.state === 'running') return;
            if ((v.checked !== false) === want) return;
            VSACT.setTaskChecked(v.id, want);
          });
        });
      }
    }

    // 删除模式开关：开了右侧变删除按钮，关着是拖拽抓手。
    // 状态放在闭包里，不进后端 —— 纯视觉开关，刷新页面回到拖拽态。
    var delBtn = document.getElementById('btn-del-mode');
    if (delBtn) {
      delBtn.classList.toggle('on', deleteMode);
      delBtn.title = deleteMode
        ? t('web.queue.del_mode_off') : t('web.queue.del_mode_on');
      if (!delBtn.dataset.bound) {
        delBtn.dataset.bound = '1';
        delBtn.addEventListener('click', function () {
          deleteMode = !deleteMode;
          renderTasks();
        });
      }
    }
    // 删除模式下整块加类：抓手不响应、光标改正常
    var grid = document.getElementById('queue-grid');
    if (grid) grid.classList.toggle('del-mode', deleteMode);

    // 右键菜单
    if (tbody) {
      tbody.querySelectorAll('.queue-row').forEach(function (tr) {
        var v = state.tasks.find(function (x) { return x.id === tr.dataset.task; });
        if (!v) return;
        tr.addEventListener('contextmenu', function (e) {
          window.showQueueCtx(e, {
            kind: 'task', taskId: v.id, path: v.path,
            subdirs: v.subdirs || [], locked: v.state === 'running'
          });
        });
      });
    }

    // 页签数字
    var pEl = document.getElementById('qtab-pending');
    var dEl = document.getElementById('qtab-done');
    if (pEl) pEl.textContent = state.stats.pending + state.stats.running +
      state.stats.stale;
    if (dEl) dEl.textContent = state.stats.done;

    // 待执行页才有顺序调整；已完成的只读
    var operatable = state.tab !== 'done';
    if (wrap) wrap.classList.toggle('queue-readonly', !operatable);
  }

  function renderTaskRow(v, idx, total) {
    var st = TASK_STATE[v.state] || TASK_STATE.pending;
    var isRunning = v.state === 'running';
    var isDone = v.state === 'done';
    var isStale = v.state === 'stale';
    // 可排序 = 待执行且没在跑。已完成、要重扫、跑中的都不参与拖拽
    var sortable = !isDone && !isRunning && !isStale;

    var summary;
    if (isDone) {
      summary = t('web.queue.summary_done', {
        files: v.done_count || 0,
        saved: fmtBytes(v.saved_bytes)
      });
      if (v.failed_count) {
        summary += ' · ' + t('web.queue.summary_failed', { n: v.failed_count });
      }
    } else {
      summary = t('web.queue.summary', {
        files: v.file_count || 0,
        skip: v.skip_count || 0,
        saved: fmtBytes(v.est_saved_bytes)
      });
    }

    // ---- 勾选 ----
    // 只有待执行/重扫的能勾；跑中的锁住（取消勾选会让人以为它停了）
    var checked = v.checked !== false;
    var cb;
    if (isDone) {
      cb = '<span class="dim">\u2014</span>';
    } else {
      cb = '<input type="checkbox" data-tcheck="' + esc(v.id) + '"' +
        (checked ? ' checked' : '') +
        (isRunning ? ' disabled' : '') + '>';
    }

    // ---- 抓手 / 删除 ----
    // 同一块位置：删除模式下是删除按钮，否则是拖拽抓手。
    // 不可排序的行（跑中/已完成/需重扫）不给手指，避免"抓了没反应"。
    var grip;
    if (sortable) {
      grip = '<span class="grip" data-grip title="' + esc(t('web.queue.drag_hint')) +
        '"><svg viewBox="0 0 8 14" aria-hidden="true">' +
        '<circle cx="2" cy="2.5" r="1.1"/><circle cx="6" cy="2.5" r="1.1"/>' +
        '<circle cx="2" cy="7" r="1.1"/><circle cx="6" cy="7" r="1.1"/>' +
        '<circle cx="2" cy="11.5" r="1.1"/><circle cx="6" cy="11.5" r="1.1"/>' +
        '</svg></span>';
    } else {
      grip = '<span class="grip disabled"></span>';
    }
    // 删除模式下不能拖：抓手列整个空掉，避免"看起来能抓"
    if (deleteMode) grip = '<span></span>';

    // ---- 操作列 ----
    // 删除模式开着时这里是删除按钮（抓手列此时空着，不能拖）；
    // 关着时这里放"看报告 / 重新扫描"这类只读操作。
    var ops = '';
    if (deleteMode && !isDone && !isRunning) {
      ops = '<button class="btn sm danger-soft q-del" data-armed="0" ' +
        'data-tact="remove">' + esc(t('web.queue.delete_task')) + '</button>';
    } else if (isStale) {
      ops = '<button class="btn sm" data-tact="rescan">' +
        esc(t('web.queue.rescan')) + '</button>';
    } else if (isDone) {
      ops = '<button class="btn sm" data-tact="report">' +
        esc(t('web.queue.view_report')) + '</button>';
    } else if (isRunning) {
      ops = '<span class="q-ops-lock">' + esc(t('web.queue.running_lock')) + '</span>';
    }

    var stText = t(st.key);
    if (isStale) stText = t('web.queue.state_stale');

    return '<div class="queue-row' + (isStale ? ' stale' : '') +
      (isRunning ? ' running' : '') + (checked ? '' : ' unchecked') +
      (sortable ? ' sortable' : '') +
      '" data-task="' + esc(v.id) + '" data-sortable="' + (sortable ? 1 : 0) + '">' +
      '<div class="c">' + cb + '</div>' +
      '<div class="c">' + grip + '</div>' +
      '<div class="c q-idx">' + (isDone ? '\u2014' : (idx + 1)) + '</div>' +
      '<div class="q-path"><span class="path-cell">' + esc(v.path) + '</span></div>' +
      '<div class="c"><span class="rule-name-cell">' +
      esc(v.rule_name || '') + '</span></div>' +
      '<div class="c summary-cell">' + esc(summary) + '</div>' +
      '<div class="c"><span class="' + st.cls + '">' + esc(stText) + '</span></div>' +
      '<div class="c q-ops">' + ops + '</div>' +
      '</div>';
  }

  // ---------------------------------------------------------------- 对外

  /* 快照签名：内容和上次一样就不重绘。

     快照每秒推一次，如果无脑重绘，用户点「移除」刚变成"确认移除"
     的按钮会被下一次推送换掉 —— 看起来就是点了没反应（踩过）。
   */
  var lastDraftSig = '';
  var lastTaskSig = '';

  function sigOf(list, fields) {
    return JSON.stringify(list.map(function (x) {
      return fields.map(function (f) { return x[f]; });
    }));
  }

  function apply(data) {
    if (!data) return;
    state.drafts = data.drafts || [];
    state.tasks = data.tasks || [];
    state.stats = data.stats || { pending: 0, running: 0, done: 0, stale: 0 };

    // 草稿：路径 + 状态 + 规则 + 文件数变了才重绘。
    // **必须把规则列表本身也算进签名** —— 下拉选项来自 window.RULES，
    // 只比草稿字段的话，新建/改名规则后签名没变，下拉里就还是旧的
    // 那几项（踩过：加了新规则要移除再添加才看得到）
    var ds = sigOf(state.drafts, ['path', 'state', 'rule_id', 'file_count'])
             + '|' + sigOf(window.RULES || [], ['id', 'name']);
    if (ds !== lastDraftSig) {
      lastDraftSig = ds;
      renderDrafts();
    }
    // checked 必须算进签名：改了勾选但签名没变的话，界面就不会重绘，
    // 看起来像"点了没反应"（踩过）
    var ts = sigOf(state.tasks, ['id', 'state', 'done_count', 'failed_count',
                                 'saved_bytes', 'file_count', 'checked']);
    if (ts !== lastTaskSig) {
      lastTaskSig = ts;
      renderTasks();
    }
  }

  /* 强制重绘（切换页签等需要重建 DOM 的场合） */
  function forceApply(data) {
    lastDraftSig = '';
    lastTaskSig = '';
    apply(data);
  }

  window.switchQueueTab = function (tab) {
    state.tab = tab;
    document.querySelectorAll('.qtab').forEach(function (b) {
      b.classList.toggle('active', b.dataset.tab === tab);
    });
    // 页签切换要重绘：签名没变的话平时不会重建 DOM
    renderTasks();
  };

  // ---------------------------------------------------------------- 操作

  /* 展开 / 收起一条路径下的文件列表。
     第一次展开才去后端取，之后用缓存（路径没变就不重复读目录）。 */
  /* 文件列表的排序状态。默认按大小降序 —— 用户最关心"哪个文件最占地方"。
     点表头切换：同列再点反方向，换列用该列默认方向（大小/分辨率/时长降序，
     名字/类型升序）。 */
  var fileSort = { key: 'size', dir: 'desc' };

  window.toggleDraftExpand = function (path) {
    var cur = expanded[path] || { open: false, files: null };
    if (cur.open) {
      expanded[path] = { open: false, files: cur.files };
      renderDrafts();
      return;
    }
    if (cur.files) {
      expanded[path] = { open: true, files: cur.files };
      renderDrafts();
      return;
    }
    // 第一步：只 scandir，几毫秒。立刻展开让用户看到文件名，
    // 分辨率时长先显示 "-"。
    expanded[path] = { open: true, files: [], loading: true };
    renderDrafts();

    VSACT.folderFiles(path, false).then(function (r) {
      if (!r || !r.ok) {
        expanded[path] = { open: false, files: [] };
        renderDrafts();
        notify((r && r.message) || t('tip.path_missing'), 'warn');
        return;
      }
      expanded[path] = { open: true, files: r.files || [], loading: false };
      renderDrafts();

      // 第二步：后台补分辨率与时长。探完直接替换，
      // 期间用户已经在看文件名了，不会觉得卡。
      var filed = r.files || [];
      if (!filed.length) return;
      VSACT.folderFiles(path, true).then(function (r2) {
        if (!r2 || !r2.ok) return;
        // 这期间用户可能已经收起或重开了，只更新还开着的
        var cur = expanded[path];
        if (!cur || !cur.open) return;
        expanded[path] = { open: true, files: r2.files || [], loading: false };
        renderDrafts();
      });
    });
  };

  /* 移除按钮的行内二次确认：第一次点变红「确认移除」，再点才真删。
     3 秒内没点第二次就自己复位 —— 避免误触后一直挂在那儿。 */
  /* 按路径找"当前那个"确认按钮。定时器回调里不能抓 btn 引用 ——
     中间只要重渲染过一次，那个引用就脱离文档了，回调里的判断会
     直接 return，按钮就永远卡在确认态（踩过）。 */
  function resetRemoveBtn(path) {
    var tr = document.querySelector('.draft-row[data-path="' +
      (window.CSS && CSS.escape ? CSS.escape(path) : path) + '"]');
    if (!tr) return;
    var btn = tr.querySelector('button[data-armed]');
    if (!btn) return;
    btn.dataset.armed = '0';
    btn.classList.remove('danger');
    btn.classList.add('danger-soft');
    btn.textContent = t('web.drafts.remove');
  }

  /* 每条路径一个定时器：同时点两行，先点的那行不会被后来的顶掉 */
  var armTimers = {};
  /* 处于"确认移除"状态的路径。渲染时按它恢复，否则重绘一次
     确认态就丢了，看起来像点了没反应 */
  var armedPaths = {};

  window.armRemove = function (btn, path) {
    if (btn.dataset.armed === '1') {
      clearTimeout(armTimers[path]);
      delete armTimers[path];
      delete armedPaths[path];
      removeDraftNow(path);
      return;
    }
    btn.dataset.armed = '1';
    btn.classList.remove('danger-soft');
    btn.classList.add('danger');
    btn.textContent = t('web.drafts.confirm_remove_btn');
    armedPaths[path] = true;
    clearTimeout(armTimers[path]);
    armTimers[path] = setTimeout(function () {
      delete armTimers[path];
      delete armedPaths[path];
      resetRemoveBtn(path);
    }, 3000);
  };

  /* 加入压缩任务：触发扫描，扫完才进队列。
     扫描期间这一行显示"正在创建…"，可以取消。 */
  window.enqueueDraft = function (path) {
    VSACT.enqueueDraft(path).then(function (r) {
      if (!r || !r.ok) {
        notify((r && r.message) || t('web.drafts.enqueue_failed'), 'err');
        return;
      }
      // 扫描完的通知由快照变化触发，这里不重复弹
    });
  };

  /* 取消扫描：和移除一样用行内二次确认，不弹系统弹窗 */
  window.cancelDraft = function (path) {
    VSACT.cancelEnqueue(path).then(function (r) {
      if (!r || !r.ok) {
        notify(t('web.drafts.cancel_failed'), 'err');
        return;
      }
      notify(t('web.drafts.cancelled'), 'info');
    });
  };

  /* 真正执行移除（行内二次确认已经点过了，这里不再问） */
  function removeDraftNow(path) {
    VSACT.removeFolder(path).then(function (r) {
      if (!r || !r.ok) {
        notify(t('web.drafts.remove_failed'), 'err');
        return;
      }
      delete expanded[path];
      notify(t('web.drafts.removed'), 'ok');
    });
  }
  window.removeDraftNow = removeDraftNow;

  /* 保留这个名字供右键菜单用：直接删，不再弹系统确认 */
  window.removeDraft = removeDraftNow;

  /* 队列里的移除同样用行内二次确认 */
  window.removeTask = function (taskId) {
    VSACT.removeTask(taskId).then(function (r) {
      if (!r || !r.ok) {
        notify((r && r.message) || t('tip.task_locked'), 'warn');
      }
    });
  };

  /* 队列行的移除按钮：第一次点变"确认移除"，再点才删 */
  var taskArmTimers = {};

  window.armRemoveTask = function (btn, taskId) {
    if (btn.dataset.armed === '1') {
      clearTimeout(taskArmTimers[taskId]);
      delete taskArmTimers[taskId];
      removeTask(taskId);
      return;
    }
    btn.dataset.armed = '1';
    btn.classList.remove('danger-soft');
    btn.classList.add('danger');
    btn.textContent = t('web.queue.confirm_remove_btn');
    clearTimeout(taskArmTimers[taskId]);
    taskArmTimers[taskId] = setTimeout(function () {
      delete taskArmTimers[taskId];
      // 同样按任务 id 找当前那个按钮，不抓引用
      var tr = document.querySelector('.queue-row[data-task="' + taskId + '"]');
      var b = tr && tr.querySelector('button[data-armed]');
      if (!b) return;
      b.dataset.armed = '0';
      b.classList.remove('danger');
      b.classList.add('danger-soft');
      b.textContent = t('web.queue.delete_task');
    }, 3000);
  };

  /* 拖拽排序提交。失败时把本地顺序回滚成后端真实顺序 */
  window.reorderTasks = function (ids) {
    VSACT.reorderTasks(ids).then(function (r) {
      if (!r || !r.ok) {
        notify((r && r.message) || t('tip.task_locked'), 'warn');
      }
      // 不管成败都重绘一次：成功用来对齐后端，失败用来回滚
      // （后端的真值下一次快照就会推上来，这里先让界面回到数据状态）
      renderTasks();
    });
  };

  /* 拖拽结束后请求重绘（位置没变时用，避免界面和后端不一致） */
  window.renderTasksNow = function () {
    renderTasks();
  };

  /* 打开某条任务的报告。报告按**任务**取，不是按路径：
     同一条路径跑过两次，就是两份独立的报告。 */
  window.openTaskReport = function (taskId) {
    var tk = state.tasks.find(function (x) { return x.id === taskId; });
    if (!tk) return;

    // 报告页用 reportFor 记住"当前在看哪一条"，这里换成任务形式
    window.reportFor = { path: tk.path, taskId: taskId };
    if (typeof reportFor !== 'undefined') {
      // app.js 里是 let 声明的模块级变量，这里改不到，走下面的流程
    }

    var titleEl = document.getElementById('report-title');
    if (titleEl) titleEl.textContent = t('web.nav.report');
    var subEl = document.getElementById('report-sub');
    if (subEl) {
      var now = new Date().toLocaleString(
        typeof lang === 'function' ? lang() : 'zh-CN', { hour12: false });
      subEl.innerHTML = '<span>' + esc(tk.path) + '</span>' +
        '<span class="vsep"></span><span>' +
        esc(t('web.report.generated', { time: now })) + '</span>';
    }
    var backEl = document.getElementById('report-back');
    if (backEl) backEl.style.display = 'inline-flex';
    var listEl = document.getElementById('report-list-mode');
    if (listEl) listEl.style.display = 'none';
    var bodyEl = document.getElementById('report-body');
    if (bodyEl) bodyEl.style.display = 'flex';

    if (typeof VSACT !== 'undefined') {
      VSACT.openReport(tk.path, taskId).then(function (res) {
        if (res && res.ok && typeof renderReportData === 'function') {
          renderReportData(res);
        }
      });
    }
    if (typeof activateView === 'function') activateView('report');
    else if (typeof switchView === 'function') switchView('report');
  };

  window.rescanTask = function (taskId) {
    VSACT.rescanTask(taskId).then(function (r) {
      if (!r || !r.ok) {
        notify((r && r.message) || t('tip.task_locked'), 'warn');
        return;
      }
      notify(t('web.queue.rescan_started'), 'info');
      if (typeof switchView === 'function') switchView('drafts');
    });
  };

  // ---------------------------------------------------------------- 右键菜单

  /* 当前右键的是哪一行：{path, taskId, kind}
     kind = 'draft'（草稿行）或 'task'（任务行）。两者的可用项不一样。 */
  var ctxTarget = null;

  function showCtx(e, target) {
    e.preventDefault();
    ctxTarget = target;
    var menu = document.getElementById('ctx-menu');
    if (!menu) return;

    // 草稿行没有"输出文件夹"（还没压过）；任务行才有子文件夹提示
    var subWrap = document.getElementById('ctx-item-subdir');
    var subSep = document.getElementById('ctx-sep-subdir');
    var showSub = !!(target.subdirs && target.subdirs.length);
    if (subWrap) subWrap.style.display = showSub ? '' : 'none';
    if (subSep) subSep.style.display = showSub ? '' : 'none';

    // 移除：草稿行是"移除路径"，任务行是"移除任务"，锁定不许点
    var lbl = document.getElementById('ctx-remove-label');
    if (lbl) {
      lbl.textContent = target.kind === 'task'
        ? t('web.queue.confirm_remove').replace(/？|\?$/, '')
        : t('web.drafts.remove');
      var item = lbl.parentNode;
      if (item) {
        var locked = target.kind === 'task' && target.locked;
        item.style.opacity = locked ? '.4' : '';
        item.style.pointerEvents = locked ? 'none' : '';
      }
    }

    menu.style.display = 'block';
    var w = 220, h = menu.offsetHeight || 200;
    var x = Math.min(e.clientX, innerWidth - w - 8);
    var y = Math.min(e.clientY, innerHeight - h - 8);
    menu.style.left = Math.max(8, x) + 'px';
    menu.style.top = Math.max(8, y) + 'px';
  }

  window.showQueueCtx = showCtx;

  window.ctxOpenSource = function () {
    if (!ctxTarget) return;
    VSACT.openFolder(ctxTarget.path, 'source').then(function (r) {
      if (!r || !r.ok) notify((r && r.message) || t('tip.path_missing'), 'warn');
    });
  };

  window.ctxOpenOutput = function () {
    if (!ctxTarget) return;
    VSACT.openFolder(ctxTarget.path, 'output').then(function (r) {
      if (!r || !r.ok) notify((r && r.message) || t('tip.path_missing'), 'warn');
    });
  };

  window.ctxOpenSubdir = function () {
    if (!ctxTarget) return;
    var d = (ctxTarget.subdirs || [])[0];
    if (!d) return;
    VSACT.openFolder(d, 'source');
  };

  window.ctxOpenLogs = function () {
    VSACT.openLogs();
  };

  window.ctxRemove = function () {
    if (!ctxTarget) return;
    if (ctxTarget.kind === 'task') {
      if (ctxTarget.locked) {
        notify(t('tip.task_locked'), 'warn');
        return;
      }
      window.removeTask(ctxTarget.taskId);
    } else {
      window.removeDraft(ctxTarget.path);
    }
  };

  window.QUEUE = { apply: apply, forceApply: forceApply, fmtBytes: fmtBytes };
  window.renderDrafts = renderDrafts;
  window.renderTasks = renderTasks;
})();
