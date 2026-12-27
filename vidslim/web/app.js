/* 通用确认框的当前 Promise 结算函数。
   必须用 var 而且放在文件最前面：jsConfirm 可能被 BRIDGE 层的
   事件回调早早调到，用 let 会撞上"初始化前访问"（踩过）。 */
var _confirmResolve = null;

/* ============================================================
   示例数据（纯浏览器预览用）。
   在 pywebview 里跑时，bridge.js 会把 window.DATA / window.RULES
   换成后端推来的真实数据，这里的值只是初始占位。
   ============================================================ */
var RULES = window.RULES || [
  {id:'r0', name:'默认规则', isDefault:true, builtin:true},
  {id:'r1', name:'高质量存档', isDefault:false, builtin:false},
  {id:'r2', name:'小体积分发', isDefault:false, builtin:false},
];

var DATA = window.DATA || [
  {
    id:'p1', path:'G:\\宽屏桌面', checked:true, expanded:true,
    encode:7, skip:0, duration:'5:19', size:'1066.1 MB',
    rule:'r0', done:1, total:7, running:true, state:'running',
    files:[
      {name:'anime-girl-chilling-on-a-tank-....mp4', size:'65.7 MB', state:'pending'},
      {name:'Desktop 2022.08.29 - 23.55.09.01.mp4', size:'71.7 MB', state:'pending'},
      {name:'noire_night_v2.mp4', size:'37.0 MB', state:'skip'},
      {name:'Normal.mp4', size:'52.8 MB', state:'ok'},
      {name:'city-walk-rainy-night.mp4', size:'128.4 MB', state:'err'},
      {name:'final-cut-master.mp4', size:'298.1 MB', state:'pending'},
      {name:'long-take-raw.mkv', size:'412.6 MB', state:'run'},
    ]
  },
  {
    id:'p2', path:'D:\\剪辑素材', checked:true, expanded:true,
    encode:4, skip:1, duration:'3:42', size:'288.3 MB',
    rule:'r1', done:1, total:4, running:false, state:'pending',
    files:[
      {name:'opening-teaser.mp4', size:'88.2 MB', state:'pending'},
      {name:'broll-skyline.mp4', size:'45.1 MB', state:'ok'},
      {name:'interview-cut.mp4', size:'132.6 MB', state:'pending'},
      {name:'ambient-loop.mp4', size:'22.4 MB', state:'skip'},
    ]
  },
  {
    id:'p3', path:'E:\\录屏归档', checked:false, expanded:false,
    encode:3, skip:1, duration:'9:41', size:'461.9 MB',
    rule:'r2', done:0, total:3, running:false, state:'pending',
    files:[
      {name:'screen-record-001.mp4', size:'210.9 MB', state:'pending'},
      {name:'tutorial-demo.mp4', size:'96.3 MB', state:'err'},
      {name:'meeting-recording.mp4', size:'154.7 MB', state:'pending'},
    ]
  },
];

const STATE_TEXT_KEY = {pending:'web.state.pending', ok:'web.state.done',
  skip:'web.state.skipped', err:'web.state.failed',
  cancel:'web.state.cancelled', run:'web.state.processing'};
const stateText = (k) => (typeof t === 'function' ? t(STATE_TEXT_KEY[k] || k) : k);
const ICON_FILM = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3"><rect x="1.5" y="2.5" width="13" height="11" rx="1.6"/><path d="M4.5 2.5v11M11.5 2.5v11M1.5 6h3M1.5 10h3M11.5 6h3M11.5 10h3"/></svg>';

/* ============================================================
   视图切换
   ============================================================ */
function switchView(id){
  // 点侧边栏「处理报告」= 看列表；从任务列表右键进来才直接看详情
  if(id==='report') showReportList();
  // 进规则页时重取一次：占用状态是随时变的（路径可能刚跑完解锁），
  // 不重取的话界面上还挂着过期的锁
  if(id==='rules' && typeof refreshRulesNow === 'function') refreshRulesNow();
  // 进设置页时重取一次：自启动的真实状态在程序外面（启动文件夹里的快捷方式），
  // 用户可能刚在资源管理器里删掉它。只靠推送不会变，重取一次才准。
  if(id==='settings' && typeof refreshSettings === 'function') refreshSettings();
  // 进设置页时刷新一次环境检查（缺 ffmpeg 时界面照常开，靠这里给引导）
  if(id==='settings' && typeof refreshEnvCheck === 'function') refreshEnvCheck();
  activateView(id);
}

/* 只切视图，不做任何内容重建（openReport 用，避免被列表覆盖） */
function activateView(id){
  document.querySelectorAll('.nav-item').forEach(n=>n.classList.toggle('active', n.dataset.view===id));
  document.querySelectorAll('.view').forEach(v=>v.classList.remove('active'));
  document.getElementById('view-'+id).classList.add('active');
  closeAllSelect();
  // 切页后各容器位置全变了，悬浮滚动条要按新位置重算；
  // 隐藏掉的页面里 sync 会自动把浮条收起来。
  if(window.OverlayScroll) window.OverlayScroll.bindAll();
  /* 滚动联动监听在切页时补挂一次（幂等，见 _scrollWatched）。
     **必须同步挂**，不能放 requestAnimationFrame —— 放进去的话
     切页后的第一次滚动会落在"尚未绑定"的窗口里，那一下就丢，
     用户看到的就是"滚了半天高亮不动"（2026-12-13 实测）。
     挂完之后立刻同步一次高亮，让选中项对上当前滚动位置。 */
  if(typeof initSetScrollWatch === 'function'){
    initSetScrollWatch();
    const box = document.querySelector('.view.active .settings-content');
    if(box && typeof onBoxScroll === 'function') onBoxScroll(box);
  }
  // 调试通道：页面切换打点（默认关着时是空函数）
  if(window.VSDebugTap) window.VSDebugTap.view(id);
}

/* ============================================================
   渲染任务表
   ============================================================ */
function ruleName(id){ return (RULES.find(r=>r.id===id)||RULES[0]).name; }

/* 旧的文件级表格已被任务队列页取代（queue.js），这里保留空实现：
   app.js 里还有几处调用它，删掉函数名会连带报错。 */
function renderTable(){}

function badge(state){
  return `<span class="badge ${state}">${stateText(state)}</span>`;
}
function badgeHtml(p){
  if(p.running) return `<span class="badge run">${p.done}/${p.total}</span>`;
  if(p.done>=p.total) return `<span class="badge ok">✓ ${p.total}/${p.total}</span>`;
  return `<span class="badge pending">${p.done}/${p.total}</span>`;
}
function ruleSelectHtml(p){
  const opts = RULES.map(r=>`<div class="opt ${r.id===p.rule?'active':''}" onclick="pickRule('${p.id}','${r.id}',event)">${escapeHtml(r.name)}${r.isDefault?'（默认）':''}</div>`).join('');
  return `<div class="select rule-select" data-rule-for="${p.id}">
    <div class="select-box sm" onclick="toggleSelect(this,event)"><span>${escapeHtml(ruleName(p.rule))}</span><span class="chev">▼</span></div>
    <div class="select-menu">${opts}</div>
  </div>`;
}

function pickRule(pid, rid, e){
  e.stopPropagation();
  const p = DATA.find(x=>x.id===pid);
  closeAllSelect();
  if(!p) return;
  // 正在处理的路径不许换规则：中途换会让同一路径里混着两套参数。
  // 后端也会拒，这里先拦一次避免白跑一趟。
  if(p.running){
    toast(t('tip.rule_locked_busy'));
    renderTable();
    return;
  }
  if(typeof VSACT === 'undefined' || typeof window.pywebview === 'undefined'){
    p.rule = rid;                    // 纯浏览器预览：只改本地
    renderTable();
    return;
  }
  VSACT.setRule(p.path, rid).then(r => {
    if(!r || !r.ok){
      toast((r && r.message) || t('tip.rule_locked_busy'));
    }
    // 后端会重扫这条路径，定时推送的快照回来自然刷新；
    // 这里不先改本地值，免得显示的和实际不一致
    renderTable();
  });
}
/* 草稿区的勾选已经取消（勾选现在只存在于任务队列的每条任务上）。
   togglePathCheck / toggleAll / syncChecked 三个函数随之删除 ——
   它们会把 window.DATA 里已经不存在的 checked 字段当作勾选列表发给后端，
   结果是一次空数组，等于**每次刷新都把所有任务取消勾选**（踩过）。 */
function togglePath(id){
  const p = DATA.find(x=>x.id===id);
  if(p){ p.expanded = !p.expanded; renderTable(); }
}
function expandAllCtx(on){
  DATA.forEach(p=>p.expanded = on);
  renderTable();
}

/* ============================================================
   报告：两种进入方式
   · 点侧边栏「处理报告」      → 显示报告列表（每条路径一行）
   · 从任务列表右键「查看处理报告」→ 直接显示该路径的详情
   ============================================================ */
let reportFor = null;

function showReportList(){
  reportFor = null;
  document.getElementById('report-title').textContent = t('web.nav.report');
  document.getElementById('report-sub').textContent = t('web.report.empty');
  document.getElementById('report-back').style.display = 'none';
  document.getElementById('report-body').style.display = 'none';
  document.getElementById('report-list-mode').style.display = 'flex';
  renderReportList();
}

