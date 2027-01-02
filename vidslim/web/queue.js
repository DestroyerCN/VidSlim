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

  /* 已经点了垃圾桶、正等着二次确认的任务（id → 定时器）。
     用集合而不是"删除模式开关"：全局开关不好用，
     但垃圾桶图标比文字简洁，所以常态是图标，点了才变 √ / ×。 */
  var armedTasks = {};

  /* ---- 统一的删除控件（草稿区 + 任务队列共用一套） ----
     常态：一枚垃圾桶图标按钮，63×28（鼠标悬停变红）
     确认：√ × 两个按钮，各 30×28，间隔 3px —— 三数相加正好 63，
           所以切换时整格宽度不变，行内其它列不会跟着跳。
     5 秒不操作自动回常态；点 × 回常态；点 √ 执行删除。
     两处必须共用这个函数，否则样式迟早走散（以前就是文字版和图标版各一套）。 */
  var TRASH_W = 63, TRASH_H = 28, ARM_GAP = 3;

  function trashCell(opts) {
    // opts: { armed, id, act, path, locked }
    //   act  : 'task' | 'draft'，决定 data-* 用哪套（事件委托靠它分流）
    //   locked: true 时不渲染按钮（正在跑、不可操作）
    var a = opts.armed ? '1' : '0';
    if (opts.locked) {
      return '<span class="del-slot locked">' +
        '<span class="q-ops-lock">' + esc(t('web.queue.running_lock')) +
        '</span></span>';
    }
    var wrap = '<span class="del-slot' + (opts.armed ? ' armed' : '') +
      '" style="width:' + TRASH_W + 'px;height:' + TRASH_H + 'px">';

    var idAttr = opts.act === 'task'
      ? ' data-tact="remove" data-task-id="' + esc(opts.id) + '"'
      : ' data-act="remove" data-path="' + esc(opts.path) + '"';

    if (!opts.armed) {
      // 常态：单枚垃圾桶
      return wrap +
        '<button class="del-btn" data-armed="0"' + idAttr +
        ' title="' + esc(t('web.queue.delete_task')) + '">' +
        '<svg class="i i-sm"><use href="#i-trash"/></svg></button></span>';
    }
    // 已武装：√ ×
    // 用描边而不是文字字符：中文字体里的 ✓ ✕ 粗细随字体变、边缘还带衬线感，
    // 缩到 15px 很难看。描边能精确控制粗细和圆头（参考图那种重量感）。
    // 视口 16、线宽 2.8；转角用 round + 路径略放大，让笔画更饱满舒展。
    return wrap +
      '<button class="del-btn armed-yes" data-armed="1"' + idAttr +
      ' data-confirm="1" title="' + esc(t('web.queue.confirm_short')) + '">' +
      '<svg class="i" viewBox="0 0 16 16" aria-hidden="true">' +
      '<path d="M3.1 8.4 L6.3 11.5 L12.9 4.4" fill="none" ' +
      'stroke="currentColor" stroke-width="2.8" stroke-linecap="round" ' +
      'stroke-linejoin="round"/></svg></button>' +
      '<button class="del-btn armed-no" data-armed="1"' + idAttr +
      ' data-cancel="1" title="' + esc(t('web.common.cancel')) + '">' +
      '<svg class="i" viewBox="0 0 16 16" aria-hidden="true">' +
      '<path d="M4.1 4.1 L11.9 11.9 M11.9 4.1 L4.1 11.9" fill="none" ' +
      'stroke="currentColor" stroke-width="2.8" stroke-linecap="round"/>' +
      '</svg></button></span>';
  }

  function renderDrafts() {
    var tbody = document.getElementById('draft-tbody');
    var empty = document.getElementById('draft-empty');
    var wrap = document.getElementById('draft-wrap');
    if (!tbody) return;

    // 「全部加入」按钮：有可加入（非扫描中）的草稿才可用 —— 没有可做的事
    // 时保持禁用，比点了才提示"没有可加入的路径"更清楚
    var addAllBtn = document.getElementById('btn-draft-add-all');
    if (addAllBtn) {
      addAllBtn.disabled = !state.drafts.some(function (d) {
        return d.state !== 'scanning';
      });
    }

    if (!state.drafts.length) {
      tbody.innerHTML = '';
      if (empty) empty.style.display = '';
      if (wrap) {
        wrap.style.display = 'none';
        // 列表没了，浮条也要跟着收掉
        if (window.OverlayScroll) {
          var o0 = window.OverlayScroll.of(wrap);
          if (o0) o0.sync();
        }
      }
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
          trashCell({
            armed: !!armedPaths[d.path],
            path: d.path,
            act: 'draft'
          });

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
          else if (act === 'remove') {
            var cf = btn.dataset.confirm ? 'yes'
              : (btn.dataset.cancel ? 'no' : '');
            window.armRemove(btn, dpath, cf);
          }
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

    // 行数变了，悬浮滚动条的滑块长度要重算。
    // 不调用的话删到只剩两条滑块还是长条，得滚一下才刷新（2026-12-07 踩过）。
    if (wrap && window.OverlayScroll) {
      var ovl = window.OverlayScroll.of(wrap);
      if (ovl) ovl.sync();
    }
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
    // 容器已从 table-wrap 改成 queue-grid：没任务时整块（含表头）都要藏起来
    var wrap = document.getElementById('queue-grid');
    if (!tbody) return;

    // 表头文案与列模板跟着页签走。放在这里而不是只放 switchQueueTab：
    // 页面重载、语言切换后都会重新渲染，靠 switchQueueTab 会漏掉，
    // 表头就退回到静态的「预计节省」（2026-12-13 踩过：只加了 switchQueueTab，
    // 结果表头还是 11 列、行是 9 列，整片错位）。
    syncHeadForTab();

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

    // 行数变了，悬浮滚动条的粗细要重算
    if (window.OverlayScroll) {
      var qg = document.getElementById('queue-grid');
      if (qg) window.OverlayScroll.of(qg).sync();
    }

    // 行内按钮：和草稿区一样统一绑事件
    if (tbody) {
      tbody.querySelectorAll('.queue-row').forEach(function (tr) {
        var tid = tr.dataset.task;
        tr.querySelectorAll('button[data-tact]').forEach(function (btn) {
          btn.addEventListener('click', function (e) {
            e.stopPropagation();
            var act = btn.dataset.tact;
            if (act === 'remove') {
              // confirm: 'yes' 点了 √ 真删 / 'no' 点了 × 撤销 / 空 = 点垃圾桶
              var cf = btn.dataset.confirm ? 'yes'
                : (btn.dataset.cancel ? 'no' : '');
              window.armRemoveTask(btn, tid, cf);
            }
            else if (act === 'rescan') window.rescanTask(tid);
            else if (act === 'report') window.openTaskReport(tid);
          });
        });

        // 勾选：只切换"参与排队"，不改变顺序
        var cb = tr.querySelector('[data-tcheck]');
        if (cb) {
          cb.addEventListener('click', function (e) {
            e.stopPropagation();
            if (cb.disabled) return;
            VSACT.setTaskChecked(tid, !cb.classList.contains('on'));
          });
        }

        // 拖拽抓手
        var grip = tr.querySelector('[data-grip]');
        if (grip && window.QueueDrag) window.QueueDrag.bind(grip, tr);
      });
    }

    // 表头全选：也是圆点，三态（全选 / 部分 / 全不选）
    var allCell = document.getElementById('q-all-cell');
    if (allCell) {
      var pending = list.filter(function (v) {
        return v.state !== 'done' && v.state !== 'running';
      });
      var on = pending.filter(function (v) { return v.checked !== false; }).length;
      var allOn = pending.length > 0 && on === pending.length;
      var some = on > 0 && on < pending.length;
      allCell.innerHTML = '<button class="pick pick-all' +
        (allOn ? ' on' : '') + (some ? ' half' : '') + '"' +
        ' role="checkbox" aria-checked="' +
        (allOn ? 'true' : (some ? 'mixed' : 'false')) + '">' +
        '<svg viewBox="0 0 16 16" aria-hidden="true">' +
        '<rect x="1.2" y="1.2" width="13.6" height="13.6" rx="3" class="pick-ring"/>' +
        '<path d="M4.6 8.2 L7 10.6 L11.6 5.4" class="pick-tick"/></svg></button>';
      var allBtn = allCell.querySelector('.pick-all');
      allBtn.addEventListener('click', function () {
        var want = !allOn;
        (state.tasks || []).forEach(function (v) {
          if (v.state === 'done' || v.state === 'running') return;
          if ((v.checked !== false) === want) return;
          VSACT.setTaskChecked(v.id, want);
        });
      });
    }

    // 右键菜单
    if (tbody) {
      tbody.querySelectorAll('.queue-row').forEach(function (tr) {
        var v = state.tasks.find(function (x) { return x.id === tr.dataset.task; });
        if (!v) return;
        tr.addEventListener('contextmenu', function (e) {
          window.showQueueCtx(e, {
            kind: 'task', taskId: v.id, path: v.path,
            subdirs: v.subdirs || [], locked: v.state === 'running',
            state: v.state,
            failedCount: v.failed_count || 0,
            failedRetried: !!v.failed_retried_id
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

    /* 「清理已完成」只在"已完成"页签、且确实有已完成任务时出现。
       没有可清的东西还摆个按钮，点了只会弹一个空确认框。 */
    var clearBtn = document.getElementById('qtab-clear-done');
    if (clearBtn) {
      var show = (state.tab === 'done') && (state.stats.done > 0);
      clearBtn.style.display = show ? 'inline-flex' : 'none';
    }
    /* 「清空未勾选」只在"待执行"页签、且存在未勾选的待执行任务时出现。 */
    var clearUcBtn = document.getElementById('qtab-clear-unchecked');
    if (clearUcBtn) {
      var unchecked = (state.tasks || []).filter(function (v) {
        return v.state === 'pending' && v.checked === false;
      }).length;
      clearUcBtn.style.display = (state.tab !== 'done' && unchecked > 0)
        ? 'inline-flex' : 'none';
    }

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
    var checked = v.checked !== false;

    // ---- 勾选：方形勾选框 ----
    // 多选、布尔值 → 方形，这是桌面软件通行约定（圆形/圆点留给与它互斥的单选）。
    // 仍用按钮自绘：原生 checkbox 的颜色没法完全跟着主题走，
    // 深色主题下会露出系统蓝。
    var dot;
    if (isDone) {
      dot = '<span class="dim">\u2014</span>';
    } else {
      dot = '<button class="pick' + (checked ? ' on' : '') + '"' +
        ' data-tcheck="' + esc(v.id) + '"' +
        (isRunning ? ' disabled' : '') +
        ' role="checkbox" aria-checked="' + (checked ? 'true' : 'false') + '">' +
        '<svg viewBox="0 0 16 16" aria-hidden="true">' +
        '<rect x="1.2" y="1.2" width="13.6" height="13.6" rx="3" class="pick-ring"/>' +
        '<path d="M4.6 8.2 L7 10.6 L11.6 5.4" class="pick-tick"/></svg></button>';
    }

    // ---- 抓手：放在压缩规则左边 ----
    var grip = sortable
      ? '<span class="grip" data-grip title="' + esc(t('web.queue.drag_hint')) +
        '"><svg viewBox="0 0 8 14" aria-hidden="true">' +
        '<circle cx="2" cy="2.5" r="1.1"/><circle cx="6" cy="2.5" r="1.1"/>' +
        '<circle cx="2" cy="7" r="1.1"/><circle cx="6" cy="7" r="1.1"/>' +
        '<circle cx="2" cy="11.5" r="1.1"/><circle cx="6" cy="11.5" r="1.1"/>' +
        '</svg></span>'
      : '<span class="grip disabled"></span>';

    // ---- 四个数字列（表头写含义，行内只留值） ----
    // 已完成行和待执行行的口径不同，表头也跟着换（见 app.js 切页签那段）：
    //   待执行：文件总数 / 可压缩 / 已跳过 / 预计节省
    //   已完成：文件总数 / 已压缩 / 已跳过 / 实际节省
    // 「文件总数」两页都必须是**扫到的总数**（v.file_count）。
    // 以前已完成行填的是 done_count，于是"96 个文件的目录"显示成 1，
    // 看着像只处理了一个文件。
    // 「可压缩」必须由后端按任务状态给，不能用 file_count - skip_count 去减：
    // 复用的成品既不在 skip 里、也不是待压，一减就被算成"要压"（2026-12-11 踩过）
    var filesCell = v.file_count || 0;
    var encodeCell, skipCell, savedCell;
    if (isDone) {
      encodeCell = v.done_count || 0;
      skipCell = v.skip_count || 0;
      savedCell = fmtBytes(v.saved_bytes);
    } else {
      encodeCell = v.encode_count || 0;
      skipCell = v.skip_count || 0;
      savedCell = fmtBytes(v.est_saved_bytes);
    }
    // 一个可压的都没有：整行结果就是"无事可做"，这些数字列标灰。
    // 判据用 encode_count === 0（比 skip_count 更准：复用成品也算进 skip 了，
    // 用 file_count 相减会把"已有成品"误判成还有活）。
    // 注意这里只能声明一次 —— 之前多写了一行同名的 var，后者把前者覆盖掉，
    // 而且用的是旧口径（2026-12-12 清理）。
    var allSkipped = !isDone && v.file_count > 0 && !v.encode_count;
    // 失败标记：独立一列（在「实际节省」与「状态」之间）。
    // 只在「已完成」且该任务有失败文件时显示；平时这一格是空的。
    // 已重新添加过的（failed_retried_id 有值）显示淡色，提示处理过了。
    var hasFail = isDone && v.failed_count > 0;
    var retried = !!(v.failed_retried_id);
    var failedTag = hasFail
      ? '<span class="q-fail' + (retried ? ' retried' : '') + '"' +
        ' title="' + esc(retried
          ? t('web.queue.failed_retried')
          : t('web.queue.failed_tip', { n: v.failed_count })) + '">!</span>'
      : '';

    // ---- 删除：垃圾桶 →（点一下）√ × 两个按钮 ----
    // 5 秒后 / 点别处 / 点 × → 回常态。和草稿区共用 trashCell()。
    var del = trashCell({
      armed: !!armedTasks[v.id],
      id: v.id,
      act: 'task',
      locked: isRunning
    });

    var stText = t(st.key);
    if (isStale) stText = t('web.queue.state_stale');

    /* 勾选框和序号两格只在「待执行」输出。
       已完成是只读列表，勾选和排序都用不上。
       对应的表头由 CSS 的 .tab-done 一并隐藏，列数才对得上。 */
    var pickCells = isDone
      ? ''
      : '<div class="c">' + dot + '</div>' +
        '<div class="c q-idx">' + (idx + 1) + '</div>';

    /* 查看报告用图标按钮，不再写「查看报告」四个字：
       一列宽按钮占地方，图标复用左侧边栏「处理报告」那个，一眼就认。
       不带 title / aria-label，避免悬停出现多余的文字提示。 */
    var reportBtn = '<button class="btn-icon q-report" data-tact="report">'
      + '<svg class="i i-sm"><use href="#i-report"/></svg></button>';

    return '<div class="queue-row' + (isStale ? ' stale' : '') +
      (isRunning ? ' running' : '') + (checked ? '' : ' unchecked') +
      (sortable ? ' sortable' : '') +
      '" data-task="' + esc(v.id) + '" data-sortable="' + (sortable ? 1 : 0) + '">' +
      pickCells +
      '<div class="q-path"><span class="path-cell" title="' + esc(v.path) + '">' +
      esc(v.path) + '</span></div>' +
      '<div class="c">' + grip + '</div>' +
      '<div class="c"><span class="rule-name-cell">' +
      esc(v.rule_name || '') + '</span></div>' +
      '<div class="c num' + (allSkipped ? ' dim' : '') + '">' + filesCell + '</div>' +
      '<div class="c num' + (allSkipped ? ' dim' : '') + '">' + encodeCell + '</div>' +
      '<div class="c num' + (allSkipped ? ' dim' : '') + '">' + skipCell + '</div>' +
      '<div class="c num' + (allSkipped ? ' dim' : '') + '">' + savedCell + '</div>' +
      '<div class="c q-fail-cell">' + failedTag + '</div>' +
      '<div class="c"><span class="' + st.cls + (hasFail ? ' has-fail' : '') + '">' +
      esc(stText) + '</span></div>' +
      '<div class="c q-ops">' + (isStale
        ? '<button class="btn sm" data-tact="rescan">' +
          esc(t('web.queue.rescan')) + '</button>'
        : (isDone ? reportBtn : del)) + '</div>' +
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
                                 'saved_bytes', 'file_count', 'checked',
                                 'failed_retried_id']);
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

  /* 表头 + 列模板 跟着当前页签走。**渲染和切页签两处都要调**：
     只在切页签里设，首屏重绘就会退回静态表头（11 列），
     而行是 9 列 —— 整片错位（2026-12-13 踩过）。 */
  function syncHeadForTab() {
    var done = (state.tab === 'done');
    /* 「已完成」不参与勾选、也不排序，勾选框和序号这两列整列去掉。
       隐藏交给 CSS：容器加 .tab-done，那两列 display:none，
       grid 的模板也跟着换（见 style.css 的 .queue-grid.tab-done）。 */
    var grid = document.getElementById('queue-grid');
    if (grid) grid.classList.toggle('tab-done', done);

    // 待执行 = 还能做什么（可压缩 / 预计节省）
    // 已完成 = 做成了什么（已压缩 / 实际节省）
    var encTh = document.getElementById('qg-col-encode');
    if (encTh) {
      encTh.textContent = done
        ? t('web.queue.col_encoded')
        : t('web.queue.col_encode');
    }
    var savedTh = document.getElementById('qg-col-saved');
    if (savedTh) {
      savedTh.textContent = done
        ? t('web.queue.col_saved_actual')
        : t('web.queue.col_saved');
    }
    /* 勾选框和序号那两格由 CSS 的 .queue-grid.tab-done 隐藏
       （表头用 .q-all-cell / .q-order-cell 定位，行里干脆不输出这两格），
       这里不用动 DOM —— 两处一改反而容易漏一处。 */
  }
  window.syncHeadForTab = syncHeadForTab;

  window.switchQueueTab = function (tab) {
    state.tab = tab;
    document.querySelectorAll('.qtab').forEach(function (b) {
      b.classList.toggle('active', b.dataset.tab === tab);
    });
    syncHeadForTab();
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

  /* 每条路径一个定时器：同时点两行，先点的那行不会被后来的顶掉 */
  var armTimers = {};
  /* 处于"确认移除"状态的路径。渲染时按它恢复，否则重绘一次
     确认态就丢了，看起来像点了没反应 */
  var armedPaths = {};

  /* 草稿区的删除交互 —— 和任务队列完全同一套（垃圾桶 → √ ×）。
     这里是渲染驱动：改 armedPaths 再 renderDrafts()，不直接摸 DOM。
     直接改 DOM 的话，中间只要重渲染一次，手里那个 btn 引用就脱离文档了，
     后续判断全部落空、按钮永远卡在确认态（老实现踩过）。 */
  window.armRemove = function (btn, path, confirm) {
    if (confirm === 'yes') {
      disarmDraft(path);
      removeDraftNow(path);
      return;
    }
    if (confirm === 'no') {
      disarmDraft(path);
      renderDrafts();
      return;
    }
    if (armedPaths[path]) { disarmDraft(path); renderDrafts(); return; }
    // 一次只留一个确认态
    Object.keys(armedPaths).forEach(function (p) {
      if (p !== path) disarmDraft(p);
    });
    armedPaths[path] = true;
    renderDrafts();
    armTimers[path] = setTimeout(function () {
      delete armTimers[path];
      delete armedPaths[path];
      renderDrafts();
    }, 5000);
  };

  function disarmDraft(path) {
    clearTimeout(armTimers[path]);
    delete armTimers[path];
    delete armedPaths[path];
  }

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

  /* 删除的二次确认：常态是垃圾桶图标，点一下变红色「确认」。
     恢复条件：5 秒到了，或者点页面空白处、按 Esc、点了别的行的垃圾桶。

     为什么不是"点一次就删"：这一列很窄、又紧挨着状态，手滑一下
     整条任务就没了（含扫描结果），重加要重扫。多一步值得。 */
  var DISARM_MS = 5000;

  function disarm(taskId) {
    var tm = taskArmTimers[taskId];
    if (tm) clearTimeout(tm);
    delete taskArmTimers[taskId];
    if (armedTasks[taskId]) {
      delete armedTasks[taskId];
      renderTasks();
    }
  }

  function disarmAll(exceptId) {
    Object.keys(armedTasks).forEach(function (id) {
      if (id !== exceptId) disarm(id);
    });
  }

  /* 删除控件的统一交互（草稿区 / 任务队列共用一套）
     - 常态点垃圾桶 → 进入确认态（√ ×），起 5 秒计时
     - 点 √          → 执行删除
     - 点 × / Esc / 点别处 / 超时 → 回常态
     一次只允许一条处于确认态：满屏红色 √ 分不清点哪个。 */
  window.armRemoveTask = function (btn, taskId, confirm) {
    // 确认态里点了 √
    if (confirm === 'yes') {
      disarm(taskId);
      removeTask(taskId);
      return;
    }
    if (confirm === 'no') {
      disarm(taskId);
      renderTasks();
      return;
    }
    // 确认态里又点了（不是 √/×）→ 当取消处理，避免卡住
    if (armedTasks[taskId]) {
      disarm(taskId);
      renderTasks();
      return;
    }
    disarmAll(taskId);
    armedTasks[taskId] = true;
    renderTasks();
    taskArmTimers[taskId] = setTimeout(function () {
      delete taskArmTimers[taskId];
      if (!armedTasks[taskId]) return;
      delete armedTasks[taskId];
      renderTasks();
    }, DISARM_MS);
  };

  /* 点空白处 / Esc 撤销待确认状态（两个区都管）。
     用捕获阶段：行内的按钮自己 stopPropagation，不该把别人的确认取消掉。 */
  document.addEventListener('mousedown', function (e) {
    var hasTask = Object.keys(armedTasks).length > 0;
    var hasDraft = Object.keys(armedPaths).length > 0;
    if (!hasTask && !hasDraft) return;
    if (e.target.closest && e.target.closest('button[data-tact="remove"]')) return;
    if (e.target.closest && e.target.closest('button[data-act="remove"]')) return;
    if (hasTask) disarmAll(null);
    if (hasDraft) {
      Object.keys(armedPaths).forEach(disarmDraft);
      renderDrafts();
    }
  }, true);

  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape' && e.key !== 'Esc') return;
    var hasTask = Object.keys(armedTasks).length > 0;
    var hasDraft = Object.keys(armedPaths).length > 0;
    if (!hasTask && !hasDraft) return;
    if (hasTask) disarmAll(null);
    if (hasDraft) {
      Object.keys(armedPaths).forEach(disarmDraft);
      renderDrafts();
    }
  }, true);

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

    // 重新添加失败视频：只在「已完成且含失败」的任务上有，已重新添加过的不显示
    var retryWrap = document.getElementById('ctx-item-retry');
    var retrySep = document.getElementById('ctx-sep-retry');
    var showRetry = target.kind === 'task' && target.state === 'done' &&
      target.failedCount > 0 && !target.failedRetried;
    if (retryWrap) retryWrap.style.display = showRetry ? '' : 'none';
    if (retrySep) retrySep.style.display = showRetry ? '' : 'none';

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

  /* 重新添加失败视频：把这条已完成任务里的失败文件，以一个新任务的形式
     加回队列（同路径、同规则、同输出目录）。后端会把原任务的标记改成
     "已重新添加"，界面上的叹号和"已完成"红色随之恢复。 */
  window.ctxRetryFailed = function () {
    if (!ctxTarget || !ctxTarget.taskId) return;
    VSACT.retryFailedVideos(ctxTarget.taskId).then(function (r) {
      if (!r || !r.ok) {
        notify((r && r.message) || t('tip.task_locked'), 'warn');
        return;
      }
      notify(t('web.queue.failed_retried'), 'ok');
    });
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

  /* ============================================================
     清理已完成任务（批量）

     用户的诉求：已完成且确认过的任务对他没意义了，要能一次清干净。
     这是不可逆操作，所以走二次确认（照开机自动关机那个框）。
     勾选「同时清理相关处理报告」默认不勾 —— 只清任务行是安全的，
     连报告一起清才算真删东西。
     ============================================================ */
  function openClearDoneModal() {
    var m = document.getElementById('clear-done-modal');
    if (!m) return;
    var cb = document.getElementById('clear-done-reports');
    if (cb) cb.checked = false;            // 默认不勾
    // 把"要清几条"摆在框里，用户能确认自己清的是不是想清的那批
    var n = (state.stats && state.stats.done) || 0;
    var sub = document.getElementById('clear-done-count');
    if (sub) {
      sub.textContent = t('clear_done.count', { n: n });
    }
    m.classList.add('show');
  }

  function closeClearDoneModal(ok) {
    var m = document.getElementById('clear-done-modal');
    var cb = document.getElementById('clear-done-reports');
    var withReports = !!(cb && cb.checked);
    if (m) m.classList.remove('show');
    if (!ok) return;
    if (typeof VSACT === 'undefined' || !VSACT.clearCompleted) return;
    VSACT.clearCompleted(withReports).then(function (res) {
      if (!res || !res.ok) {
        if (typeof notify === 'function') {
          notify(t('clear_done.failed'), 'err');
        }
        return;
      }
      if (typeof notify === 'function') {
        var msg = withReports
          ? t('clear_done.done_with_reports',
              { n: res.tasks, r: res.batches })
          : t('clear_done.done', { n: res.tasks });
        notify(msg, 'ok');
      }
    });
  }

  // onclick 里要用，必须挂到 window
  window.openClearDoneModal = openClearDoneModal;
  window.closeClearDoneModal = closeClearDoneModal;

  /* ============================================================
     清空未勾选（待执行页）的二次确认弹窗
     ============================================================ */
  function uncheckedCount() {
    return (state.tasks || []).filter(function (v) {
      return v.state === 'pending' && v.checked === false;
    }).length;
  }

  function openClearUncheckedModal() {
    var m = document.getElementById('clear-unchecked-modal');
    if (!m) return;
    var sub = document.getElementById('clear-unchecked-count');
    if (sub) sub.textContent = t('clear_unchecked.count', { n: uncheckedCount() });
    m.classList.add('show');
  }

  function closeClearUncheckedModal(ok) {
    var m = document.getElementById('clear-unchecked-modal');
    if (m) m.classList.remove('show');
    if (!ok) return;
    if (typeof VSACT === 'undefined' || !VSACT.clearUnchecked) return;
    VSACT.clearUnchecked().then(function (res) {
      if (!res || !res.ok) {
        if (typeof notify === 'function') {
          notify(t('clear_unchecked.failed'), 'err');
        }
        return;
      }
      if (typeof notify === 'function') {
        notify(t('clear_unchecked.done', { n: res.tasks || 0 }), 'ok');
      }
    });
  }

  window.openClearUncheckedModal = openClearUncheckedModal;
  window.closeClearUncheckedModal = closeClearUncheckedModal;

  window.QUEUE = { apply: apply, forceApply: forceApply, fmtBytes: fmtBytes };
  window.renderDrafts = renderDrafts;
  window.renderTasks = renderTasks;
})();