function renderReportList(){
  const box = document.getElementById('rlist');
  /* 没有东西可列时分两种，别一律甩一句"还没添加任何路径"：
       ① 根本没加路径 → 告诉用户去哪儿加
       ② 加了但一个都没跑完 → 说明是"还没报告"，不是"没路径"
     报告页看到"没添加路径"会莫名其妙（用户在报告页，不是添加页） */
  /* 有没有"跑过"的路径。
     ghost 行（有完成记录、引擎里没 job）**不带文件明细** —— 那要读几十条
     记录，后端只给统计好的计数。所以原来的 `p.files.some(...)` 对 ghost
     永远返回 false，界面直接走空状态、根本渲染不到下面（2026-12-13 踩过：
     后端明明造了 ghost 行，报告页还是"当前没有报告"）。
     有 ghost 就算有东西可看；普通行照旧看 file.state。 */
  const hasAnyDone = DATA.some(p => p.ghost
    ? (p.total || 0) > 0
    : (p.files || []).some(
        f => f.state && f.state !== 'pending' && f.state !== 'queued'));
  if(!DATA.length || !hasAnyDone){
    const noPath = !DATA.length;
    const title = noPath
      ? t('web.report.no_paths_title')
      : t('web.report.none_title');
    const note = noPath
      ? t('web.report.no_paths_note')
      : t('web.report.none_note');
    /* 空状态与「添加路径」页保持同一套观感：
       虚线框（由 .rlist.is-empty 提供）+ 图标 / 标题 / 说明竖排居中。
       图标尺寸也从 34 提到 38，与 draft-empty 那个一致 ——
       之前报告页图标偏小，两页切换时能看出差别（用户 2026-12-13）。 */
    box.innerHTML = `<div class="report-empty">
        <div class="drop"><svg class="i" style="width:38px;height:38px;stroke-width:1.3"><use href="#i-report"/></svg></div>
        <div class="big">${title}</div>
        <div class="empty-line">${note}</div>
      </div>`;
    /* 空状态让容器撑满（.rlist 平时按行数收缩，没行时会缩成一条，
       边框只包住上半截 —— 用户 2026-12-13 指出） */
    box.classList.add('is-empty');
    return;
  }
  box.classList.remove('is-empty');
  box.innerHTML = DATA.map(p=>{
    let ok=0, sk=0, er=0;
    if(p.ghost){
      /* 历史路径（引擎里没这个 job，数据来自 state.json 的完成记录）：
         不带逐文件明细，后端直接给好计数。 */
      ok = p.ok_count || 0; sk = p.skip_count2 || 0; er = p.err_count || 0;
    } else {
      p.files.forEach(f=>{ if(f.state==='ok')ok++; else if(f.state==='skip')sk++; else if(f.state==='err')er++; });
    }
    const failTxt = er
      ? t('web.report.fail', { n: `<b style="color:var(--err)">${er}</b>` })
      : t('web.report.fail', { n: 0 });
    /* 路径放 data-id，不拼进 onclick。
       内联 onclick="openReport('${p.id}')" 会把 Windows 路径里的
       反斜杠当 JS 转义符吃掉：'G:\Videos\folder-c' 求值成 'G:Videos\u0002D'，
       DATA.find 永远匹配不上 → 点了没反应（踩过，用户 2026-12-10 报）。
       事件委托挂在容器上，id 从 dataset 取，原样传递不经任何转义。 */
    /* 时间放在路径下面第二行，不挤在右侧那排数字里 ——
       右侧要放 4 个计数，再加时间会把路径压得很短。
       后端给的是 "2026-12-12 19:58:27"，这里保留年月日时分、去掉秒：
       秒对"认出这是哪一批报告"没用，但**年份要留** ——
       报告是长期留存的，跨年之后只写 12-12 分不清是哪一年
       （用户 2026-12-12 问"能有年吗"）。 */
    const when = (p.last_done_at || '').slice(0, 16);
    return `<div class="rrow" data-report-id="${escapeHtml(p.id)}">
      <span class="rmain">
        <span class="rpath">${escapeHtml(p.path)}</span>
        ${when ? `<span class="rtime">${escapeHtml(when)}</span>` : ''}
      </span>
      <span class="rmeta">${t('web.report.files', { n: p.ghost ? (p.total || 0) : p.files.length })}</span>
      <span class="rmeta">${t('web.report.ok', { n: `<b style="color:var(--ok)">${ok}</b>` })}</span>
      <span class="rmeta">${t('web.report.skip', { n: sk })}</span>
      <span class="rmeta">${failTxt}</span>
      <span class="rarrow">›</span>
    </div>`;
  }).join('');

  /* 点行进详情。委托挂在 #rlist 上（只挂一次），
     这样列表重绘多少次都不用重绑。 */
  if (!box.dataset.clickBound) {
    box.dataset.clickBound = '1';
    box.addEventListener('click', function (e) {
      var row = e.target.closest && e.target.closest('.rrow[data-report-id]');
      if (!row) return;
      openReport(row.dataset.reportId || row.getAttribute('data-report-id'));
    });
  }
}

/* 从右键 / 列表进入单路径详情 */
function openReport(id){
  try {
    _openReportInner(id);
  } catch (e) {
    /* 详情页任何一步抛异常都不能静默 —— 表现是"点了没反应"，
       用户以为按钮坏了。把错误摆出来，至少能定位。 */
    if (typeof notify === 'function') {
      notify('打开报告失败：' + (e && e.message ? e.message : e), 'err');
    }
    if (window.console) console.error('[openReport]', e);
  }
}

function _openReportInner(id){
  const p = DATA.find(x=>x.id===id);
  if(!p) return;
  reportFor = id;

  document.getElementById('report-title').textContent = t('web.nav.report');
  // 路径和生成时间同一行，中间加一条细竖线分隔（不再各占一行）
  const now = new Date().toLocaleString(
    (typeof lang === 'function' ? lang() : 'zh-CN'), {hour12:false});
  document.getElementById('report-sub').innerHTML =
    `<span>${escapeHtml(p.path)}</span><span class="vsep"></span><span>${t('web.report.generated', { time: now })}</span>`;
  document.getElementById('report-back').style.display = 'inline-flex';
  document.getElementById('report-list-mode').style.display = 'none';
  document.getElementById('report-body').style.display = 'flex';

  let ok=0, sk=0, er=0;
  /* ghost 行没有逐文件明细，用后端给好的计数，别先闪一串 0 */
  if(p.ghost){
    ok = p.ok_count || 0; sk = p.skip_count2 || 0; er = p.err_count || 0;
  } else {
    p.files.forEach(f=>{ if(f.state==='ok')ok++; else if(f.state==='skip')sk++; else if(f.state==='err')er++; });
  }
  const totalFiles = p.ghost ? (p.total || 0) : p.files.length;
  // 先按“只有计数”渲染一版（体积合计要等后端精确数据回来才有）
  _renderSummary({total: totalFiles, ok: ok, skip: sk, err: er});
  _renderRuleSummary(null);

  const finished = p.done >= p.total;
  document.getElementById('report-warn').style.display = finished? 'none':'flex';

  renderReportRows(p.files.map(f=>({
    name: f.name, state: f.state, size: f.size,
    out_size: '—', elapsed: '—'
  })), finished, null);   /* 硬件统计只有后端知道，先留空，下一步拉精确数据补上 */

  // 有后端时再拉一份精确数据（压缩后体积、耗时只有后端知道）
  if(typeof VSACT !== 'undefined' && typeof window.pywebview !== 'undefined'){
    /* 第二个参数传 p.id：历史行（ghost）的 id 是批次 id，
       后端据此只取那一批的文件和指标 —— 同路径跑过两次时，
       点不同行要看不同结果。普通行的 id 就是路径，等价于不传。 */
    VSACT.openReport(p.path, p.ghost ? p.id : '').then(res=>{
      if(res && res.ok && reportFor === id) renderReportData(res);
    });
  }
  // 直接切视图，不能走 switchView —— 那个会调用 showReportList() 把详情覆盖掉
  activateView('report');
}

/* 只重画表格行 */
function renderReportRows(files, finished, hw){
  document.getElementById('report-tbody').innerHTML = files.map(f=>`
    <tr><td>${escapeHtml(f.name)}</td>
        <td class="c-center">${badge(f.state)}</td>
        <td>${f.size || '—'}</td>
        <td>${f.out_size || '—'}</td>
        <td>${f.elapsed || '—'}</td></tr>`).join('');
  renderMetrics(finished, hw);
}

/* 后端回报的完整报告数据 */

/* 字节 → "653.5 MB"（与后端 _human_size 同一口径）。
   放大到 GB 档后保留一位小数，其余保留一位 MB。 */
function _fmtBytes(n){
  n = Number(n) || 0;
  if(n <= 0) return '—';
  const mb = n / (1024 * 1024);
  if(mb >= 10240) return (mb / 1024).toFixed(1) + ' GB';
  return mb.toFixed(1) + ' MB';
}

/* 摘要行：文件总数 / 成功 / 跳过 / 失败 +（有数据时）压缩前 / 压缩后 / 减少%。
   每一段都是固定的格子、固定宽度 —— 数字位数变化时不会把后面的文字挤走
   （用户 2026-12-24 要求）。体积三格只在后端给了 before_bytes 时出现。 */
function _renderSummary(s){
  const box = document.getElementById('summary-cards');
  if(!box) return;
  const ok = s.ok || 0, sk = s.skip || 0, er = s.err || 0;
  const before = Number(s.before_bytes || 0);
  const after = Number(s.after_bytes || 0);
  let html = `
    <span class="sum-item"><span class="num">${s.total||0}</span><span class="lbl">${t("web.hw.file_count")}</span></span>
    <span class="sum-vsep"></span>
    <span class="sum-item ok"><span class="num">${ok}</span><span class="lbl">${t("web.state.ok")}</span></span>
    <span class="sum-item skip"><span class="num">${sk}</span><span class="lbl">${t("web.state.skipped")}</span></span>
    <span class="sum-item err"><span class="num">${er}</span><span class="lbl">${t("web.state.failed")}</span></span>`;
  if(before > 0){
    const pct = after > 0 ? Math.max(0, Math.round((before - after) / before * 100)) : 0;
    html += `
    <span class="sum-vsep"></span>
    <span class="sum-item size"><span class="lbl">${t("web.report.before_total")}</span><span class="num">${_fmtBytes(before)}</span></span>
    <span class="sum-item size"><span class="lbl">${t("web.report.after_total")}</span><span class="num">${_fmtBytes(after)}</span></span>
    <span class="sum-item pct"><span class="lbl">${t("web.report.saved_pct")}</span><span class="num">${pct}%</span></span>`;
  }
  box.innerHTML = html;
}

/* 规则摘要行（「本次规则」）：把 8 个字段按固定顺序拼成一句话，
   每个字段独立成一个 span，不因数字位数变化而错位（用户 2026-12-24 要求）。
   放在「运行指标」标题的右侧。没给规则（老批次 / 没跑完）就留空。 */
function _ruleLabels(rule){
  const enc = String(rule.encoder || '');
  const encMap = { av1: 'AV1', hevc: 'H.265', h264: 'H.264' };
  const encLabel = encMap[enc] || enc.toUpperCase();
  const qKey = 'rules.quality.' + (rule.quality || '');
  const qLabel = (typeof t === 'function') ? t(qKey) : (rule.quality || '');
  return { encLabel, qLabel: (qLabel === qKey ? (rule.quality || '') : qLabel) };
}

function _renderRuleSummary(rule){
  const el = document.getElementById('report-rule');
  if(!el) return;
  if(!rule || !rule.encoder){ el.textContent = ''; return; }
  const { encLabel, qLabel } = _ruleLabels(rule);
  const res = rule.short_side ? ('最大 ' + rule.short_side + 'p') : '原分辨率';
  const fps = rule.fps_cap ? ('最大 ' + Math.round(rule.fps_cap) + 'fps') : '原帧率';
  const parts = [
    encLabel,
    qLabel + ' CQ ' + (rule.cq != null ? rule.cq : '—'),
    res,
    fps,
  ];
  if(rule.audio_bitrate) parts.push(rule.audio_bitrate);
  if(rule.audio_channels) parts.push(rule.audio_channels === 'stereo' ? '立体声' : '原声道');
  if(rule.subtitle) parts.push(rule.subtitle === 'drop' ? '移除字幕' : '字幕内嵌');
  el.innerHTML = parts.map(p => `<span>${escapeHtml(String(p))}</span>`).join('<span class="sep">·</span>');
}

function renderReportData(res){
  const s = res.summary || {};
  _renderSummary(s);
  _renderRuleSummary(res.rule || null);
  const finished = !!res.finished;
  document.getElementById('report-warn').style.display = finished ? 'none' : 'flex';
  renderReportRows(res.files || [], finished, res.hw || null);
}

/* 从任务列表右键进入 */
function openReportCtx(){
  if(ctxPath) openReport(ctxPath);
}

/* 运行指标：整批完成时才有数字，未完成只写一句话 */
function renderMetrics(finished, hw){
  const grid = document.getElementById('metric-grid');
  if(!finished){
    grid.innerHTML = `<span class="v" style="grid-column:1/-1;color:var(--text-3)">${t("web.hw.pending")}</span>`;
    return;
  }
  /* 数据来自后端 hwstats（底栏每 5 秒采一次的那批点），
     不是写死的示例值。结构：{enc:{min,max,avg,n}, io:{...}, speed:{...}}。
     取不到的项是 null（比如重开软件后看历史报告 —— 统计只在本次 session 里
     累积），这时整行显示 —，不要编一个数字出来。 */
  const fmt = (v, unit, digits) => (
    typeof v === 'number' && isFinite(v)
      ? v.toFixed(digits) + unit
      : '—'
  );
  const pick = (key, unit, digits) => {
    const s = (hw && hw[key]) || null;
    if(!s) return ['—', '—'];
    return [fmt(s.max, unit, digits), fmt(s.avg, unit, digits)];
  };
  const rows = [
    [t('web.hw.gpu_load'), ...pick('enc', '%', 0)],
    [t('web.hw.write_rate'), ...pick('io', ' MB/s', 1)],
    [t('web.hw.speed'), ...pick('speed', 'x', 2)],
  ];
  /* 三列：项目 / 峰值 / 平均。
     原来四列（项目 / 峰值 / 谷值 / 平均）。谷值对用户没意义（一个跑满
     编码的任务，谷值永远是 0 或个位数，只是噪音），2026-12-23 用户
     要求去掉，平均列左移补位，右侧腾出空间画曲线。
     数值列固定 96px 而不是 1fr：'1fr' 会把三列拉成等分整个面板，
     一旦某个值是 "—"，三个短横线隔着老远（用户 2026-12-13 指出）。 */
  grid.innerHTML =
    `<span class="k">${t("web.hw.item")}</span>` +
    `<span class="k">${t("web.hw.peak")}</span>` +
    `<span class="k">${t("web.hw.avg")}</span>` +
    rows.map(([k, peak, avg]) =>
      `<span class="mk">${k}</span>` +
      `<span class="v">${peak}</span>` +
      `<span class="v">${avg}</span>`
    ).join('');

  /* 右侧曲线：三条线叠在同一个视图里。
     每条线各自归一化（按自身 min–max 映射到 0–100%），否则三种量纲
     混在一起，百分数会顶到天花板、倍速会压在地上，没法看。
     绝对数值靠悬停时的提示框显示 —— 外面只留峰值和平均两列。 */
  renderMetricChart(hw && hw.points, hw);
}

/* 运行指标曲线（报告页右侧）。
   points 结构：{enc: [[进度%, 值], ...], io: [...], speed: [...]}，
   进度是 0–100 的百分比（任务总时长的占比，短任务长任务都铺满横轴）。
   鼠标在图上移动时，按横向位置取对应进度的实测值显示提示框；
   鼠标离开就隐藏。 */
const HW_CHART = { lines: [
  { key: 'enc', labelKey: 'web.hw.gpu_load', color: 'var(--hw-enc)',
    fmt: (v) => v.toFixed(0) + '%' },
  { key: 'io', labelKey: 'web.hw.write_rate', color: 'var(--hw-io)',
    fmt: (v) => v.toFixed(1) + ' MB/s' },
  { key: 'speed', labelKey: 'web.hw.speed', color: 'var(--hw-speed)',
    fmt: (v) => v.toFixed(2) + 'x' },
] };


/* 悬停小窗里的「显卡硬件」行：解码负载 / 温度 / 功耗 / 显存。
   值来自 hw.hw_detail（每个键一组 [[进度%, 值], ...]），按当前悬停进度取最近点。
   取不到的不显示（不打 "—"）—— 无卡机器上这组行自然消失。
   2026-12-24 起：解码负载不进曲线，只在这里显示。 */
function _metricDetailAt(points, hw, pct){
  const detail = hw && hw.hw_detail;
  if(!detail) return [];
  const pick = (arr) => {
    if(!arr || !arr.length) return null;
    let best = null, bd = Infinity;
    arr.forEach(([px, v]) => {
      const d = Math.abs(px - pct);
      if(d < bd){ bd = d; best = v; }
    });
    return best;
  };
  const rows = [];
  const dec = pick(detail.dec);
  if(dec != null) rows.push({q: t('web.hw.dec'), v: dec.toFixed(0) + '%'});
  const temp = pick(detail.temp);
  if(temp != null) rows.push({q: t('web.hw.temp'), v: temp.toFixed(0) + ' °C'});
  const power = pick(detail.power);
  if(power != null) rows.push({q: t('web.hw.power'), v: power.toFixed(0) + ' W'});
  const vram = pick(detail.vram);
  if(vram != null) rows.push({q: t('web.hw.vram'), v: (vram/1024).toFixed(1) + ' GB'});
  return rows;
}

/* 悬停小窗里的「本次规则」行：编码器 / 画质 / 分辨率 / 帧率 / 音频 / 声道 / 字幕。
   数据来自 hw.rule（后端批次快照）。 */
function _metricRuleRows(rule){
  if(!rule || !rule.encoder) return [];
  const { encLabel, qLabel } = _ruleLabels(rule);
  const rows = [];
  rows.push({q: t('web.hw.enc_info'), v: encLabel});
  rows.push({q: t('web.hw.quality'), v: qLabel + (rule.cq != null ? ' CQ ' + rule.cq : '')});
  rows.push({q: t('web.hw.resolution'), v: rule.short_side ? (rule.short_side + 'p') : '原分辨率'});
  rows.push({q: t('web.hw.fps'), v: rule.fps_cap ? (Math.round(rule.fps_cap) + 'fps') : '原帧率'});
  if(rule.audio_bitrate) rows.push({q: t('web.hw.audio'), v: rule.audio_bitrate});
  if(rule.audio_channels) rows.push({q: t('web.hw.channels'), v: rule.audio_channels === 'stereo' ? '立体声' : '原声道'});
  if(rule.subtitle) rows.push({q: t('web.hw.subtitle'), v: rule.subtitle === 'drop' ? '移除' : '内封'});
  return rows;
}

function renderMetricChart(points, hw){
  const box = document.getElementById('metric-chart');
  if(!box) return;
  const lines = HW_CHART.lines.filter(l => points && points[l.key] && points[l.key].length);
  if(!lines.length){
    box.innerHTML = '';
    box.style.display = 'none';
    return;
  }
  box.style.display = '';

  const W = 460, H = 104, PAD = 2;            // 画布与内边距
  const plotW = W - PAD * 2, plotH = H - PAD * 2;

  /* 每条线按自己的 min/max 归一化到 0–1（纵向）。
     min == max 时（整批稳定不变）放中间，别除 0。 */
  const norm = (vals) => {
    let mn = Infinity, mx = -Infinity;
    vals.forEach(([, v]) => { if(v < mn) mn = v; if(v > mx) mx = v; });
    const span = mx - mn;
    return (v) => span > 0 ? (v - mn) / span : 0.5;
  };

  /* 采样点 → SVG 折线 path。
     坐标用横向进度（0–100）直接铺满，纵向是归一化后的 0–1（0 在底）。 */
  const pathOf = (pts, nf) => pts.map(([px, v], i) => {
    const x = PAD + (px / 100) * plotW;
    const y = PAD + (1 - nf(v)) * plotH;
    return (i ? 'L' : 'M') + x.toFixed(1) + ' ' + y.toFixed(1);
  }).join(' ');

  /* 统一采样点：三条线的点可能不一样（某项没采到），
     按横向进度取并集，用来挑鼠标位置对应的点。 */
  const svg = lines.map(l => {
    const nf = norm(points[l.key]);
    return `<path d="${pathOf(points[l.key], nf)}" fill="none" ` +
      `stroke="${l.color}" stroke-width="1.6" stroke-linejoin="round" ` +
      `stroke-linecap="round"/>`;
  }).join('');

  /* 图例：三色小方块 + 名称，放在图上方（不占纵向空间） */
  const legend = lines.map(l =>
    `<span class="mcl"><i style="background:${l.color}"></i>${t(l.labelKey)}</span>`
  ).join('');

  box.innerHTML =
    `<div class="mcl-row">${legend}</div>` +
    `<div class="mch-wrap">` +
      `<svg class="mch" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">` +
        svg +
      `</svg>` +
      `<div class="mch-vline" hidden></div>` +
      `<div class="mch-tip" hidden></div>` +
    `</div>`;

  /* 交互：鼠标在图上移动 → 按横向位置找最近的进度点，显示竖线 + 提示框 */
  const wrap = box.querySelector('.mch-wrap');
  const vline = box.querySelector('.mch-vline');
  const tip = box.querySelector('.mch-tip');
  if(!wrap || !vline || !tip) return;

  const showAt = (clientX) => {
    const r = wrap.getBoundingClientRect();
    if(!r.width) return;
    const pct = Math.max(0, Math.min(100, ((clientX - r.left) / r.width) * 100));
    /* 对每条线找横向进度最接近的点（进度是 0–100，直接比差） */
    const hits = lines.map(l => {
      let best = null, bd = Infinity;
      points[l.key].forEach(([px, v]) => {
        const d = Math.abs(px - pct);
        if(d < bd){ bd = d; best = v; }
      });
      return { name: t(l.labelKey), color: l.color,
               val: best == null ? '—' : l.fmt(best) };
    });
    vline.style.left = pct + '%';
    vline.hidden = false;
    /* 详细小窗：三条曲线值 + 显卡硬件（解码/温度/功耗/显存）当前采样值，
       以及这一批用的规则参数（编码器 / 画质 / 分辨率 / 帧率 / 音频 / 字幕）。
       "当前值" 按鼠标横向位置对应的进度点取，取不到的行不显示（不打 "—"）。
       2026-12-24 定的：小窗可以比曲线本身高（浮层，不占布局）。 */
    let html = hits.map(h =>
      `<div class="mct-row"><i style="background:${h.color}"></i>` +
      `<span class="q">${escapeHtml(h.name)}</span>` +
      `<span class="v">${escapeHtml(h.val)}</span></div>`
    ).join('');
    const dt = _metricDetailAt(points, hw, pct);
    if(dt.length){
      html += '<div class="mct-sep"></div>' + dt.map(d =>
        `<div class="mct-row"><span class="q">${escapeHtml(d.q)}</span>` +
        `<span class="v">${escapeHtml(d.v)}</span></div>`).join('');
    }
    const rl = _metricRuleRows(hw && hw.rule);
    if(rl.length){
      html += '<div class="mct-sep"></div>' + rl.map(d =>
        `<div class="mct-row"><span class="q">${escapeHtml(d.q)}</span>` +
        `<span class="v">${escapeHtml(d.v)}</span></div>`).join('');
    }
    tip.innerHTML = html;
    tip.hidden = false;
    /* 提示框跟着鼠标横向走，但贴着边缘时往里收，别被裁掉 */
    const tw = tip.offsetWidth || 150;
    let left = clientX - r.left + 12;
    if(left + tw > r.width - 4) left = clientX - r.left - tw - 12;
    tip.style.left = Math.max(4, left) + 'px';
    /* 定位基准是 .mch-wrap（曲线区）。
       2026-12-24 用户定：**小窗只能向上突破，不向下突破** —— 底边贴住
       曲线区底部、整体往上长。这样它永远不越过「运行指标」卡片的下边界，
       不会被下方内容裁掉，悬停时画面也稳。
       bottom:auto 时用 CSS 的 bottom 贴底 + 自动高度：tip 内容变多就往上顶。 */
    tip.style.top = 'auto';
    tip.style.bottom = '0px';
  };

  wrap.addEventListener('mousemove', (e) => showAt(e.clientX));
  wrap.addEventListener('mouseleave', () => {
    vline.hidden = true;
    tip.hidden = true;
  });
}

/* ============================================================
   规则列表 —— 已由 bridge.js 的 renderRulePane 接管

   这里原来有一套原型版的 renderRules()，用假数据 RULES 重建列表。
   接了真后端之后它仍在被 applySnapshot 每秒调用，结果是：
   真实列表刚渲染出来就被假数据冲掉，看起来就是"默认规则时有时无"。
   整段删掉，不留空壳 —— 留着迟早又被谁调一次。
   ============================================================ */

/* ============================================================
   设置内部分组
   ============================================================ */
/* ============================================================
   设置：左侧只做快速跳转，所有设置都在同一页
   ============================================================ */
// 程序主动滚动时先屏蔽监听，否则中途经过的分组会把高亮抢走
let setScrolling = 0;

function scrollToSec(id){
  // 滚动容器从目标分组的祖先里找，不写死 id ——
  // 设置页叫 set-content，关于页叫 about-content，写死的话后者点不动。
  const sec = document.getElementById(id);
  if(!sec) return;
  const box = sec.closest('.settings-content');
  if(!box) return;
  // 用 offsetTop 手动算，不依赖 scrollIntoView（各浏览器对容器支持不一致）。
  // **不减 box.offsetTop**：容器本身就是 .set-sec 的 offsetParent，
  // el.offsetTop 已经相对滚动内容。多减一次会让跳转位置偏上 12px 左右，
  // 而且分组越靠后偏得越明显（2026-12-13 修，与 onBoxScroll 同一个原因）。
  const target = Math.max(0, sec.offsetTop - 4);
  /* 自己实现平滑滚动。
     CSS 的 scroll-behavior:smooth 已在 style.css 里去掉 ——
     它会让所有 scrollTop 赋值都异步化并在 WebView2 下吞掉 scroll 事件
     （滚动联动失效的根因）。平滑这个效果只有跳转需要，就放这里做。 */
  smoothScrollTo(box, target);
  setActiveNav(id);
  // 平滑滚动约 300ms，这段时间别让监听改高亮
  setScrolling = Date.now() + 450;
}

/* 平滑滚动到指定位置。约 260ms，缓出。
   为什么自己做而不用 CSS scroll-behavior:smooth：
   那个属性会让容器**所有** scrollTop 赋值都异步化，并在 WebView2 下
   导致 scroll 事件被合并/吞掉 —— 滚动联动因此完全失效（2026-12-13）。
   用 setTimeout 驱动而不是 rAF：rAF 在没有渲染帧时会停摆，
   动画就走不完（headless/最小化场景实测）。 */
function smoothScrollTo(box, target){
  if(!box) return;
  const start = box.scrollTop;
  const dist = target - start;
  if(Math.abs(dist) < 2){ box.scrollTop = target; return; }
  const dur = 260, t0 = Date.now();
  function step(){
    const p = Math.min(1, (Date.now() - t0) / dur);
    /* ease-out cubic：起步快、收尾稳，比线性自然 */
    const e = 1 - Math.pow(1 - p, 3);
    box.scrollTop = start + dist * e;
    if(p < 1) setTimeout(step, 16);
    else box.scrollTop = target;
  }
  step();
}

function setActiveNav(id){
  // 两个页面各有一组导航，按目标分组的祖先找对应的那组
  const sec = document.getElementById(id);
  const content = sec && sec.closest('.settings-content');
  const body = content && content.closest('.settings-body');
  const nav = body && body.querySelector('.settings-nav');
  const scope = nav || document.getElementById('set-nav');
  if(!scope) return;
  scope.querySelectorAll('.n-item').forEach(n=>{
    n.classList.toggle('active', n.dataset.sec === id);
  });
}

/* 滚动时高亮跟随：取最后一个"顶部已经滚过去"的分组。
   分组列表从 DOM 现取，不写死 —— 关于页的分组和设置页不一样。

   ⚠️ 别减 box.offsetTop。`.settings-content` 自己就是各 `.set-sec` 的
   offsetParent，所以 el.offsetTop **已经相对于滚动内容**了；
   再减一次容器偏移等于多减，第一个分组会算出负数，
   滚到页顶时永远判不出当前是哪一块（2026-12-13 用户报的"不同步"）。
   直接用 el.offsetTop 和 scrollTop 比即可。 */
function onBoxScroll(box){
  /* 返回 true 表示"这次真的处理了"，false 表示被时间窗挡掉。
     调用方（_pollScroll）据此决定要不要下一帧重试。 */
  if(Date.now() < setScrolling) return false;
  if(!box) return false;
  const y = box.scrollTop + 24;   // 留一点余量，标题刚碰到顶部就切换
  /* 只数**真正显示**的分组。
     ⚠️ 不能用 offsetParent !== null 判断：设置页/关于页是两个互斥的
     view，**未激活的那个整体 display:none**，里面所有块的 offsetParent
     都是 null。用它过滤会把整页块全滤掉，滚动时一块都选不中 ——
     关于页"不联动"就是这么来的（2026-12-13 踩过）。
     改用 getComputedStyle 只看**块自己**的 display，
     不受祖先隐藏的影响。 */
  const secs = Array.from(box.querySelectorAll(':scope > .set-sec'))
    .filter(el => getComputedStyle(el).display !== 'none');
  if(!secs.length) return false;

  let cur = null;
  secs.forEach(el=>{
    if(el.offsetTop <= y) cur = el.id;
  });

  /* 滚到底时，末块可能还没"顶到"判定线（内容短、或末块本身很矮），
     但用户已经看到它了 —— 这时补选末块。
     注意必须**先算 cur 再考虑到底**，且到底的条件要收紧：
     之前写成"任何时刻到底就强制选末块"，导致滚回顶部时
     scrollHeight 没变、条件仍成立，高亮卡在末块不动（2026-12-13 踩过）。
     现在只在"确实处于底部附近"且"cur 不是末块"时才补。 */
  const atBottom = box.scrollTop + box.clientHeight >= box.scrollHeight - 2;
  const lastId = secs[secs.length - 1].id;
  if(atBottom && cur !== lastId && box.scrollTop > 0){
    cur = lastId;
  }

  if(cur) setActiveNav(cur);
}

function initScrollWatch(sel){
  document.querySelectorAll(sel).forEach(box=>{
    /* 防重复绑定：切页时会被反复调用 */
    if(box._scrollWatched) return;
    box._scrollWatched = true;
    /* 两路监听：scroll 事件 + rAF 轮询。
       **必须两路都有** —— 2026-12-13 实测在 WebView2 下 scroll 事件
       极其稀疏（连续滚 8 次只来 1 个），单靠事件会导致高亮长时间不跟随。
       rAF 轮询只比较一个数字，平时几乎零开销，且切到后台自动停。 */
    box.addEventListener('scroll', ()=>onBoxScroll(box), {passive:true});
    _pollScroll(box);
  });
}

/* 位置轮询。**用 setInterval 而不是 requestAnimationFrame**：
   rAF 只在"有渲染帧"时才跑，窗口最小化、被遮挡、或某些 WebView2 状态下
   会整段停摆，高亮就冻住不动。轮询只需每 100ms 比一个整数，
   开销可忽略，而且任何状态下都可靠（2026-12-13 定）。
   页面不可见时浏览器本来就会降频，无需额外处理。 */
const _SCROLL_POLL_MS = 100;
function _pollScroll(box){
  if(box._polling) return;
  box._polling = true;
  let last = -1;
  const timer = setInterval(function(){
    /* 容器被移除（切页重建）就停掉，避免泄漏 */
    if(!box.isConnected){ clearInterval(timer); box._polling = false; return; }
    const cur = box.scrollTop;
    if(cur === last) return;
    /* onBoxScroll 可能因 setScrolling 时间窗直接返回（刚点过跳转）。
       那种情况下别把 last 记成"已处理"，否则等时间窗过了也不会再补，
       高亮永远停在旧位置。 */
    try {
      if(onBoxScroll(box)) last = cur;
    } catch(e){ /* 单帧异常不中断轮询 */ }
  }, _SCROLL_POLL_MS);
  box._pollTimer = timer;
}

function initSetScrollWatch(){
  initScrollWatch('#set-content');
  initScrollWatch('#about-content');
  /* 首屏把高亮落到第一块上。否则刚切到设置页时一个都不选中，
     看起来像"没生效"（2026-12-13）。 */
  ['#set-content', '#about-content'].forEach(function(sel){
    const box = document.querySelector(sel);
    if(!box) return;
    const first = box.querySelector(':scope > .set-sec');
    if(first) setActiveNav(first.id);
  });
}

/* ============================================================
   下拉
   ============================================================ */
/* 关闭所有下拉。
   以菜单为准来遍历：菜单被移到 body 下之后，容器上不一定还挂着 open 类
   （选完选项那条路径只去了 open、没去 is-open），只按容器找会漏掉，
   下一次点击就因为"容器里没有菜单"而打不开（踩过）。 */
function closeAllSelect(){
  document.querySelectorAll('.select-menu.is-open').forEach(function (m) {
    m.classList.remove('is-open');
    if (m._owner) releaseMenu(m, m._owner);
  });
  // 容器上的 open 类一并清掉（视觉上不影响，但留着会误导后续判断）
  document.querySelectorAll('.select.open').forEach(function (s) {
    s.classList.remove('open');
  });
}
/* 打开下拉，并判断该往下还是往上展开。

   窗口底部附近的下拉往下展开会被窗口边缘裁掉（踩过），
   这里按实际尺寸算：下方放不下、上方更宽裕时，菜单贴到下拉框上方。
   菜单是 position:fixed，坐标全部由下面的 openSelect 写入。
*/
/* 把菜单挂到 body 下再定位。

   为什么不靠 position:fixed 解决：Chromium 里只要祖先有
   overflow:hidden（表格单元格就是），fixed 子元素照样被裁 ——
   实测菜单只露出 7px（用户反馈的"被行截断"）。
   唯一可靠的办法是让菜单脱离那一串祖先，直接挂在 body 上。 */
function adoptMenu(menu){
  if (menu.dataset.adopted) return;
  menu.dataset.adopted = '1';
  document.body.appendChild(menu);
}

/* 把菜单放回它原来的下拉容器（关闭时调，避免 body 下越积越多） */
function releaseMenu(menu, sel){
  if (!sel || !menu.dataset.adopted) return;
  sel.appendChild(menu);
  delete menu.dataset.adopted;
  menu.style.left = '';
  menu.style.top = '';
}

function openSelect(sel){
  const box = sel.querySelector('.select-box');
  const menu = sel.querySelector('.select-menu');
  if(!box || !menu) return;

  adoptMenu(menu);
  menu._owner = sel;          // 记归属，关闭时放回去
  // 挂到 body 之后 ".select.open .select-menu" 选不中了，用独立类控制显示
  menu.classList.add('is-open');
  sel.classList.add('open');

  const r = box.getBoundingClientRect();
  const mw = menu.offsetWidth;
  const mh = menu.offsetHeight;

  // 水平：默认和下拉框左边对齐，右边超出视口就往左挪
  let left = r.left;
  if (left + mw > window.innerWidth - 8) {
    left = Math.max(8, r.right - mw);
  }

  // 垂直：默认往下展开；下方放不下且上方更宽裕就翻到上方
  const roomBelow = window.innerHeight - r.bottom - 8;
  const roomAbove = r.top - 8;
  let top;
  if (mh > roomBelow && roomAbove > roomBelow) {
    top = Math.max(8, r.top - mh - 6);
  } else {
    top = r.bottom + 6;
  }

  menu.style.left = Math.round(left) + 'px';
  menu.style.top = Math.round(top) + 'px';
  // 菜单可能比下拉框宽，别让它被父容器压缩
  menu.style.minWidth = Math.round(mw || r.width) + 'px';
}

/* 页面滚动或窗口缩放时，fixed 菜单会和下拉框脱节，直接关掉 */
['scroll', 'resize'].forEach(function (ev) {
  window.addEventListener(ev, function () { closeAllSelect(); }, true);
});

function toggleSelect(box, e){
  e.stopPropagation();
  const sel = box.parentElement;
  const wasOpen = sel.classList.contains('open');
  closeAllSelect();
  if(!wasOpen) openSelect(sel);
}
/* 下拉的通用绑定。
   选择器用 ".select" 而不是 "[data-select]" —— 规则下拉的容器是
   [data-draft-rule]（见 queue.js 的 ruleSelectHtml），它也是 .select，
   但不会被 [data-select] 匹配到，结果点了不展开（踩过）。
   动态渲染出来的下拉（草稿区、队列区）由各自的渲染函数绑，
   这里只管静态 HTML 里的那几个。 */
function bindStaticSelects(){
  document.querySelectorAll('.select > .select-box').forEach(box=>{
    box.addEventListener('click', e=>{
      e.stopPropagation();
      const sel = box.parentElement, wasOpen = sel.classList.contains('open');
      closeAllSelect();
      if(!wasOpen) openSelect(sel);
    });
  });

  // 静态下拉的选项：**事件委托**，挂在 document 上。
  // 不能逐个 addEventListener —— 菜单打开时会被移到 body 下（见 adoptMenu），
  // 那时 opt 已经不在 .select 里了，直接绑的监听器对不上下一次打开的那份
  // （踩过：点选项没反应，值不写回后端）
  if (!document.body.dataset.optDelegated) {
    document.body.dataset.optDelegated = '1';
    document.addEventListener('click', e => {
      const opt = e.target.closest('.opt');
      if (!opt) return;
      const menu = opt.closest('.select-menu');
      if (!menu) return;
      // 只处理静态下拉（data-select 容器由菜单的 _owner 指回来）
      const sel = menu._owner || menu.closest('.select');
      if (!sel || !sel.dataset || !('select' in sel.dataset)) return;

      e.stopPropagation();
      menu.querySelectorAll('.opt').forEach(o => o.classList.remove('active'));
      opt.classList.add('active');
      const labelEl = sel.querySelector('.select-box span');
      if (labelEl) labelEl.textContent = opt.textContent;

      const key = sel.dataset.key;
      const value = opt.dataset.value !== undefined
        ? opt.dataset.value : opt.textContent.trim();
      // 先取归属再关，关闭会把菜单还回去、_owner 清掉
      closeAllSelect();
      if (key) {
        if (sel.closest('.rule-content')) {
          applyRuleField(key, value, opt.textContent.trim());
        } else {
          applySetting(key, value, opt.textContent.trim());
        }
      }
    });
  }
}

/* 清理项的 data-i18n key → 后端 kind。
   原来靠"显示文字"反查，切语言后文字变了就全查不到（踩过）。
   现在从 key 名推导，与语言无关。 */
function kindOfEl(el) {
  // 类型名可能在 el 自己身上，也可能在它的内层 span 上
  // （加了 ⓘ 之后，data-i18n 挂到名字那个 span 里了）。
  // 两种都要找到，否则 kind 为空 → 条数不填。
  let key = el.dataset.i18nKey || el.dataset.i18n || '';
  if(!key){
    const inner = el.querySelector && el.querySelector('[data-i18n]');
    if(inner) key = inner.dataset.i18n || '';
  }
  if(!key){
    const owner = el.closest && el.closest('[data-i18n]');
    if(owner) key = owner.dataset.i18n || '';
  }
  const m = /^settings\.data\.kind\.(\w+)$/.exec(key);
  return m ? m[1] : '';
}

/* 影响压缩速度、但不会立刻改变"正在压的那个文件"的配置项。
   执行中改这些要额外说明生效时机，否则用户以为立刻变快/变慢了。 */
var PERF_KEYS = ['encode_concurrency', 'scan_concurrency',
                 'sample_concurrency', 'priority', 'encoder'];

/* ============================================================
   标题栏拖动窗口
   ============================================================
   pywebview 自带的 drag-region 在按下时会先把窗口"归位"一下，
   拖起来会先跳一下再跟手。这里自己做：

   按下：记下窗口原点 + 鼠标原点
   移动：新位置 = 窗口原点 + (当前鼠标 - 鼠标原点)

   全程用屏幕绝对坐标算位移，不用"每次移动都去问窗口在哪"——
   后者会把上一帧的延迟叠进来，越拖越飘。
*/
function bindTitlebarDrag(){
  const bar = document.getElementById('titlebar');
  if(!bar || typeof VSACT === 'undefined' || !VSACT.windowPos) return;

  let dragging = false;
  let origin = null;     // { wx, wy, mx, my }
  let pending = false;   // 上一个移动请求还没返回就不发新的

  bar.addEventListener('mousedown', (e) => {
    // 标题栏上的按钮不参与拖动
    if(e.target.closest('.win-btns')) return;
    if(e.button !== 0) return;
    // **落在边缘热区里就交给缩放，不要拖动窗口。**
    // 标题栏从 y=0 开始，和顶边缩放热区重叠；两个 mousedown 都响应的话，
    // 拖动每帧调 windowMove、缩放每帧调 windowResize，互相打架 ——
    // 表现为拖顶边时又闪又乱画、窗口还会跟着跑（踩过，只有顶边会，
    // 因为左右下三边不在标题栏里）。
    if(typeof inResizeZone === 'function' && inResizeZone(e)) return;
    VSACT.windowPos().then(r => {
      if(!r || !r.ok) return;
      origin = { wx: r.x, wy: r.y, mx: e.screenX, my: e.screenY };
      dragging = true;
    });
    e.preventDefault();
  });

  window.addEventListener('mousemove', (e) => {
    if(!dragging || !origin || pending) return;
    pending = true;
    VSACT.windowMove(
      origin.wx + (e.screenX - origin.mx),
      origin.wy + (e.screenY - origin.my)
    ).then(() => { pending = false; });
  });

  window.addEventListener('mouseup', () => {
    dragging = false;
    origin = null;
  });

  // 鼠标拖出窗口再松开时 mouseup 收不到，用 blur 兜底
  window.addEventListener('blur', () => {
    dragging = false;
    origin = null;
  });
}

/* ============================================================
   拖窗口边缘调大小
   ============================================================
   为什么不交给系统：无边框窗口要靠 WS_THICKFRAME 才有边缘热区，而它会
   给窗口留一圈非客户区（深灰色带），而且我们接管 WM_NCCALCSIZE 之后
   那圈热区的命中测试也到不了顶层窗口（WebView2 子窗口替整个客户区
   应答）。所以热区只能画在页面里。

   做法和标题栏拖动一致：按下时取一次窗口矩形当基准，
   之后按鼠标屏幕位移增量算新矩形。用屏幕坐标算位移、不每帧问窗口
   在哪 —— 后者会把上一帧的延迟叠进来，越拖越飘。

   热区宽度 6px：够抓，又不至于让人想点边缘的按钮时误触。
*/
const RESIZE_EDGE = 6;

/* 鼠标在窗口内的位置对应哪条边。角落同时命中两条 → 组合成 'nw' 之类。
   模块级：标题栏拖动也要用它来避让（见 bindTitlebarDrag）。 */
function edgeAt(e){
  const W = window.innerWidth, H = window.innerHeight;
  let v = '', h = '';
  if(e.clientY <= RESIZE_EDGE) v = 'n';
  else if(e.clientY >= H - RESIZE_EDGE) v = 's';
  if(e.clientX <= RESIZE_EDGE) h = 'w';
  else if(e.clientX >= W - RESIZE_EDGE) h = 'e';
  return v + h;
}

/* 这个位置是不是落在缩放热区里 */
function inResizeZone(e){
  return !!edgeAt(e);
}

function bindEdgeResize(){
  if(typeof VSACT === 'undefined' || !VSACT.windowRect) return;

  let mode = null;      // 'n' | 's' | 'e' | 'w' | 组合，如 'nw'
  let base = null;      // { x, y, w, h, mx, my }
  let latest = null;    // 本帧要用的最新鼠标位置
  let rafId = 0;        // 待执行的帧回调
  let lastSent = '';    // 上次发出去的矩形，用来跳过无变化的帧

  const CURSORS = {
    n: 'ns-resize', s: 'ns-resize', e: 'ew-resize', w: 'ew-resize',
    nw: 'nwse-resize', se: 'nwse-resize',
    ne: 'nesw-resize', sw: 'nesw-resize'
  };

  /* 只在没按住的时候改光标（拖动中改会闪） */
  window.addEventListener('mousemove', (e) => {
    if(mode) return;
    const edge = edgeAt(e);
    document.body.style.cursor = CURSORS[edge] || '';
  }, true);

  window.addEventListener('mousedown', (e) => {
    if(e.button !== 0) return;
    const edge = edgeAt(e);
    if(!edge) return;
    // 标题栏上的按钮优先
    if(e.target.closest('.win-btns')) return;
    VSACT.windowRect().then(r => {
      if(!r || !r.ok) return;
      base = { x: r.x, y: r.y, w: r.w, h: r.h,
               mx: e.screenX, my: e.screenY };
      lastSent = '';
      mode = edge;
    });
    e.preventDefault();
  }, true);

  /* 一帧只发一次 SetWindowPos，并且**等上一次返回再发下一次**。
     两个约束缺一不可：
       - 只做 rAF：IPC 异步，连续几帧的请求会堆在管道里，窗口按乱序
         落地，看起来就是闪 + 抖。
       - 只做「等返回」：IPC 一快就退化成每个 mousemove 都发一次。
     合起来：攒到下一帧取最新坐标，上一次没回来就先压着，回来立刻补发。
     拖顶边时 y 和 h 同时变，最容易暴露这个乱序问题（用户只报顶边闪）。 */
  let inFlight = false;
  let queued = false;

  function flush(){
    rafId = 0;
    if(!mode || !base || !latest) return;
    if(inFlight){ queued = true; return; }

    const dx = latest.sx - base.mx;
    const dy = latest.sy - base.my;

    let x = base.x, y = base.y, w = base.w, h = base.h;
    if(mode.indexOf('e') >= 0) w = base.w + dx;
    if(mode.indexOf('s') >= 0) h = base.h + dy;
    if(mode.indexOf('w') >= 0) { w = base.w - dx; x = base.x + dx; }
    if(mode.indexOf('n') >= 0) { h = base.h - dy; y = base.y + dy; }

    const sig = x + ',' + y + ',' + w + ',' + h;
    if(sig === lastSent) return;     // 这一帧没动，不打扰窗口
    lastSent = sig;

    inFlight = true;
    queued = false;
    VSACT.windowResize(x, y, w, h, mode).then(() => {
      inFlight = false;
      // 拖动中被压住的最后一帧，回来立刻补上
      if(queued && mode && !rafId) rafId = requestAnimationFrame(flush);
    });
  }

  window.addEventListener('mousemove', (e) => {
    if(!mode || !base) return;
    latest = { sx: e.screenX, sy: e.screenY };
    if(!rafId) rafId = requestAnimationFrame(flush);
  }, true);

  function end(){
    if(rafId){ cancelAnimationFrame(rafId); rafId = 0; }
    mode = null;
    base = null;
    latest = null;
    lastSent = '';
    queued = false;      // inFlight 不重置：那个请求还在路上，回来会自己清
    document.body.style.cursor = '';
  }
  window.addEventListener('mouseup', end, true);
  window.addEventListener('blur', end);
}


function testNotify(kind){
  const key = 'web.notify.' + kind;
  const label = typeof t === 'function' ? t(key) : kind;
  const body = typeof t === 'function'
    ? t('web.notify.demo', { kind: label })
    : ('这是一条' + label + '通知');
  if (typeof notify === 'function') notify(body, kind);
}

/* 设置项写回后端。语言要重启，其余立即生效。 */
function applySetting(key, value, label){
  if(typeof VSACT === 'undefined' || typeof window.pywebview === 'undefined') return;
  VSACT.saveSetting(key, value).then(res=>{
    if(!res || !res.ok){
      notify(typeof t === 'function' ? t('web.setting.not_saved') : '设置未保存', 'err');
      return;
    }
    /* 写回 bridge 那份设置快照。
       切语言时 applyLanguage 会拿快照重跑 applySettingsToUi，不同步的话
       切一次语言就把这边刚改的值回退成启动时那份（用户 2026-12-10 报的
       "变回启动时的模式"就是这个）。用 res.value 而不是 value ——
       后端会做校验和归一化，存的可能不是原样传过去的值。 */
    if(typeof window.vsPatchCfg === 'function'){
      var patch = {};
      patch[key] = (res.value !== undefined ? res.value : value);
      window.vsPatchCfg(patch);
    }
    // 语言：整份词表重新取一次，当场换文字，不需要重启。
    // 提示语要用**切换后的语言**写，不能用切换前那句。
    if(key === 'language'){
      if(typeof loadStrings === 'function'){
        loadStrings(value).then(()=>{
          notify(typeof t === 'function' ? t('web.setting.language_switched') : '已切换语言', 'ok');
        });
      }
      return;
    }
    // 执行中改性能：当前文件不受影响，从下一个文件起才生效
    var busy = typeof DATA !== 'undefined' && DATA.some(p => p.running);
    if(busy && PERF_KEYS.indexOf(key) >= 0){
      notify(typeof t === 'function' ? t('web.setting.takes_effect_next') : '设置已保存，从下一个文件生效', 'ok');
      return;
    }
    notify(typeof t === 'function' ? t('web.setting.saved') : '设置已保存', 'ok');
  });
}

/* 后端设置值 → 下拉框显示。返回值用于初始化。 */
function applySettingsToUi(cfg){
  if(!cfg) return;
  document.querySelectorAll('[data-select][data-key]').forEach(sel=>{
    const key = sel.dataset.key;
    if(!(key in cfg)) return;
    const want = String(cfg[key]);
    const opt = sel.querySelector(`.opt[data-value="${want}"]`);
    if(!opt) return;
    sel.querySelectorAll('.opt').forEach(o=>o.classList.remove('active'));
    opt.classList.add('active');
    sel.querySelector('.select-box span').textContent = opt.textContent;
  });

  // 分段控件（性能优先级）跟着走
  document.querySelectorAll('[data-seg][data-key]').forEach(seg=>{
    const key = seg.dataset.key;
    if(!(key in cfg)) return;
    const want = String(cfg[key]);
    seg.querySelectorAll('button').forEach(b=>{
      b.classList.toggle('active', b.dataset.value === want);
    });
  });

  // 通知堆叠上限跟着走：新值立刻生效，不用等重开
  if(cfg.notify_max !== undefined && typeof window.notifySetMax === 'function'){
    window.notifySetMax(cfg.notify_max);
  }

  // 「关机确认提示」开关。它的状态存在 LAST_CFG 里，
  // 由 bridge 侧的 syncShutdownConfirmSwitch 读，这里只负责触发一次
  if(typeof window.syncShutdownConfirmSwitch === 'function'){
    window.syncShutdownConfirmSwitch();
  }

  // 启动区的两个开关。autostart 的值来自后端检查快捷方式是否真的存在，
  // 用户自己删掉快捷方式后这里会自动回到"关"。
  const autoEl = document.getElementById('opt-autostart');
  if(autoEl && cfg.autostart !== undefined) autoEl.checked = !!cfg.autostart;
  const resumeEl = document.getElementById('opt-resume');
  if(resumeEl && cfg.resume_on_start !== undefined){
    resumeEl.checked = !!cfg.resume_on_start;
  }

  // 外观：主题模式 + 两个自定义色
  if(window.VSAppearance && window.VSAppearance.apply){
    window.VSAppearance.apply(cfg);
  }

  // 调试工具：整块的显示/隐藏（config.DEBUG_TOOLS 控制）
  applyDebugToolsUI(cfg);

  // 数据清理的条数
  const counts = cfg.data_counts || {};
  const rows = document.querySelectorAll('#sec-clean .check-row');
  rows.forEach(row=>{
    const nameEl = row.querySelector('.meta');
    const cntEl = row.querySelector('.count');
    if(!nameEl || !cntEl) return;
    const kind = kindOfEl(nameEl);
    if(!kind) return;
    const n = counts[kind] || 0;
    cntEl.textContent = n ? t('web.settings.data.count', { n })
                           : t('web.settings.data.zero');
    const cb = row.querySelector('.cb');
    if(cb){
      cb.disabled = n === 0;
      // 0 条的行不该还能勾选
      if(n === 0) { cb.checked = false; row.style.opacity = '.5'; }
    }
  });
  cleanCount();
}

document.addEventListener('click', closeAllSelect);

/* ============================================================
   分段按钮 / 色板 / 清理计数
   ============================================================ */
/* 通用分段控件。
   带 data-key 的（性能优先级）要写回后端；不带的（质量档位那种）
   由 bridge.js 各自绑定，这里只管高亮 —— 所以先判断有没有 key，
   有才调 applySetting，避免同一项被写两次。 */
document.querySelectorAll('[data-seg]:not(.disabled-row)').forEach(seg=>{
  seg.querySelectorAll('button').forEach(b=>{
    b.addEventListener('click',()=>{
      seg.querySelectorAll('button').forEach(x=>x.classList.remove('active'));
      b.classList.add('active');
      const key = seg.dataset.key;
      // 规则页的分段（quality / encoder）自带值，交给 bridge 处理
      if(!key || seg.id === 'seg-quality' || seg.id === 'seg-encoder') return;
      if(typeof applySetting === 'function'){
        applySetting(key, b.dataset.value, b.textContent.trim());
      }
    });
  });
});
function pickSwatch(el){
  el.parentElement.querySelectorAll('.swatch').forEach(s=>s.classList.remove('active'));
  el.classList.add('active');
}
function cleanCount(){
  const boxes = Array.from(document.querySelectorAll('#sec-clean .cb'));
  const n = boxes.filter(b=>b.checked).length;
  document.getElementById('clean-tip').textContent = n===0
    ? t('web.settings.data.selected_none')
    : t('web.settings.data.selected_n', { n });
  // 未勾选任何类型时按钮不可点，避免误触；
  // 勾选变化时退出确认态（选的已经不是刚确认的那批了）
  if(typeof cancelClean === 'function' && _cleanArmed) cancelClean();
  if(typeof renderCleanButtons === 'function') renderCleanButtons();
}

/* ============================================================
   调试工具 —— 默认隐藏，隐藏手势解锁
   —— 用户 2026-12-13 定的方案：
      · 启动时一定隐藏，**状态不持久化**（解锁只存在于本次会话）
      · 解锁手势：侧栏 Logo 连点 5 次，然后小键盘依次按 1 3 5 7 9 0，
        **顺序必须对，且整串要在 10 秒内完成**
      · 只在成功时给一次通用绿色提示，不暴露"调试工具已开启"这种字眼
      · 界面上不提示怎么开，用户文档里也不写
   前端只是显隐控制，后端还有一道 debugtools.enabled() 守卫。
   ============================================================ */

/* 解锁状态。故意是模块级变量而不是 localStorage ——
   重启就必须重新解锁（用户明确要求"启动时一定是隐藏的"）。 */
let DEBUG_UNLOCKED = false;

/* 手势参数。改这两个数就是改解锁方式。 */
const _UNLOCK_CLICKS = 5;
const _UNLOCK_KEYS = ['1', '3', '5', '7', '9', '0'];   // 小键盘
const _UNLOCK_WINDOW_MS = 10000;                        // 十秒内完成全部

/* 进度。起点记时间戳，超时即作废重来。 */
let _unlockClicks = 0;
let _unlockKeyIdx = 0;
let _unlockStartedAt = 0;

function _unlockReset(){
  _unlockClicks = 0;
  _unlockKeyIdx = 0;
  _unlockStartedAt = 0;
}

function _unlockTick(){
  /* 统一判超时：点击和按键共用同一个时间窗，从第一次点击算起。 */
  if(!_unlockStartedAt) return true;
  if(Date.now() - _unlockStartedAt > _UNLOCK_WINDOW_MS){
    _unlockReset();
    return false;
  }
  return true;
}

function _unlockDone(){
  DEBUG_UNLOCKED = true;
  _unlockReset();
  /* 这里**不能读 LAST_CFG** —— 它是 bridge.js 闭包里的私有变量，
     app.js 访问不到。原来写 `LAST_CFG || {}` 会抛
     ReferenceError: LAST_CFG is not defined，函数在这一行就崩了，
     下面的 notify 永远执行不到（2026-12-13 用户实测：能解锁但没提示）。
     能走到这里说明后端许可位本来就是 true，直接给一个等价的 cfg 即可。 */
  applyDebugToolsUI({ debug_tools: true });
  /* 提示用一句最无害的话。用户 2026-12-13 定：任何语言都显示 helloworld，
     不含任何暗示 —— 别人瞥到屏幕也看不出发生了什么。 */
  if(typeof notify === 'function') notify('helloworld', 'ok');
}

/* 解锁前的前置状态校验。
   用户 2026-12-13 定的方案：必须**处在这一屏**才能开始手势 ——
     ① 当前在「应用设置」页
     ② 内边栏选中的是「外观」
     ③ 主题模式是「浅色」
   三条同时满足才算"位置对了"。加这一层的用意是把手势埋得更深：
   即使有人无意中连点到 Logo，也不在当前这一屏，什么都不会发生。 */
function _unlockPreconditionMet(){
  /* ① 当前激活的是设置页 */
  const view = document.getElementById('view-settings');
  if(!view || !view.classList.contains('active')) return false;

  /* ② 内边栏选中「外观」。用 active 类判断，不写死索引 ——
     以后内边栏增删项也不会错位。 */
  const nav = document.querySelector('#set-nav .n-item.active');
  if(!nav || nav.dataset.sec !== 'sec-appearance') return false;

  /* ③ 主题模式是浅色。以分段控件的 active 按钮为准（那就是用户看到的）。 */
  const seg = document.getElementById('seg-theme');
  if(!seg) return false;
  const cur = seg.querySelector('button.active');
  if(!cur || cur.dataset.themeChoice !== 'light') return false;

  return true;
}

/* Logo 点击：连点 5 次开启按键阶段 */
function debugLogoClick(){
  if(DEBUG_UNLOCKED) return;
  /* 前置状态不对就**整串作废**重新计。不提示、不留痕 ——
     用户不该察觉这里有个手势入口。 */
  if(!_unlockPreconditionMet()){ _unlockReset(); return; }
  if(!_unlockTick()) return;            // 超时了，这次当作新起点
  if(!_unlockStartedAt) _unlockStartedAt = Date.now();
  _unlockClicks += 1;
  if(_unlockClicks >= _UNLOCK_CLICKS) _unlockClicks = _UNLOCK_CLICKS;
}

/* 全局键盘：小键盘依次 1 3 5 7 9 0
   必须是**小键盘**（Numpad1..0），主键盘上排数字不算 —— 避免误触。 */
function debugUnlockKey(e){
  if(DEBUG_UNLOCKED) return;
  /* 第一段（连点）还没完成时不收键，收了也不算 */
  if(_unlockClicks < _UNLOCK_CLICKS) return;
  if(!_unlockStartedAt) return;
  /* 按键阶段也要校验前置状态：用户可能在点了 5 下之后切走了页面，
     那种情况下剩下的按键不作数，整串作废。 */
  if(!_unlockPreconditionMet()){ _unlockReset(); return; }
  if(!_unlockTick()){                   // 判超时，顺便重置
    _unlockClicks = 0;
    return;
  }

  /* 只认小键盘的数字键。e.code 形如 Numpad1 / Numpad0 */
  const code = String(e.code || '');
  const isNumpad = /^Numpad[0-9]$/.test(code);
  if(!isNumpad){
    /* 主键盘按了数字：不作数，也不打断（更宽容一点） */
    return;
  }
  const digit = code.slice(-1);

  if(digit === _UNLOCK_KEYS[_unlockKeyIdx]){
    _unlockKeyIdx += 1;
    if(_unlockKeyIdx >= _UNLOCK_KEYS.length) _unlockDone();
  } else {
    /* 按错了：整串重来（连点也要重来，因为这是"一串"操作） */
    _unlockReset();
  }
}

function debugInstallUnlock(){
  const ico = document.querySelector('.side-brand .brand-ico');
  if(ico && !ico._unlockBound){
    ico._unlockBound = true;
    ico.style.cursor = 'default';        // 别用 pointer，否则像可点按钮
    ico.addEventListener('click', debugLogoClick);
  }
  if(!window._unlockKeyBound){
    window._unlockKeyBound = true;
    window.addEventListener('keydown', debugUnlockKey);
  }
}

/* ============================================================
   基础反调试：拦 F12 与右键菜单

   后端已经用 WebView2 的环境变量关掉了开发者工具（见 web_app.py 的
   _harden_webview2），这里再拦一道，防环境变量在某些 WebView2 版本上
   不生效。

   **这是提高门槛，不是安全边界** —— 有管理员权限的人照样能附调试器。
   别把敏感逻辑放前端，比什么都管用。
   ============================================================ */
function hardenDevtools(){
  if(window._devtoolsHardened) return;
  window._devtoolsHardened = true;

  window.addEventListener('keydown', function(e){
    /* F12 */
    if(e.key === 'F12' || e.keyCode === 123){
      e.preventDefault();
      e.stopPropagation();
      return false;
    }
    /* Ctrl+Shift+I / J / C（检查器、控制台、元素选择） */
    if((e.ctrlKey || e.metaKey) && e.shiftKey){
      const k = String(e.key || '').toLowerCase();
      if(k === 'i' || k === 'j' || k === 'c'){
        e.preventDefault();
        e.stopPropagation();
        return false;
      }
    }
    /* Ctrl+U 查看源码 */
    if((e.ctrlKey || e.metaKey) && String(e.key || '').toLowerCase() === 'u'){
      e.preventDefault();
      return false;
    }
  }, true);

  /* 右键菜单：拦截浏览器默认菜单（含"检查"一项）。
     注意只拦 document 级别，输入框的编辑菜单要留着 —— 用户要复制粘贴。 */
  document.addEventListener('contextmenu', function(e){
    const tag = (e.target && e.target.tagName || '').toLowerCase();
    if(tag === 'input' || tag === 'textarea') return;
    e.preventDefault();
    return false;
  });
}

hardenDevtools();

function applyDebugToolsUI(cfg){
  /* 两道条件同时成立才显示：后端开着（config）且本次会话已解锁 */
  const allowed = !!(cfg && cfg.debug_tools);
  const on = allowed && DEBUG_UNLOCKED;
  const nav = document.getElementById('nav-debug');
  const sec = document.getElementById('sec-debug');
  if(nav) nav.style.display = on ? '' : 'none';
  if(sec) sec.style.display = on ? '' : 'none';
  if(on){
    refreshDebugStatus();
    debugTapRefresh();
  } else if(window.VSDebugTap){
    /* 调试工具整块关掉时，通道也必须停 —— 否则界面看不见开关，
       采集还在后台跑，用户完全不知情。 */
    window.VSDebugTap.apply({channel:false, allow_eval:false, kinds:{}});
  }
  /* 解锁监听**无条件挂上**，不看 allowed。
     原来写成 `if(allowed) debugInstallUnlock()`，依赖 applyDebugToolsUI
     被调用过 —— 而它只在设置数据回来后才会跑一次。启动路径稍有不同
     （比如进软件时没停在设置页）就永远不绑，Logo 点了毫无反应
     （2026-12-13 实测 logo._unlockBound 为 undefined）。
     绑定本身极轻（两个监听 + 一个标记），无条件挂最稳。 */
  debugInstallUnlock();
}

function refreshDebugStatus(){
  if(typeof VSACT === 'undefined' || !VSACT.debugInfo) return;
  VSACT.debugInfo().then(r=>{
    const el = document.getElementById('debug-status');
    if(!el) return;
    if(!r || !r.enabled){ el.textContent = ''; return; }
    // 三处都要报：只看文件夹任务会让人以为队列/报告没造成功
    const jobs = r.count || 0, queue = r.queue || 0, batches = r.batches || 0;
    const total = jobs + queue + batches;
    el.textContent = total
      ? ('已造 ' + jobs + ' 个路径 · ' + queue + ' 条队列 · '
         + batches + ' 份报告')
      : '当前没有假数据';
    const btn = document.getElementById('btn-debug-clear');
    if(btn) btn.disabled = !total;
  });
}

function debugMake(){
  if(typeof VSACT === 'undefined' || !VSACT.debugMakeReport) return;
  VSACT.debugMakeReport().then(r=>{
    if(r && r.ok){
      notify('已生成 ' + r.count + ' 条假报告，去「处理报告」看看', 'ok');
      refreshDebugStatus();
    } else {
      notify((r && r.message) || '生成失败', 'err');
    }
  });
}

function debugClear(){
  if(typeof VSACT === 'undefined' || !VSACT.debugClearReport) return;
  VSACT.debugClearReport().then(r=>{
    if(r && r.ok){
      const n = r.count || 0;
      notify(n ? ('已清除假数据（' + n + ' 个路径及其队列与报告）')
               : '没有假数据可清', 'ok');
      refreshDebugStatus();
      // 列表由状态轮询自动重画，这里不用手动刷
    } else {
      notify((r && r.message) || '清除失败', 'err');
    }
  });
}

/* ============================================================
   调试通道（文件轮询，见 vidslim/debugtap.py / web/debugtap.js）

   界面上只有开关，真正采集在 debugtap.js 里。这里负责：
     · 把通道配置读出来刷到界面
     · 用户勾选后写回后端并立即让前端生效
     · 总开关关着时把勾选项整块置灰（避免"看着能勾但不起作用"）
   ============================================================ */
function debugTapApply(cfg){
  if(!cfg) return;
  const ch = document.getElementById('tap-channel');
  const ev = document.getElementById('tap-eval');
  const kinds = document.getElementById('tap-kinds');
  if(ch) ch.checked = !!cfg.channel;
  if(ev) ev.checked = !!cfg.allow_eval;

  // 总开关关着时，勾选项不可操作 —— 否则用户勾了半天没效果
  if(kinds){
    kinds.style.opacity = cfg.channel ? '1' : '.4';
    kinds.style.pointerEvents = cfg.channel ? '' : 'none';
  }
  document.querySelectorAll('[data-tap-kind]').forEach(box=>{
    const k = box.dataset.tapKind;
    box.checked = !!(cfg.kinds && cfg.kinds[k]);
  });

  const cs = document.getElementById('tap-channel-state');
  if(cs) cs.textContent = cfg.channel ? '已开启' : '已关闭';
  const es = document.getElementById('tap-eval-state');
  if(es) es.textContent = cfg.allow_eval ? '可执行' : '只读';

  // 让前端模块立刻按新配置工作
  if(window.VSDebugTap) window.VSDebugTap.apply(cfg);
  debugTapStats(cfg.stats);
}

function debugTapStats(st){
  const el = document.getElementById('tap-stats');
  if(!el) return;
  if(!st || !st.events){
    el.textContent = '未采集';
    return;
  }
  const kb = (st.bytes / 1024).toFixed(1);
  el.textContent = st.events + ' 条 · ' + kb + ' KB'
    + (st.last ? ' · 最近 ' + st.last : '');
}

function debugTapRefresh(){
  if(typeof VSACT === 'undefined' || !VSACT.debugTapState) return;
  VSACT.debugTapState().then(r=>{
    if(r && r.ok) debugTapApply(r);
  });
}

/* 当前界面上勾出来的完整配置。后端要全量覆盖写 */
function _tapCfgFromUi(){
  const kinds = {};
  document.querySelectorAll('[data-tap-kind]').forEach(box=>{
    kinds[box.dataset.tapKind] = !!box.checked;
  });
  const ch = document.getElementById('tap-channel');
  const ev = document.getElementById('tap-eval');
  return {
    channel: !!(ch && ch.checked),
    allow_eval: !!(ev && ev.checked),
    kinds: kinds
  };
}

function _tapSave(){
  if(typeof VSACT === 'undefined' || !VSACT.debugTapSet) return;
  VSACT.debugTapSet(_tapCfgFromUi()).then(r=>{
    if(r && r.ok){
      debugTapApply(r);
    } else {
      notify((r && r.message) || '保存失败', 'err');
      debugTapRefresh();
    }
  });
}

function debugTapToggle(field, val){
  _tapSave();
  // 关总开关时顺手把远程指令也关掉 —— 通道都断了，执行权没有意义
  if(field === 'channel' && !val){
    const ev = document.getElementById('tap-eval');
    if(ev && ev.checked){
      ev.checked = false;
      _tapSave();
    }
  }
}

function debugTapToggleKind(kind, val){
  _tapSave();
}

function debugTapClear(){
  if(typeof VSACT === 'undefined' || !VSACT.debugTapClear) return;
  VSACT.debugTapClear().then(r=>{
    if(r && r.ok){
      notify('采集数据已清空', 'ok');
      debugTapStats(r.stats);
    } else {
      notify((r && r.message) || '清理失败', 'err');
    }
  });
}

/* 清理按钮：原型阶段只做样子，不真删数据 */
/* 清理所选数据：两段式确认，与任务队列的移除按钮同款。
   第一次点「清理所选数据」→ 按钮变成 √ / × 两个；
   √（红色）= 真的清，× = 放弃。
   不可逆操作必须有这道关（用户 2026-12-14 要求）。 */
var _cleanArmed = false;
var _cleanArmedWidth = 0;

function cleanPicked(){
  const rows = Array.from(document.querySelectorAll('#sec-clean .check-row'));
  const picked = [];
  rows.forEach(row=>{
    const cb = row.querySelector('.cb');
    if(!cb || !cb.checked) return;
    const kind = kindOfEl(row.querySelector('.meta'));
    if(kind) picked.push({kind, row, cb});
  });
  return picked;
}

function renderCleanButtons(){
  const slot = document.getElementById('clean-slot');
  if(!slot) return;
  const picked = cleanPicked();
  const enabled = picked.length > 0;
  if(!_cleanArmed){
    // 常态：一枚「清理所选数据」。未勾选时禁用
    slot.classList.remove('armed');
    slot.style.width = '';
    slot.innerHTML =
      '<button class="btn danger-soft" id="btn-clean" onclick="armClean()"' +
      (enabled ? '' : ' disabled') + '>' +
      '<span data-i18n="web.settings.clean.go">' + escapeHtml(t('web.settings.clean.go')) +
      '</span></button>';
    return;
  }
  // 确认态：两个方形图标按钮 —— × 放弃 / √ 确认清理（红）。
  // 总宽与常态的「清理所选数据」一致（宽度在进入确认态时量好写死，
  // 否则按钮变窄会让右边整排往左跳）。
  const w = _cleanArmedWidth || slot.offsetWidth;
  slot.classList.add('armed');
  slot.style.width = w ? w + 'px' : '';
  slot.innerHTML =
    '<button class="del-btn cl-yes" onclick="confirmClean()" title="' +
    escapeHtml(t('settings.data.confirm_title')) + '">' +
    '<svg viewBox="0 0 16 16" aria-hidden="true">' +
    '<path d="M3.1 8.4 L6.3 11.5 L12.9 4.4" fill="none" ' +
    'stroke="currentColor" stroke-width="2.4" stroke-linecap="round" ' +
    'stroke-linejoin="round"/></svg></button>' +
    '<button class="del-btn cl-no" onclick="cancelClean()" title="' +
    escapeHtml(t('btn.cancel')) + '">' +
    '<svg viewBox="0 0 16 16" aria-hidden="true">' +
    '<path d="M4.1 4.1 L11.9 11.9 M11.9 4.1 L4.1 11.9" fill="none" ' +
    'stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/></svg></button>';
}

/* 进入确认态 */
function armClean(){
  if(!cleanPicked().length) return;
  // 量下常态按钮的宽度，确认态要维持同样总宽（否则右边按钮会跳位）
  const slot = document.getElementById('clean-slot');
  if(slot) _cleanArmedWidth = slot.offsetWidth;
  _cleanArmed = true;
  renderCleanButtons();
  // 5 秒没操作自动收回，防止一直挂着被误点（和移除按钮一致）
  clearTimeout(window._cleanArmTimer);
  window._cleanArmTimer = setTimeout(function(){
    if(_cleanArmed){ cancelClean(); }
  }, 5000);
}

/* 放弃确认 */
function cancelClean(){
  _cleanArmed = false;
  clearTimeout(window._cleanArmTimer);
  const slot = document.getElementById('clean-slot');
  if(slot) slot.style.width = '';
  renderCleanButtons();
}

/* 真的清理 */
function confirmClean(){
  if(!_cleanArmed) return;
  _cleanArmed = false;
  clearTimeout(window._cleanArmTimer);
  const picked = cleanPicked();
  if(!picked.length) return ;


  const kinds = picked.map(x=>x.kind);
  const hasBackend = typeof VSACT !== 'undefined' && typeof window.pywebview !== 'undefined';

  const done = (msg)=>{
    picked.forEach(x=>{ x.cb.checked = false; });
    document.getElementById('clean-tip').textContent = msg;
    renderCleanButtons();
  };

  if(!hasBackend){
    done(t('web.settings.data.cleared_n', { n: picked.length, total: 0 }));
    return;
  }
  // 后端清理完会刷新计数，这里只更新提示
  VSACT.clearData(kinds).then(res=>{
    if(res && res.ok){
      const total = Object.values(res.cleared || {}).reduce((a,b)=>a+b, 0);
      done(t('web.settings.data.cleared_n', { n: picked.length, total }));
      setTimeout(refreshSettings, 300);
    } else {
      toast(t('web.settings.data.clear_failed'));
      renderCleanButtons();
    }
  });
}

/* 打开日志文件夹：与「关于」页那个按钮走同一个后端方法。
   五类数据都在这个目录下（缓存与进度也在），所以打开一次能看全。 */
function openLogsFolder(){
  if(typeof VSACT === 'undefined' || typeof window.pywebview === 'undefined') return;
  VSACT.openLogs();
}

/* 重新拉一份设置（清理后计数会变） */
function refreshSettings(){
  if(typeof VSACT === 'undefined' || typeof window.pywebview === 'undefined') return;
  VSACT.loadSettings().then(cfg=>{
    if(cfg) applySettingsToUi(cfg);
  });
}

/* ============================================================
   右键菜单
   ============================================================ */
let ctxPath = null;
function showCtx(e, id){
  e.preventDefault();
  ctxPath = id;
  const menu = document.getElementById('ctx-menu');
  menu.style.display = 'block';
  const x = Math.min(e.clientX, innerWidth-220), y = Math.min(e.clientY-360);
  menu.style.left = x+'px'; menu.style.top = Math.max(8,y)+'px';
  return false;
}
function hideCtx(){ document.getElementById('ctx-menu').style.display = 'none'; }
document.addEventListener('click', hideCtx);
document.addEventListener('scroll', hideCtx, true);

/* 移除路径：有后端时走后端（后端会落盘 state.json），否则只改本地 */
function removePath(){
  const target = DATA.find(p=>p.id===ctxPath);
  if(!target) return;
  const path = target.path;

  if(typeof VSACT !== 'undefined' && typeof window.pywebview !== 'undefined'){
    VSACT.removeFolder(path);
    return;   // 后端删完会推新快照，renderTable 由快照触发
  }
  const i = DATA.findIndex(p=>p.id===ctxPath);
  if(i>=0) DATA.splice(i,1);
  renderTable();
}

/* ============================================================
   工具
   ============================================================ */
function escapeHtml(s){
  return String(s).replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

/* ============================================================
   子行排序规则（只排展开内容，路径行本身不动）
   —— 只区分「可处理 / 跳过」两档，再各自按体积从大到小。
      处理状态（已完成 / 失败 / 处理中）不参与排序判断。
   ============================================================ */
function parseMB(text){
  const m = /^([\d.]+)\s*(GB|MB|KB)/i.exec(String(text||''));
  if(!m) return 0;
  const v = parseFloat(m[1]);
  const unit = m[2].toUpperCase();
  return unit === 'GB' ? v*1024 : unit === 'KB' ? v/1024 : v;
}

function sortFiles(files){
  // 先按档位（可处理=0，跳过=1），同档内按体积降序
  return files.slice().sort((a, b) => {
    const rankA = a.state === 'skip' ? 1 : 0;
    const rankB = b.state === 'skip' ? 1 : 0;
    if(rankA !== rankB) return rankA - rankB;
    return parseMB(b.size) - parseMB(a.size);
  });
}

/* 统计条用：把 "5:19" 累加成 "18:42"，把 "653.5 MB" 累加成 "1403.7 MB" */
function sumDuration(list){
  const sec = list.reduce((a,p)=>{
    const m = /^(\d+):(\d+)$/.exec(p.duration||'');
    return a + (m ? (+m[1])*60 + (+m[2]) : 0);
  }, 0);
  const mm = Math.floor(sec/60), ss = sec%60;
  return `${mm}:${String(ss).padStart(2,'0')}`;
}
function sumSize(list){
  const mb = list.reduce((a,p)=>{
    const m = /^([\d.]+)\s*(GB|MB)/i.exec(p.size||'');
    if(!m) return a;
    const v = parseFloat(m[1]);
    return a + (/gb/i.test(m[2]) ? v*1024 : v);
  }, 0);
  // 10 GB 以上才换算单位：1403.7 MB 写成 1.4 GB 会丢精度，看不出真实量级
  return mb >= 10240 ? `${(mb/1024).toFixed(1)} GB` : `${mb.toFixed(1)} MB`;
}

/* ============================================================
   启动
   ============================================================ */
bindStaticSelects();

/* 「完成后关机」旁边那个 ⓘ 在 label 里（排版需要），但点它不该切换开关。
   在捕获阶段拦下点击，别让它走到 label 的默认行为。 */
document.addEventListener('click', function (e) {
  if (!e.target.closest) return;
  if (e.target.closest('.shutdown-ctl .info-dot')) {
    e.preventDefault();
    e.stopPropagation();
  }
}, true);
/* 标题栏拖动要等 VSACT 就绪。bridge.js 在 app.js 之后加载，
   这里直接调会被"VSACT 未定义"的守卫挡掉（踩过），
   所以挂到 pywebviewready 上。 */
function tryBindDrag(){
  if(typeof VSACT !== 'undefined' && VSACT.windowPos){
    bindTitlebarDrag();
    bindEdgeResize();
    return true;
  }
  return false;
}
if(!tryBindDrag()){
  window.addEventListener('pywebviewready', tryBindDrag);
  window.addEventListener('load', tryBindDrag);
}
/* 初始化块。**每条都单独 try** —— 一行报错不该把后面全部带停。
   2026-12-13 的教训：renderRules() 是个已删除的残留调用，它抛
   ReferenceError 后 initSetScrollWatch 再也没执行过，
   滚动联动整整两轮都没生效，而界面上完全看不出异常。 */
function _initSafe(name, fn){
  try { fn(); }
  catch(e){ if(window.console) console.error('初始化失败 [' + name + ']:', e); }
}
_initSafe('renderTable', renderTable);
_initSafe('renderReportList', renderReportList);
_initSafe('initSetScrollWatch', initSetScrollWatch);
/* 解锁监听要在启动时就挂上，不能等设置数据回来。
   否则"进软件时没停在设置页"这条常见路径下，Logo 点了毫无反应。 */
_initSafe('debugInstallUnlock', function(){
  if(typeof debugInstallUnlock === 'function') debugInstallUnlock();
});

/* 供 bridge.js（IIFE 内）调用 */
window.renderReportData = renderReportData;
window.renderTable = renderTable;

/* ============ 通用确认框 ============
   替代浏览器原生 confirm。原生框的标题是 "127.0.0.1:端口 显示"，
   和软件样式完全脱节，用户明确要求统一。

   返回 Promise<boolean>，用法：
     jsConfirm({ title, body, okText, danger }).then(ok => { if (!ok) return; ... })
   同一时刻只允许一个确认框，重复调用会先关闭上一个。
*/
function jsConfirm(opts) {
  opts = opts || {};
  const mask = document.getElementById('confirm-modal');
  if (!mask) return Promise.resolve(window.confirm(opts.body || opts.title || ''));

  // 上一个还开着就先按"取消"结掉，避免 Promise 永远悬着
  if (_confirmResolve) {
    const r = _confirmResolve;
    _confirmResolve = null;
    r(false);
  }

  const titleEl = document.getElementById('confirm-title');
  const bodyEl = document.getElementById('confirm-body');
  const okBtn = document.getElementById('confirm-ok');
  const cancelBtn = document.getElementById('confirm-cancel');
  const xBtn = document.getElementById('confirm-x');

  titleEl.textContent = opts.title || '';
  bodyEl.textContent = opts.body || '';
  // 不传正文时把正文行隐藏，避免占一块空白
  bodyEl.style.display = opts.body ? '' : 'none';
  okBtn.textContent = opts.okText || t('btn.confirm') || '确定';
  // cancelText 显式给空串 = 只告知、不需要选择，隐藏取消按钮
  const hideCancel = opts.cancelText === '';
  cancelBtn.textContent = hideCancel ? '' : (opts.cancelText || t('btn.cancel') || '取消');
  cancelBtn.style.display = hideCancel ? 'none' : '';

  // 只告知的框：✕ 也不该像"放弃"，统一走确定
  if (xBtn) xBtn.style.display = hideCancel ? 'none' : '';
  mask.classList.toggle('danger', !!opts.danger);

  mask.classList.add('show');

  function done(ok) {
    if (!_confirmResolve) return;
    const r = _confirmResolve;
    _confirmResolve = null;
    mask.classList.remove('show');
    // 焦点还回去，键盘操作不至于丢失位置
    if (opts.returnFocus && typeof opts.returnFocus.focus === 'function') {
      try { opts.returnFocus.focus(); } catch (e) {}
    }
    r(ok);
  }

  okBtn.onclick = function () { done(true); };
  cancelBtn.onclick = function () { done(false); };
  xBtn.onclick = function () { done(false); };
  // 点遮罩空白处 = 取消
  mask.onmousedown = function (e) {
    if (e.target === mask) done(false);
  };

  // 默认焦点给"取消"：破坏性操作不该让回车直接确认
  setTimeout(function () {
    try { (opts.danger ? cancelBtn : okBtn).focus(); } catch (e) {}
  }, 30);

  return new Promise(function (resolve) { _confirmResolve = resolve; });
}

/* 键盘：Esc 取消。
   挂在 window 的捕获阶段：页面里别处可能有 stopPropagation，
   挂在 document 冒泡阶段会被吞掉（踩过：Esc 没反应）。 */
window.addEventListener('keydown', function (e) {
  const mask = document.getElementById('confirm-modal');
  if (!mask || !mask.classList.contains('show')) return;
  if (e.key === 'Escape' || e.key === 'Esc') {
    e.preventDefault();
    e.stopPropagation();
    const x = document.getElementById('confirm-x');
    if (x) x.click();
  }
}, true);

window.jsConfirm = jsConfirm;
