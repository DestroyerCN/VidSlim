/* ============================================================
   后端接入层

   职责：把 Python 推来的快照灌进界面，把界面操作发回 Python。

   为什么要分一层：
   - app.js 原本用写死的 DATA 跑原型，改起来会污染原型的演示能力
   - 这里只需要在快照到达时替换 DATA 并重绘，其余渲染逻辑完全复用

   有没有后端都能跑：
   纯浏览器打开时 window.pywebview 不存在，走假数据预览；
   在 pywebview 里跑时走真实数据。
   ============================================================ */

(function () {
  'use strict';

  // 注意：不能在脚本执行时立刻判断 pywebview 在不在。
  // WebView2 注入 window.pywebview 的时机晚于 DOMContentLoaded，
  // 这里若定死成 false，后面整条链路都会走"纯浏览器"分支（踩过）。
  // 改成：先乐观假设有后端，就绪回调里再按实际情况修正。
  let HAS_BACKEND = false;
  let lastSnap = null;
  // 调试用：自动化测试要确认快照内容
  window.__snapDebug = () => lastSnap;
  window.__hasBackend = false;

  /* ============================================================
     多语言
     ============================================================
     词表由后端整份给（bridge.strings），这里只负责查和套。
     · t(key)        取一条；查不到就返回 key 本身（界面上能一眼看出漏了）
     · t(key, {n:3}) 带占位符替换，占位符写作 {n}
     · applyLanguage 遍历 [data-i18n] 批量换文字，切完立即生效，不用重启
     ============================================================ */
  let STRINGS = {};          // 当前语言的词表（后端已和中文合并过）
  let LANG = 'zh-CN';
  /* 最后一次拿到的设置快照。切语言后要拿它重绘设置页 ——
     否则页面上由 JS 拼出来的内容（条数、推荐标签）停在旧语言。 */
  let LAST_CFG = null;
  /* 默认输出位置的上一层（软件安装目录）。规则没指定目录时用它拼路径显示。 */
  let DEFAULT_OUTPUT_BASE = '';
  /* 当前被正在处理的路径占用的规则 id。占用中整条锁死：
     参数、名字、删除、保存全部禁用。 */
  let BUSY_RULE = '';
  let BUSY_PATH = '';

  /* 数字的单复数。
     英文和日文里 1 和 2 的写法不同（1 entry / 2 entries），
     中文没有这个问题。约定：key 后面加 `_one` 就是"数量为 1"的写法，
     t() 发现 vars.n === 1 且有 `key_one` 就优先用它。
     其它语言不用建 `_one`，查不到自然回退到通用写法。 */
  function t(key, vars) {
    let useKey = key;
    if (vars && Number(vars.n) === 1 && STRINGS[key + '_one'] !== undefined) {
      useKey = key + '_one';
    }
    let v = STRINGS[useKey];
    if (v === undefined && window.ZH_FALLBACK) v = window.ZH_FALLBACK[useKey];
    if (v === undefined) v = STRINGS[key];
    if (v === undefined) return key;
    if (vars) {
      v = String(v).replace(/\{(\w+)\}/g, (m, name) =>
        (vars[name] !== undefined ? String(vars[name]) : m));
    }
    return v;
  }
  window.t = t;

  function lang() { return LANG; }
  window.lang = lang;

  /* 把带 data-i18n 的元素文字换掉。
     属性版：
       data-i18n       → textContent
       data-i18n-ph    → placeholder
       data-i18n-title → title
     值可以是 key，也可以写成 "key|变量1=值1;变量2=值2" 这种带参形式。 */
  /* ============================================================
     并发下拉的「（推荐）」标记

     原来是把 "4【推荐】" 直接写死在 HTML 里 —— 那套值是在作者的
     RTX 4070 Ti 上标定的，贴给 1660 用户会拖慢、贴给 4090 又没吃满。

     现在按后端 `concurrency_suggested`（由显卡型号/算力推算）来标。
     探测不到显卡时**一个都不标** —— 标错比如实不标更糟。
     ============================================================ */
  function markSuggestedConc() {
    const sug = (LAST_CFG && LAST_CFG.concurrency_suggested) || {};
    const maps = [
      ['encode_concurrency', sug.encode],
      ['probe_concurrency', sug.probe],
      ['sample_concurrency', sug.sample],
    ];
    maps.forEach(function (pair) {
      const key = pair[0], want = pair[1];
      const sel = document.querySelector(
        '[data-select][data-key="' + key + '"]');
      if (!sel) return;
      // 每次先清掉旧的标记（语言切换时文案会重绘，不能叠加）
      sel.querySelectorAll('.opt').forEach(function (o) {
        o.removeAttribute('data-suggested');
        // 选项文字可能是"4（推荐）"这种，清回纯数字
        const v = o.dataset.value || '';
        if (o.textContent !== v) o.textContent = v;
      });
      if (want == null) return;
      // 找到对应值的那一项，标上
      const hit = sel.querySelector('.opt[data-value="' + want + '"]');
      if (!hit) return;
      hit.setAttribute('data-suggested', '1');
      hit.textContent = window.t
        ? t('web.settings.recommended', { n: String(want) })
        : String(want);
      // 下拉收起时显示的那一行也要同步（它是单独一份文字）
      const box = sel.querySelector('.select-box span');
      const cur = (LAST_CFG && LAST_CFG[key]);
      if (box) {
        box.textContent = (String(cur) === String(want))
          ? (window.t ? t('web.settings.recommended', { n: String(want) })
                      : String(want))
          : String(cur);
      }
    });
  }
  window.markSuggestedConc = markSuggestedConc;

  function applyLanguage() {
    // 换语言后标签文案长度变了（日语明显更长），重新量一次。
    // nowLabelMin 声明在文件下方，这里要能安全访问 —— 用 var 提升不
    // 适用（它是 let），所以改成"置哨兵值"而不是直接引用：
    // 由 _lockNowLabelWidth 自己判断该不该重量。
    nowLabelGen += 1;
    document.querySelectorAll('[data-i18n]').forEach(el => {
      const spec = el.dataset.i18n;
      const [key, args] = spec.split('|');
      el.textContent = t(key, parseArgs(args));
    });
    document.querySelectorAll('[data-i18n-ph]').forEach(el => {
      el.setAttribute('placeholder', t(el.dataset.i18nPh));
    });
    document.querySelectorAll('[data-i18n-title]').forEach(el => {
      el.setAttribute('title', t(el.dataset.i18nTitle));
    });

    // 语言标记：日文用日文字形，中文用简体/繁体字形
    document.documentElement.lang = LANG;
    // 让本地渲染函数（表格、报告、设置页）按新语言重绘。
    // 这些函数是自己拼字符串写进 DOM 的，不走 data-i18n，
    // 不重跑的话切语言后它们的内容还停在旧语言（踩过：清理项条数一直是中文）。
    if (typeof renderTable === 'function') renderTable();
    /* 草稿区和任务队列的按钮文字是渲染时用 t() 拼进去的，
       词表刚加载完必须重绘一次 —— 否则第一次渲染拿到的是"词表还没到"
       时的结果，和后面几行对不上（踩过：第一行按钮显示成别的文案）。
       用 forceApply：签名没变时普通 apply 会跳过重绘。 */
    if (typeof window.QUEUE !== 'undefined' && window.QUEUE.forceApply
        && typeof lastSnap !== 'undefined' && lastSnap && lastSnap.queue) {
      window.QUEUE.forceApply(lastSnap.queue);
    }
    /* 重绘会丢掉行内"确认移除"的中间态，把还没到期的定时器重挂一次。
       重绘只发生在切语言/词表加载时，频率很低，这里恢复成本可以忽略。 */
    if (typeof window.QUEUE.resumeArmed === 'function') {
      window.QUEUE.resumeArmed();
    }
    refreshRules();
    if (typeof applySettingsToUi === 'function' && LAST_CFG) {
      // 先把语言同步进去再刷 UI。
      // 否则 applySettingsToUi 拿的是切换前的 cfg，会把刚设好的
      // 语言下拉又刷回旧值（踩过：切了语言，下拉还显示原来的语言）
      LAST_CFG.language = LANG;
      applySettingsToUi(LAST_CFG);
      /* 并发下拉的「（推荐）」按本机显卡推算，必须在 applySettingsToUi
         之后标 —— 那一步会按 cfg 重建选项文字，先标会被覆盖。 */
      markSuggestedConc();
    }
    /* 语言下拉最后画：选项要用**各语言自己的写法**写自己的名字
       （English / 日本語），不能跟着界面语言翻译。
       必须放在 applySettingsToUi 之后 —— 那一步会按 cfg 重设下拉，
       放前面会被它覆盖掉（踩过：切了语言，下拉还显示"简体中文"）。 */
    renderLanguageSelect();
    // 环境检查明细是 JS 拼的，也要按新语言重画（它不是 [data-i18n]）。
    if (typeof rerenderEnvCheck === 'function') rerenderEnvCheck();
    // reportFor 定义在 app.js 顶层（let），这里用 typeof 保护
    if (typeof showReportList === 'function'
        && typeof reportFor !== 'undefined' && reportFor === null) {
      showReportList();
    }
    if (lastSnap) applySnapshot(lastSnap, true);
    // 赞助区是 JS 拼的，data-i18n 只刷下拉框文字、内容区不会自动跟着换语言。
    if (typeof window.renderSponsorChannel === 'function') window.renderSponsorChannel();
  }
  window.applyLanguage = applyLanguage;

  /* 让别的模块（appearance.js）把改过的设置回写到快照上。
     LAST_CFG 是这个 IIFE 里的私有变量，外部拿不到 —— 但切语言时
     applyLanguage 会拿它重跑 applySettingsToUi，所以只要改过任何一项
     设置，就必须同步进来。否则切一次语言就把刚改的东西回退成
     启动时那份（启动时浅色，改过主题后切语言又变回浅色）。 */
  window.vsPatchCfg = function (patch) {
    if (!LAST_CFG || !patch) return;
    Object.keys(patch).forEach(function (k) { LAST_CFG[k] = patch[k]; });
  };

  function parseArgs(spec) {
    if (!spec) return null;
    const out = {};
    spec.split(';').forEach(pair => {
      const i = pair.indexOf('=');
      if (i > 0) out[pair.slice(0, i).trim()] = pair.slice(i + 1).trim();
    });
    return out;
  }

  /* 向后端要一份词表并套用。lang 为空表示用当前语言。 */
  /* 按当前语言重画语言下拉：选项用母语自名，选中项跟着 LANG 走 */
  function renderLanguageSelect() {
    const sel = document.querySelector('[data-select][data-key="language"]');
    if (!sel) return;
    const box = sel.querySelector('.select-box span');
    const menu = sel.querySelector('.select-menu');
    if (!box || !menu) return;

    // 选项文字取 LANGUAGE_LABELS（后端下发时已带 languages，这里用本地表兜底）
    const labels = window.LANGUAGE_LABELS || {
      'zh-CN': '简体中文', 'zh-TW': '繁體中文', 'en': 'English', 'ja': '日本語'
    };
    const items = document.querySelectorAll('body > .select-menu');
    // 菜单可能被移到 body 上（见 app.js 的 adoptMenu），那种情况也要认
    let target = menu;
    for (const m of items) {
      if (m._owner === sel) { target = m; break; }
    }
    target.querySelectorAll('.opt').forEach(o => {
      const v = o.dataset.value;
      if (labels[v]) o.textContent = labels[v];
      o.classList.toggle('active', v === LANG);
    });
    box.textContent = labels[LANG] || LANG;
  }
  window.renderLanguageSelect = renderLanguageSelect;

  function loadStrings(want) {
    return call('strings', want || '').then(r => {
      if (!r) return false;
      STRINGS = r.strings || {};
      // 语言下拉的母语名，随词表一起下发
      if (r.language_labels) window.LANGUAGE_LABELS = r.language_labels;
      LANG = r.lang || 'zh-CN';
      applyLanguage();
      return true;
    });
  }
  window.loadStrings = loadStrings;

  /* Python 调这个把状态推过来 */
  window.VS = {
    /* 加入队列后 Python 推来的空间提醒。
       不在这个时机弹的话，用户加完就去干别的了，等到无人值守时
       再提示等于没提示。 */
    onDiskWarning: function (groups) {
      if (!groups || !groups.length) return;
      if (typeof window.jsConfirm !== 'function') return;
      window.jsConfirm({
        title: t('web.disk.title'),
        body: fmtShortGroups(groups),
        okText: t('web.disk.got_it'),
        cancelText: '',
        danger: true
      });
    },

    onSnapshot: function (data) {
      if (!data) return;
      lastSnap = data;
      applySnapshot(data);
    },

    /* 自动关机倒计时浮窗。
       后端倒计时开始时调 autoshutdownText(有值) 把浮窗叫出来，
       之后每 0.25 秒推剩余秒数；到点或取消时推 0 让它消失。 */
    autoshutdownText: function (text) {
      const mask = document.getElementById('sd-mask');
      if (!mask) return;
      if (!text) { mask.classList.remove('show'); return; }
      // 文字部分由 i18n 静态文本承担，这里只负责"出现"
      mask.classList.add('show');
    },

    autoshutdownLeft: function (seconds) {
      const mask = document.getElementById('sd-mask');
      const num = document.getElementById('sd-num');
      if (!mask || !num) return;
      if (!seconds || seconds <= 0) { mask.classList.remove('show'); return; }
      num.textContent = seconds;
      mask.classList.add('show');
    }
  };

  /* ============ 底栏：正在压缩 / 正在采样 ============
     需求：
       · 只放"真在处理的文件"，路径+文件名原样抄过来
       · 超长时慢速滚动，不截断成省略号（用户要看是哪个文件）
       · 并发多路时每 3 秒换一条；单路不轮播
       · 没任务时不显示，两块标签一起隐藏

     ⚠️ 标签列宽由 CSS 定死（.now-label），不能跟着内容变 ——
     否则切语言、换文件名时路径起点会左右跳。 */
  const NOW_ROTATE_MS = 3000;
  let nowRotateTimer = null;
  let nowRotateIdx = 0;
  let nowLastKey = '';       // 记录上一次渲染的"内容指纹"，没变就不重启动画

  /* 给底栏标签锁一个不小于"本语言最长标签"的宽度。
     为什么需要：标签随状态变长（正在压缩×1 / 正在采样×3），
     宽度一变右边路径就左右挪，看着像底栏在抖。
     写死一个值又不行 —— 日语「サンプリング中：」实测 128px，
     中文只要八十多。所以按当前语言量一次，之后只增不减。

     nowLabelGen 是代数标记：applyLanguage() 换语言时 +1，
     下次调用就重量（语言变了，最长标签也跟着变）。 */
  let nowLabelMin = 0;
  let nowLabelGen = 0;
  function _lockNowLabelWidth(el) {
    if (!el || !window.t) return;
    if (!nowLabelMin || el.dataset.gen !== String(nowLabelGen)) {
      // 候选：两种类别 × 最多 4 路，取最长
      const probe = document.createElement('span');
      const cs = getComputedStyle(el);
      probe.style.cssText = 'position:absolute;left:-9999px;top:0;'
        + 'visibility:hidden;white-space:nowrap';
      probe.style.font = cs.font;
      document.body.appendChild(probe);
      let max = 0;
      ['hw.now_encoding', 'hw.now_sampling'].forEach(function (k) {
        const raw = t(k) || '';
        const base = raw.replace(/[：:]\s*$/, '');
        [1, 4].forEach(function (n) {
          probe.textContent = n > 1 ? base + '×' + n : raw;
          max = Math.max(max, probe.getBoundingClientRect().width);
        });
      });
      probe.remove();
      // +1 抵消亚像素取整，避免最后一个字被裁
      nowLabelMin = Math.ceil(max) + 1;
      el.dataset.gen = String(nowLabelGen);
    }
    el.style.minWidth = nowLabelMin + 'px';
  }

  function _fitNowLine(boxId, text) {
    const box = document.getElementById(boxId);
    if (!box) return;
    // 内容没变就不动 DOM，否则每 1 秒快照都会把滚动动画重置回开头
    if (box.dataset.text === text) return;
    box.dataset.text = text;

    // 结构固定为「外层裁剪 + 内层滚动」：
    // 外层管 overflow:hidden，内层管位移，两者分开动画才不会连带裁掉留白
    let inner = box.querySelector('.now-inner');
    if (!inner) {
      box.textContent = '';
      inner = document.createElement('span');
      inner.className = 'now-inner';
      box.appendChild(inner);
    }
    inner.textContent = text;
    box.classList.remove('scrolling');

    // 等一帧让浏览器算出真实宽度，再决定要不要滚
    requestAnimationFrame(() => {
      const over = inner.scrollWidth - box.clientWidth;
      if (over <= 1) return;           // 没超长，正常显示
      // 滚动距离 = 溢出量；速度约 40px/s，长文本读得完
      const dist = over + 48;
      box.style.setProperty('--marquee-dist', dist + 'px');
      box.style.setProperty('--marquee-dur', Math.max(6, dist / 40) + 's');
      box.classList.add('scrolling');
    });
  }

  function renderNowBar(snap) {
    const bar = document.getElementById('now-bar');
    if (!bar) return;

    const busy = !!snap.busy;
    // 路径 + 文件名直接抄过来：src_path 就是完整路径，不再自己拼
    const encList = (snap.active_files || [])
      .map(f => f.path || f.name || '')
      .filter(Boolean);
    const samList = (snap.sampling_files || []).filter(Boolean);

    // 都不在动 → 整块隐藏
    if (!busy) {
      if (!bar.hidden) {
        bar.hidden = true;
        clearInterval(nowRotateTimer);
        nowRotateTimer = null;
        nowRotateIdx = 0;
        nowLastKey = '';
      }
      return;
    }
    bar.hidden = false;

    /* 单行 + 压缩优先：
       有在压的显示压缩，没有才显示采样；不做双行并列。
       两件事同时发生时用户更关心"在压哪个文件"，采样只是扫描阶段的
       背景动作，不值得单独占一行。 */
    const showingEncode = encList.length > 0;
    const list = showingEncode ? encList : samList;

    // busy 为真但拿不到文件名 → 整块收起，别留个空标签杵在那
    if (!list.length) {
      bar.hidden = true;
      clearInterval(nowRotateTimer);
      nowRotateTimer = null;
      return;
    }

    // 标签随类别切换。这里不走 data-i18n（一行里要显示两种文字），
    // 由 JS 取当前语言的文案填进去。
    // 多路时带上条数：「正在压缩×3」—— 用户看到同时在压好几个，
    // 光看"正在压缩："会以为只有一个，轮播看起来像卡住（2026-12-13 要求）。
    // ×N 是纯符号，各语言通用，不进 i18n 表。
    const labelEl = document.getElementById('now-label');
    let nextLabel = window.t
      ? window.t(showingEncode ? 'hw.now_encoding' : 'hw.now_sampling')
      : '';
    if (nextLabel && list.length > 1) {
      // 去掉尾部冒号再加 ×N：中文是"正在压缩："，英文是"Encoding: "
      nextLabel = nextLabel.replace(/[：:]\s*$/, '') + '×' + list.length;
    }
    if (labelEl && nextLabel && labelEl.textContent !== nextLabel) {
      // 设之前先按本语言最长的标签锁定 min-width，之后切换不会变窄，
      // 右边的路径也就不会跟着左右挪（见 style.css 的 .now-label）
      _lockNowLabelWidth(labelEl);
      labelEl.textContent = nextLabel;
    }

    const text = list[nowRotateIdx % list.length];
    _fitNowLine('now-text', text);

    // 轮播只看"当前显示的那一类"有几条：单条不轮
    const multi = list.length > 1;
    // 指纹带上类别：从"压 1 个"切到"采 1 个"时索引要复位，
    // 否则 nowRotateIdx 还留着旧值，看起来像卡住了
    const key = (showingEncode ? 'E' : 'S') + list.length;
    if (key !== nowLastKey) {
      nowLastKey = key;
      nowRotateIdx = 0;
    }

    // 先清掉旧定时器再按需重建 —— 这个函数每次快照都会调，
    // 不清就会出现 N 个定时器叠着跑，轮播快得看不清
    if (nowRotateTimer) {
      clearInterval(nowRotateTimer);
      nowRotateTimer = null;
    }
    if (multi) {
      nowRotateTimer = setInterval(() => {
        nowRotateIdx += 1;
        // 用最近一次快照重画（这段是轮播自己的心跳，不是数据变化）
        if (window.LAST_SNAP) renderNowBar(window.LAST_SNAP);
      }, NOW_ROTATE_MS);
    } else {
      nowRotateIdx = 0;
    }
  }

  /* 把后端结构转成 app.js 认得的结构 */
  function applySnapshot(snap) {
    // 轮播定时器回调时要用最新快照，这里留一份引用
    window.LAST_SNAP = snap;
    // 记住展开状态：后端不存这个，重绘时按前端自己的记录恢复
    const expandedBefore = {};
    (window.DATA || []).forEach(p => { expandedBefore[p.path] = p.expanded; });
    const checkedBefore = {};
    (window.DATA || []).forEach(p => { checkedBefore[p.path] = p.checked; });

    window.DATA = (snap.jobs || []).map(j => ({
      id: j.id,
      path: j.path,
      // 勾选状态优先用本地记录，其次用后端回传
      checked: j.id in checkedBefore ? checkedBefore[j.id] : !!j.checked,
      expanded: expandedBefore[j.id] || false,
      encode: j.encode || 0,
      skip: j.skip || 0,
      duration: j.duration || '—',
      size: j.size || '—',
      rule: j.rule_id || '',
      done: j.done || 0,
      total: j.total || 0,
      running: (j.active || 0) > 0,
      state: j.error ? 'err' : 'pending',
      scanning: j.scanning,
      /* 报告列表显示"这份报告什么时候生成的"。
         ⚠️ 这里是白名单重组，后端多给的字段不会自动透过来 ——
         漏一行就等于该字段永远为空（2026-12-12 踩过：后端加了
         last_done_at，这儿没写，界面上时间一直是空的）。 */
      last_done_at: j.last_done_at || '',
      /* 历史路径（有完成记录、但引擎里没有对应 job）。
         报告列表靠它区分"能不能点开"和计数来源。 */
      ghost: !!j.ghost,
      ok_count: j.ok_count || 0,
      skip_count2: j.skip_count2 || 0,
      err_count: j.err_count || 0,
      files: (j.files || []).map(f => ({
        name: f.name,
        size: f.size,
        state: f.state,
        error: f.error,
        detail: f.detail
      }))
    }));

    // 规则列表
    if (snap.rules && snap.rules.length) {
      window.RULES = snap.rules.map(r => ({
        id: r.id,
        name: r.name,
        isDefault: !!r.is_default,
        builtin: !!r.is_default
      }));
    }

    window.TOTALS = snap.totals || {};
    window.PROGRESS = snap.progress || {};
    window.RUN_STATE = {
      running: !!snap.running,
      paused: !!snap.paused
    };

    if (typeof renderTable === 'function') renderTable();
    // 规则列表不在这里重绘：它由 refreshRules() 按后端数据渲染，
    // 放进快照周期里每秒重建一次既浪费又会被旧原型函数干扰。
    // 顺序要紧：renderTable 内部会走 __hasBackend 的提前 return，
    // 统计条必须在它之后刷，否则会被原型假数据盖住。
    renderStrip(snap);
    if (typeof syncToolbar === 'function') syncToolbar(snap);
    if (typeof renderEnvState === 'function') renderEnvState(snap && snap.env);

    // 草稿区与任务队列：两页共用同一份 queue 数据
    if (snap.queue && typeof window.QUEUE !== 'undefined') {
      window.QUEUE.apply(snap.queue);
    }

    /* 侧栏「处理报告」原来挂了个红色角标显示失败文件数。
       失败信息在报告页里看得更全，侧栏挂个数字只是噪音，
       而且红色角标常驻看着像出事。元素已从 body.html 删除，这里不再写。 */

    // 报告页正开着的话，跟着刷新
    if (typeof reportFor !== 'undefined' && reportFor) refreshOpenReport();

    /* 调试通道快照打点。只记关键变量 —— 整个 snap 几十 KB，
       写进日志没法看。这里要的是"队列有几条、跑没跑、报没报错"。
       默认关着时 VSDebugTap.snap 里第一句就 return，不做任何序列化。 */
    if (window.VSDebugTap && window.VSDebugTap.snap) {
      const q = snap.queue || {};
      const qs = q.tasks || [];
      const pend = qs.filter(t => t.state === 'pending').length;
      // 当前视图从 DOM 读：没有全局变量记它，而 active 类就在那儿
      const activeView = document.querySelector('.view.active');
      window.VSDebugTap.snap({
        view: activeView ? (activeView.id || '').replace('view-', '') : '',
        running: !!snap.running,
        paused: !!snap.paused,
        jobs: (window.DATA || []).length,
        drafts: (q.drafts || []).length,
        tasks: qs.length,
        pending: pend,
        checked: qs.filter(t => t.checked).length,
        firstPending: (qs.find(t => t.state === 'pending') || {}).path || '',
        totals: snap.totals || {},
        error: snap.error || ''
      });
    }
  }

  /* 规则改名。失败原因由后端给代码，这里翻译成当前语言 ——
     以前后端只返回 true/false，界面一律提示"默认规则不可改名"，
     重名和空名字也报这句，完全误导（踩过）。 */
  const RENAME_MSG = {
    builtin: 'web.rules.rename.builtin',
    dup: 'web.rules.rename.dup',
    empty: 'web.rules.rename.empty',
    not_found: 'web.rules.rename.not_found'
  };

  window.renameRuleNow = function (name) {
    const id = RULE_STATE.active;
    if (!id) return;
    const before = ruleDisplayName(RULE_STATE.rule || {});
    call('rename_rule', id, name).then(r => {
      if (!r || !r.ok) {
        const key = RENAME_MSG[r && r.reason];
        toast(key ? t(key) : t('web.rules.fail_rename'));
        // 改名被拒就把输入框还原成原来的名字，
        // 否则输入框里留着用户刚敲的、实际没生效的内容
        const el = document.getElementById('rule-name');
        if (el && before !== undefined) el.value = before;
        return;
      }
      refreshRules();
    });
  };

  /* ============================================================
     压缩规则页
     ============================================================ */
  let RULE_STATE = { rules: [], active: '', rule: null, encoder_label: '' };
  window.__getRuleState = function () { return RULE_STATE; };
  /* 编辑态：有未保存改动时为 true。保存 / 取消 / 切规则后复位。
     必须声明在 renderRulePane 之前 —— 那个函数里会读它。 */
  let RULE_DIRTY = false;

  /* 质量值那一行。编码器和编码方式都从**当前编辑中的 rule** 现场拼，
     不能用后端回的 encoder_label —— 那个是整包刷新时才更新的，
     编辑期间一直是旧值，导致切了编码器这行还写着上一个。 */
  /* 编码器全称。AV1 / H.265 / H.264 是专有名词，四种语言都写原文；
     只有括号里的 HEVC / AVC 也保持英文缩写。 */
  const ENC_FULL = { av1: 'AV1', hevc: 'H.265 (HEVC)', h264: 'H.264 (AVC)' };
  const MODE_KEY = { auto: 'web.encoder.mode_auto',
                     hw: 'web.encoder.mode_hw',
                     sw: 'web.encoder.mode_sw' };
  /* 规则的显示名：内置规则用翻译后的名字，用户自己起的原样显示。
     存盘里始终是原名 —— 只影响显示。 */
  function ruleDisplayName(r) {
    if (r && r.name_key) return t(r.name_key);
    return (r && r.name) || '';
  }
  window.ruleDisplayName = ruleDisplayName;

  /* 原来这里渲染一行"28（高）：数值越小画质越高、体积越大"。
     这句话和滑条下面的"更高画质 / 更小体积"
     说的是同一件事，重复了。留个空函数，老调用点不用全改。 */
  function renderQualityHint() {}
  window.renderQualityHint = renderQualityHint;

  function renderRulePane(data) {
    RULE_STATE = data;
    const rule = data.rule || {};
    // 切规则 / 整包刷新时清掉采样预设的本地覆盖，跟随后端判定

    // 左侧规则列表：只往 #rule-list 里写，按钮和计数固定在底部不参与重排
    const list = document.getElementById('rule-list');
    if (list) {
      list.innerHTML = '';
      (data.rules || []).forEach(r => {
        const div = document.createElement('div');
        div.className = 'rule-item' + (r.id === data.active ? ' active' : '');
        // 名字单独包一层：只有它能被 … 截断，徽标不能被挤走
        const nameSpan = document.createElement('span');
        nameSpan.className = 'rule-name-txt';
        nameSpan.textContent = ruleDisplayName(r);
        nameSpan.title = ruleDisplayName(r);      // 悬停看全名
        div.appendChild(nameSpan);
        if (r.builtin) {
          const tag = document.createElement('span');
          tag.className = 'tag';
          tag.textContent = t('web.rules.badge_default');
          div.appendChild(tag);
        }
        // 被正在处理的路径占用的规则：整条锁死。加个锁标记，
        // 点它还是能看（只是不能改），不拦切换。
        const locked = !!r.id && r.id === data.busy_rule;
        div.classList.toggle('locked', locked);
        if (locked) {
          const lk = document.createElement('span');
          lk.className = 'tag lock';
          lk.textContent = t('web.rules.busy_badge');
          lk.title = t('web.rules.locked_tip', { path: data.busy_path || '' });
          div.appendChild(lk);
        }
        div.title = locked ? t('web.rules.locked_tip', { path: data.busy_path || '' })
                   : (r.builtin ? t('web.rules.cannot_delete') : '');
        div.addEventListener('click', () => {
          if (r.id === data.active) return;
          var go = function () {
            setRuleDirty(false);
            VSACT.selectRule(r.id).then(refreshRules);
          };
          if (!RULE_DIRTY) { go(); return; }
          jsConfirm({
            title: t('dialog.discard_changes'),
            body: t('web.rules.confirm_switch'),
            okText: t('btn.confirm'),
            danger: true
          }).then(function (ok) { if (ok) go(); });
        });
        list.appendChild(div);
      });
      const countEl = document.getElementById('rule-count');
      if (countEl) {
        countEl.textContent = t('web.rules.count', { n: data.custom_count || 0, max: 10 });
      }
      // 默认规则不能删
      const del = document.getElementById('btn-rule-del');
      if (del) {
        const busy = !!rule.id && rule.id === data.busy_rule;
        del.disabled = !!rule.builtin || busy;
        del.title = busy ? t('web.rules.locked_tip', { path: data.busy_path || '' })
                  : (rule.builtin ? t('web.rules.cannot_delete') : '');
      }
      // 占用中：保存按钮的逻辑交给 setRuleDirty，这里只记状态
      BUSY_RULE = data.busy_rule || '';
      BUSY_PATH = data.busy_path || '';
    }

    // 占用状态可能刚变（进页面时路径正好开跑）：锁要当场套上，
    // 不能等下一次按钮状态变化才生效
    applyRuleLock(rule.id === (data.busy_rule || ''), data.busy_path || '');

    // 按钮状态重新套一遍：切到别的规则时未保存的改动已经没了，要复原
    setRuleDirty(RULE_DIRTY);


    // 名称
    const nameEl = document.getElementById('rule-name');
    if (nameEl && document.activeElement !== nameEl) {
      nameEl.value = ruleDisplayName(rule);
    }

    // 说明行：编码器 + 实际 CQ
    renderQualityHint(rule);

    // 编码格式：按探测结果禁用不可用的项 + 写说明
    renderEncoder(data);

    // 质量档位
    const seg = document.getElementById('seg-quality');
    if (seg) {
      seg.querySelectorAll('button').forEach(b => {
        b.classList.toggle('active', b.dataset.value === rule.quality);
      });
    }

    // 自定义 CQ 输入框：只在"自定义"档位时出现
    renderCqInput(rule);

    // 所有带 data-key 的控件
    document.querySelectorAll('.rule-content [data-key]').forEach(el => {
      const key = el.dataset.key;
      const value = rule[key];
      if (value === undefined || value === null) return;

      if (el.classList.contains('seg')) {
        el.querySelectorAll('button').forEach(b => {
          b.classList.toggle('active', b.dataset.value === String(value));
        });
        return;
      }
      // 下拉
      const opts = el.querySelectorAll('.opt');
      let hit = null;
      opts.forEach(o => {
        if (String(o.dataset.value) === String(value)) hit = o;
      });
      if (!hit) {
        // 值不在预设列表里（手改过 rules.json）：临时标一个
        const box = el.querySelector('.select-box span');
        if (box) box.textContent = String(value);
        return;
      }
      opts.forEach(o => o.classList.remove('active'));
      hit.classList.add('active');
      const box = el.querySelector('.select-box span');
      if (box) box.textContent = hit.textContent;
    });

    // 输出位置：互斥单选 + 目标目录（只读显示）
    renderOutputMode(rule);

    // 采样方案：预设分段 + 轨道点位
    renderSampleBlock(rule);
  }

  /* 输出位置：源文件夹 / 指定目录 二选一 */
  function renderOutputMode(rule) {
    rule = rule || {};
    const mode = rule.output_mode === 'custom' ? 'custom' : 'source';
    document.querySelectorAll('#rule-output-mode input[name="rule-output"]')
      .forEach(inp => { inp.checked = (inp.value === mode); });

    // 路径行常驻：不随模式收起，用户随时能看到成品会落在哪
    const text = document.getElementById('rule-output-dir');
    if (text) {
      if (mode === 'source') {
        // 源文件夹模式下成品散落在各源文件夹，没有唯一路径。
        // 这一行仍然要给个可读的值：显示"跟随源文件夹"，不显示具体路径
        // （每条路径各不相同，写一个反而误导）。
        text.textContent = t('rules.output.follow_source')
          || '每个源文件夹下各自的 vsOutput';
        text.title = '';
        text.classList.add('is-empty');
        text.classList.add('is-desc');
      } else {
        // 指定目录：显示**成品落点**（base\vsOutput），
        // 没选过目录时 base 是软件安装目录 —— 用户立刻知道默认落在哪。
        const base = rule.output_dir || DEFAULT_OUTPUT_BASE || '';
        const full = base ? joinPath(base, 'vsOutput') : '';
        text.textContent = full || t('rules.output.none') || '（默认位置）';
        text.title = full;
        text.classList.remove('is-desc');
        // 没指定过目录 → 用的是默认位置，用灰色区分开
        text.classList.toggle('is-empty', !rule.output_dir);
      }
    }
  }

  /* ============ 采样方案（轨道控件） ============
     预设只决定点数与点位（sample_clips / sample_positions）；
     每段时长 sample_duration 独立设置，与点数无关。
     预设命中时轨道锁定只读，时长仍可调。 */
  var SAMPLE_MIN = 1, SAMPLE_MAX = 5, SAMPLE_DUR_MIN = 5, SAMPLE_DUR_MAX = 25, SAMPLE_DUR_DEFAULT = 15;
  var SAMPLE_GAP = 0.08;
  function clampN(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }

  function renderSampleBlock(rule) {
    rule = rule || {};
    var block = document.getElementById('sample-block');
    var track = document.getElementById('sample-track');
    if (!block || !track) return;
    var preset = rule.sample_preset || 'custom';
    var locked = preset !== 'custom';
    block.classList.toggle('locked', locked);

    var seg = document.getElementById('seg-sample');
    if (seg) {
      seg.querySelectorAll('button').forEach(function (b) {
        b.classList.toggle('active', b.dataset.value === preset);
      });
    }

    var pos = (rule.sample_positions || []).map(function (x) { return Number(x); });
    var dur = Number(rule.sample_duration != null ? rule.sample_duration : SAMPLE_DUR_DEFAULT);
    var clips = Number(rule.sample_clips != null ? rule.sample_clips : pos.length);

    // 轨道上的点
    Array.prototype.slice.call(track.querySelectorAll('.sample-dot, .sample-dot-label'))
      .forEach(function (el) { el.remove(); });
    pos.forEach(function (p, i) {
      var d = document.createElement('div');
      d.className = 'sample-dot';
      d.dataset.idx = String(i);
      d.style.left = (clampN(p, 0, 1) * 100) + '%';
      track.appendChild(d);
      var lb = document.createElement('span');
      lb.className = 'sample-dot-label';
      lb.dataset.idx = String(i);
      lb.style.left = (clampN(p, 0, 1) * 100) + '%';
      lb.textContent = Math.round(p * 100) + '%';
      track.appendChild(lb);
    });

    var cnt = document.getElementById('sample-count');
    if (cnt) {
      cnt.textContent = (typeof t === 'function'
        ? (t('rules.sample.count', { n: clips }) || '')
        : '') || ('采样点 ' + clips + ' 个');
    }
    var durInput = document.getElementById('sample-dur-input');
    if (durInput && document.activeElement !== durInput) {
      durInput.value = String(Math.round(dur));
    }
    var dec = document.getElementById('sample-dur-dec');
    var inc = document.getElementById('sample-dur-inc');
    if (dec) dec.disabled = Math.round(dur) <= SAMPLE_DUR_MIN;
    if (inc) inc.disabled = Math.round(dur) >= SAMPLE_DUR_MAX;
  }

  /* 每段时长 ± 1 秒（夹在 5~25），与预设无关，任何状态下都可调 */
  function stepSampleDuration(delta) {
    var rule = (RULE_STATE && RULE_STATE.rule) || {};
    var cur = Number(rule.sample_duration != null ? rule.sample_duration : SAMPLE_DUR_DEFAULT);
    var next = clampN(Math.round(cur) + delta, SAMPLE_DUR_MIN, SAMPLE_DUR_MAX);
    if (next === Math.round(cur)) { renderSampleBlock(rule); return; }
    window.applyRuleField('sample_duration', next, String(next));
  }

  /* 点轨道空白：在点击位置新建一个采样点（上限 5 个） */
  function onSampleTrackClick(ev) {
    var track = document.getElementById('sample-track');
    if (!track) return;
    var rule = (RULE_STATE && RULE_STATE.rule) || {};
    if ((rule.sample_preset || 'custom') !== 'custom') return;
    if (ev.target && ev.target.closest && ev.target.closest('.sample-dot')) return;
    var rect = track.getBoundingClientRect();
    if (rect.width <= 0) return;
    var p = clampN((ev.clientX - rect.left) / rect.width, 0.02, 0.98);
    var pos = (rule.sample_positions || []).map(function (x) { return Number(x); });
    if (pos.length >= SAMPLE_MAX) return;
    // 若离已有点太近（会破坏最小间距）→ 不给创建
    var tooClose = pos.some(function (q) { return Math.abs(q - p) < SAMPLE_GAP; });
    if (tooClose) return;
    pos.push(p);
    pos.sort(function (a, b) { return a - b; });
    commitSamplePositions(pos);
  }

  /* 把候选位置夹在相邻两点的最小间距之内（拖不过去、不挤别人）。
     两侧都要满足：pos[idx-1] + GAP <= want <= pos[idx+1] - GAP */
  function clampToGaps(want, pos, skipIdx) {
    var others = pos.filter(function (_, i) { return i !== skipIdx; })
                    .map(function (x) { return Number(x); })
                    .sort(function (a, b) { return a - b; });
    var lo = 0.02, hi = 0.98;
    for (var i = 0; i < others.length; i++) {
      var o = others[i];
      if (o < want) lo = Math.max(lo, o + SAMPLE_GAP);
      else hi = Math.min(hi, o - SAMPLE_GAP);
    }
    if (lo > hi) return want;   // 极小概率：区间被挤没了，按原值
    return Math.max(lo, Math.min(hi, want));
  }

  /* 拖圆点：移动（实时显示百分比），拖出轨道移除 */
  function onSampleDotPointerDown(ev) {
    var dot = ev.target && ev.target.closest ? ev.target.closest('.sample-dot') : null;
    if (!dot) return;
    var rule = (RULE_STATE && RULE_STATE.rule) || {};
    if ((rule.sample_preset || 'custom') !== 'custom') return;
    var track = document.getElementById('sample-track');
    var tip = document.getElementById('sample-tip');
    if (!track) return;
    var idx = Number(dot.dataset.idx);
    var pos = (rule.sample_positions || []).map(function (x) { return Number(x); });
    var rect = track.getBoundingClientRect();
    var dragging = true;
    var willRemove = false;
    var curP = pos[idx];

    function onMove(e) {
      if (!dragging) return;
      var dy = e.clientY - (rect.top + rect.height / 2);
      willRemove = Math.abs(dy) > 60;          // 离开轨道上下足够远 = 移除（放宽，避免误触）
      dot.classList.toggle('removing', willRemove);
      if (willRemove) {
        if (tip) tip.classList.remove('show');
        return;
      }
      // 拖动位置按「与其它点的最小间距」夹住：拖不过去，不推开别人
      var want = clampN((e.clientX - rect.left) / rect.width, 0.02, 0.98);
      var p = clampToGaps(want, pos, idx);
      curP = p;
      dot.style.left = (p * 100) + '%';
      var lb = track.querySelector('.sample-dot-label[data-idx="' + idx + '"]');
      if (lb) { lb.style.left = (p * 100) + '%'; lb.textContent = Math.round(p * 100) + '%'; }
      if (tip) {
        tip.textContent = Math.round(p * 100) + '%';
        tip.style.left = (p * 100) + '%';
        tip.classList.add('show');
      }
    }
    function onUp() {
      if (!dragging) return;
      dragging = false;
      dot.classList.remove('dragging', 'removing');
      dot.removeEventListener('pointermove', onMove);
      dot.removeEventListener('pointerup', onUp);
      document.removeEventListener('pointermove', onMove);
      document.removeEventListener('pointerup', onUp);
      if (tip) tip.classList.remove('show');
      if (willRemove) {
        if (pos.length <= SAMPLE_MIN) {
          // 下限 1 个：不许删掉最后一个 → 把点弹回原处
          renderSampleBlock(RULE_STATE.rule || {});
          return;
        }
        pos.splice(idx, 1);
        commitSamplePositions(pos);
        return;
      }
      pos[idx] = clampToGaps(curP, pos, idx);   // 再夹一次，防浮点误差
      pos.sort(function (a, b) { return a - b; });
      commitSamplePositions(pos);
    }
    dot.classList.add('dragging');
    // 拖拽事件挂 dot 自身：setPointerCapture 后 move/up 只派给捕获元素，
    // 挂 document 会收不到（就出现「拖不动」）。document 也挂一份兜底
    // （捕获失败时事件仍冒泡到 document）。
    dot.addEventListener('pointermove', onMove);
    dot.addEventListener('pointerup', onUp);
    document.addEventListener('pointermove', onMove);
    document.addEventListener('pointerup', onUp);
    ev.preventDefault();
  }

  /* 提交点位：合并重叠后一次性写 sample_positions（顺带清 sample_preset → custom） */
  function commitSamplePositions(pos) {
    var rule = (RULE_STATE && RULE_STATE.rule) || {};
    // 只排序 + 去重（拖拽与新建已在交互层夹过间距），不再互相推开
    var out = pos.map(function (x) { return Number(x); })
                  .sort(function (a, b) { return a - b; });
    out = out.map(function (x) { return Math.round(x * 1000) / 1000; });
    if (out.length !== Number(rule.sample_clips || 0)) {
      window.applyRuleField('sample_clips', out.length, String(out.length));
    }
    window.applyRuleField('sample_positions', out, '采样点位置');
  }

  /* 点预设按钮：把预设的三元组一次写进规则；「自定义」不写值 */
  window.applySamplePreset = function (key) {
    // 采样方案只有一个后端字段：sample_preset（"2 点" / "4 点" / "custom"）。
    // 切到预设：后端写入预设点位，同时把自定义那份存档保留；
    // 切到自定义：后端把自定义存档写回，界面显示的是自定义自己的点位。
    // 手动发请求而不用 applyRuleField：切到预设时 sample_preset 字段本身没变
    // 也要发（点位会变），且要按 requestId 只认最后一次回包。
    if (!RULE_STATE || !RULE_STATE.active) return;
    if (key !== '2 点' && key !== '3 点' && key !== '4 点' && key !== 'custom') return;
    var cur = RULE_STATE.rule || {};
    if (key === 'custom' && cur.sample_preset === 'custom') return;   // 已在自定义
    var reqId = (window.__sampleReqId = (window.__sampleReqId || 0) + 1);
    call('set_rule_field', RULE_STATE.active, 'sample_preset', key).then(r => {
      if (reqId !== window.__sampleReqId) return;   // 已被更晚的一次点击取代
      if (!r || !r.ok) {
        toast((r && r.message) || t('web.rules.fail_edit'));
        refreshRules();
        return;
      }
      RULE_STATE.rule = r.rule;
      setRuleDirty(r.dirty !== false);
      renderSampleBlock(r.rule);
    });
  };

  /* 每段时长 +/- 按钮（1 秒步进，5~25） */
  function bindSampleEvents() {
    var block = document.getElementById('sample-block');
    if (!block || block.dataset.bound) return;
    block.dataset.bound = '1';
    var track = document.getElementById('sample-track');
    if (track) {
      track.addEventListener('click', onSampleTrackClick);
      track.addEventListener('pointerdown', onSampleDotPointerDown);
    }
    var seg = document.getElementById('seg-sample');
    if (seg) {
      seg.addEventListener('click', function (e) {
        var b = e.target.closest('button');
        if (!b) return;
        if (typeof window.applySamplePreset === 'function') window.applySamplePreset(b.dataset.value);
      });
    }
    var durInput = document.getElementById('sample-dur-input');
    if (durInput && !durInput.dataset.bound) {
      durInput.dataset.bound = '1';
      durInput.addEventListener('change', function () {
        var rule = (RULE_STATE && RULE_STATE.rule) || {};
        var n = parseInt(durInput.value, 10);
        if (isNaN(n)) { renderSampleBlock(rule); return; }
        var next = clampN(n, SAMPLE_DUR_MIN, SAMPLE_DUR_MAX);
        if (String(next) === String(Math.round(Number(rule.sample_duration)))) {
          renderSampleBlock(rule); return;
        }
        window.applyRuleField('sample_duration', next, String(next));
      });
      durInput.addEventListener('blur', function () {
        var rule = (RULE_STATE && RULE_STATE.rule) || {};
        renderSampleBlock(rule);   // 失焦时把越界输入回填成合法值
      });
    }
    var dec = document.getElementById('sample-dur-dec');
    if (dec && !dec.dataset.bound) {
      dec.dataset.bound = '1';
      dec.addEventListener('click', function () { stepSampleDuration(-1); });
    }
    var inc = document.getElementById('sample-dur-inc');
    if (inc && !inc.dataset.bound) {
      inc.dataset.bound = '1';
      inc.addEventListener('click', function () { stepSampleDuration(1); });
    }
  }


  /* 拼路径：浏览器侧不做系统判断，简单处理分隔符即可 */
  function joinPath(base, name) {
    if (!base) return '';
    const sep = base.indexOf('\\') >= 0 ? '\\' : '/';
    return base.replace(/[\\/]+$/, '') + sep + name;
  }

  function bindOutputMode() {
    const box = document.getElementById('rule-output-mode');
    if (box && !box.dataset.bound) {
      box.dataset.bound = '1';
      box.addEventListener('change', function (e) {
        const inp = e.target.closest('input[name="rule-output"]');
        if (!inp) return;
        // 选中就生效，**不弹目录框** —— 没指定过目录时用默认位置，
        // 想改再点右边的「选择目录」。
        window.applyRuleField('output_mode', inp.value);
      });
    }
    const browse = document.getElementById('rule-output-browse');
    if (browse && !browse.dataset.bound) {
      browse.dataset.bound = '1';
      browse.addEventListener('click', pickOutputDir);
    }
    // 先按当前状态渲染一次 —— 规则面板要等后端返回才填值，
    // 在它之前这一行会是空的（用户看到一片空白）。
    renderOutputMode((RULE_STATE && RULE_STATE.rule) || {});
    bindSampleEvents();
    renderSampleBlock((RULE_STATE && RULE_STATE.rule) || {});
  }

  /* 选目录 → 存盘。取消选择时界面回滚到原状态 */
  function pickOutputDir() {
    const before = Object.assign({}, RULE_STATE.rule || {});
    const back = function () { renderOutputMode(before); };
    call('pick_output_dir').then(r => {
      if (!r || !r.ok || !r.path) { back(); return; }
      // 选了目录就等于要用指定目录：两件事一起提交。
      // 只存 output_dir 而不切模式的话，用户看着选了目录却没生效。
      window.applyRuleField('output_dir', r.path);
      if ((RULE_STATE.rule || {}).output_mode !== 'custom') {
        window.applyRuleField('output_mode', 'custom');
      }
    }).catch(back);
  }

  /* 编码器：三态徽标 + 逐个说明 + 不支持时的红色选中态 */
  const ENC_DESC_KEY = {
    av1: 'web.encoder.av1.desc',
    hevc: 'web.encoder.hevc.desc',
    h264: 'web.encoder.h264.desc'
  };
  const ENC_BAD_KEY = {
    av1: 'web.encoder.av1.unsupported',
    hevc: 'web.encoder.hevc.unsupported',
    h264: 'web.encoder.h264.unsupported'
  };

  function renderEncoder(data) {
    const seg = document.getElementById('seg-encoder');
    const badge = document.getElementById('encoder-badge');
    const text = document.getElementById('encoder-hint');
    const list = data.encoders || [];
    const byKey = {};
    list.forEach(e => { byKey[e.key] = e; });
    const cur = (data.rule || {}).encoder;
    const curInfo = byKey[cur];

    if (seg) {
      seg.querySelectorAll('button').forEach(b => {
        const info = byKey[b.dataset.value];
        const on = info ? info.available : false;
        // 不支持的也能点（用户可能想先看看说明），但选中态标红
        b.classList.toggle('active', b.dataset.value === cur);
        b.classList.toggle('unsupported', !on);
        b.title = on ? '' : t('web.encoder.unsupported_short');
      });
    }

    if (badge && curInfo) {
      const state = !curInfo.available ? 'bad'
        : (curInfo.recommended ? 'rec' : 'ok');
      badge.className = 'enc-badge ' + state;
      badge.textContent = state === 'bad'
        ? t('web.encoder.badge_unsupported')
        : (state === 'rec' ? t('web.encoder.badge_recommended')
                           : t('web.encoder.badge_available'));
    }

    if (text) {
      if (!curInfo) {
        text.textContent = t('web.encoder.detecting_hint');
      } else if (!curInfo.available) {
        text.textContent = t(ENC_BAD_KEY[cur] || ENC_BAD_KEY.av1) + ' ' +
          t('web.encoder.unsupported_suffix');
      } else {
        // 只说格式本身的取舍。本机能不能硬编、推不推荐，徽标已经表达了，
        // 正文再重复一遍只会让这句话变长。
        let desc = t(ENC_DESC_KEY[cur] || ENC_DESC_KEY.av1);
        if (!curInfo.hw_ok && curInfo.sw_ok) {
          desc += ' ' + t('web.encoder.software_only');
        }
        text.textContent = desc;
      }
    }
  }

  /* 自定义画质值：只在 quality === 'custom' 时显示输入框 */
  function renderCqInput(rule) {
    const box = document.getElementById('cq-input');
    const slider = document.getElementById('cq-slider');
    const field = document.getElementById('cq-field');
    const rangeEl = document.getElementById('cq-range');
    if (!box || !slider || !field) return;

    // 常驻显示：不再 only-custom。非自定义时锁成只读，
    // 但**照常填值** —— 用户能看到"高档=34"这种信息，不用切到自定义才知道。
    const isCustom = rule.quality === 'custom';
    box.classList.toggle('locked', !isCustom);
    slider.disabled = !isCustom;
    field.disabled = !isCustom;

    // 两个范围都由后端给：
    //   cq_slider_range —— 轨道两端（该编码器 -cq 的硬件接受范围）
    //   cq_range        —— 高亮区间（肉眼能看出差别的范围，拖到外面没意义）
    // 范围挂在**这条规则自己**身上（随 rule 一起返回），
    // 不要从 RULE_STATE 拿 —— 那是整包时才更新的旧值。
    const track = rule.cq_slider_range || rule.cq_range || [0, 63];
    const valid = rule.cq_range || track;

    slider.min = track[0];
    slider.max = track[1];
    field.min = valid[0];
    field.max = valid[1];

    if (rangeEl) rangeEl.textContent = t('web.quality.suggest_range', { lo: valid[0], hi: valid[1] });

    // 高亮区间换算成轨道百分比
    const span = Math.max(1, track[1] - track[0]);
    const lo = ((valid[0] - track[0]) / span) * 100;
    const hi = ((valid[1] - track[0]) / span) * 100;
    slider.style.setProperty('--lo', lo.toFixed(2) + '%');
    slider.style.setProperty('--hi', hi.toFixed(2) + '%');

    // rule.cq 由后端按"当前档位 + 当前编码器"算好：
    // 档位是高/中/低时就是该档的 CQ，自定义时是自定义值
    const cur = rule.cq != null ? Number(rule.cq) : valid[0];
    if (document.activeElement !== slider) slider.value = String(cur);
    if (document.activeElement !== field) field.value = String(cur);

  }

  /* 提交自定义 CQ：按当前编码器写进对应的字段 */
  function commitCq(raw, fromSlider) {
    const rule = RULE_STATE.rule || {};
    const enc = rule.encoder || 'av1';
    // 每个编码器各存一份数字，切回来还是原来的值
    const key = 'custom_cq_' + enc;
    const n = parseInt(raw, 10);
    if (isNaN(n)) { renderCqInput(rule); return; }
    // 标记来源，applyRuleField 回来时据此决定要不要弹"已调整"
    window.__cqFromSlider = !!fromSlider;
    window.applyRuleField(key, n, String(n));
  }

  /* 滑条：拖动时只同步数字框（不提交），松手才提交 ——
     拖动过程中每像素都发请求会把后端刷爆，也会让撤销粒度碎成渣。 */
  document.addEventListener('input', (ev) => {
    const el = ev.target;
    if (!el || el.id !== 'cq-slider') return;
    const field = document.getElementById('cq-field');
    if (field) field.value = el.value;
  });
  document.addEventListener('change', (ev) => {
    const el = ev.target;
    if (!el) return;
    if (el.id === 'cq-slider') {
      commitCq(el.value, true);      // 滑条：不弹"已调整"
    } else if (el.id === 'cq-field') {
      commitCq(el.value, false);     // 手打：越界时要提示
    }
  });

  function refreshRules() {
    return call('rules').then(d => {
      if (!d) {
        // 后端还没就绪（pywebview 注入晚于首帧）—— 稍后重试一次，
        // 否则规则列表会一直空着，直到下次有人手动触发刷新。
        setTimeout(refreshRules, 300);
        return d;
      }
      renderRulePane(d);
      return d;
    });
  }

  window.refreshRulesNow = refreshRules;

  /* ============================================================
     环境检查（2026-12-27）
     · 完整检查（逐项明细）走 env_check，只在打开设置页 / 点重检时跑
     · 下载进度由快照的 env.download 每帧推过来（轻量）
     · 开始压缩按钮的禁用也看 env.ready
     ============================================================ */
  let ENV_LAST_CHECK = null;
  let ENV_DL_ACTIVE = false;

  function _fmtSizeBytes(n) {
    n = Number(n) || 0;
    if (n <= 0) return '0';
    const mb = n / (1024 * 1024);
    if (mb >= 1024) return (mb / 1024).toFixed(2) + ' GB';
    return mb.toFixed(1) + ' MB';
  }

  function renderEnvCheck(res) {
    const box = document.getElementById('env-check-list');
    if (!box) return;
    const items = (res && res.items) || [];
    if (!items.length) { box.innerHTML = ''; return; }
    box.innerHTML = items.map(it => {
      const okCls = it.ok ? 'env-ok' : 'env-miss';
      const icon = it.ok ? '✓' : '✕';
      const lvl = it.level === 'fatal'
        ? t('web.settings.env.level_fatal')
        : t('web.settings.env.level_warn');
      // label / detail 用后端给的 i18n 键按当前语言翻译；没键才用中文兜底
      const label = it.label_key ? t(it.label_key) : (it.label || it.key);
      let detail = it.detail || '';
      if (it.detail_key) {
        detail = t(it.detail_key, it.detail_args || {});
      }
      return '<div class="env-row">' +
        '<span class="env-ico ' + okCls + '">' + icon + '</span>' +
        '<span class="env-label">' + escapeHtml(label) + '</span>' +
        '<span class="env-detail">' + escapeHtml(detail) + '</span>' +
        '<span class="env-level">' + escapeHtml(lvl) + '</span>' +
        '</div>';
    }).join('');

    /* 按钮显隐：
       · 缺 ffmpeg（fatal 项不 ok）-> 显示「下载并安装」+「打开下载页手动下载」
       · ffmpeg 已就绪 -> 两个下载按钮都不显示（引导区整块隐藏）
       · 「移除安装文件」只在**有安装残留**时可用（走了 VidSlim 安装但残留了
         临时目录）；没走安装 / 没残留 -> 不可用。永远不删 bin/ 的依赖本体。 */
    const ffmpegOk = !!(res && res.items && res.items.some(
      it => it.key === 'ffmpeg' && it.ok));
    const btnDl = document.getElementById('btn-env-download');
    const btnRm = document.getElementById('btn-env-remove');
    const btnOpen = document.getElementById('btn-env-open');
    const hasLeftover = !!(res && res.has_leftover);
    if (btnDl) btnDl.style.display = ffmpegOk ? 'none' : '';
    if (btnOpen) btnOpen.style.display = ffmpegOk ? 'none' : '';
    if (btnRm) {
      btnRm.style.display = hasLeftover ? '' : 'none';
      btnRm.disabled = !hasLeftover;
    }
  }

  function renderEnvDownload(dl) {
    const el = document.getElementById('env-download-status');
    if (!el) return;
    if (!dl || dl.state === 'idle') { el.textContent = ''; return; }
    if (dl.state === 'downloading') {
      ENV_DL_ACTIVE = true;
      const got = _fmtSizeBytes(dl.got), tot = _fmtSizeBytes(dl.total);
      el.textContent = t('web.settings.env.downloading', { got: got, total: tot });
      return;
    }
    if (dl.state === 'extracting') {
      el.textContent = t('web.settings.env.extracting');
      return;
    }
    if (dl.state === 'done') {
      el.textContent = t('web.settings.env.downloaded');
      if (ENV_DL_ACTIVE) {
        ENV_DL_ACTIVE = false;
        refreshEnvCheck();
      }
      return;
    }
    if (dl.state === 'error') {
      ENV_DL_ACTIVE = false;
      el.textContent = t('web.settings.env.download_failed', { msg: dl.message || '' });
    }
  }

  /* 快照推来的轻量状态：只更新下载进度。完整明细按需重查。 */
  function renderEnvState(env) {
    if (!env) return;
    renderEnvDownload(env.download);
    if (env.ready) {
      const btnDl = document.getElementById('btn-env-download');
      const btnOpen = document.getElementById('btn-env-open');
      if (btnDl) btnDl.style.display = 'none';
      if (btnOpen) btnOpen.style.display = 'none';
    }
  }
  window.renderEnvState = renderEnvState;

  function refreshEnvCheck() {
    const box = document.getElementById('env-check-list');
    if (box && !box.innerHTML) box.innerHTML = '<div class="env-row">' + escapeHtml(t('web.settings.env.checking')) + '</div>';
    return call('env_check').then(res => {
      ENV_LAST_CHECK = res || null;
      renderEnvCheck(res || {});
      if (res && res.download) renderEnvDownload(res.download);
      return res;
    }).catch(() => {
      if (box) box.innerHTML = '';
    });
  }
  window.refreshEnvCheck = refreshEnvCheck;

  /* 切语言时把已经渲染出来的环境检查明细按新词表重画一遍。
     条目里的 label/detail 是 JS 用 t() 拼的，不是 [data-i18n]，
     applyLanguage 的批量替换覆盖不到；之前只在下一次 refreshEnvCheck()
     时才换，偶发会出现旧语言残留（界面切到英文、卡片还是日语）。 */
  function rerenderEnvCheck() {
    if (ENV_LAST_CHECK) renderEnvCheck(ENV_LAST_CHECK);
  }
  window.rerenderEnvCheck = rerenderEnvCheck;

  /* 「移除安装文件」：要用户确认一下，然后调后端删两个 exe。
     只删 bin/ 下的 ffmpeg.exe / ffprobe.exe，不动其它文件。 */
  function envRemove() {
    const msg = t('web.settings.env.remove_confirm');
    const go = () => call('env_remove').then(r => {
      if (r && r.removed && r.removed.length) {
        toast(t('web.settings.env.removed'));
      }
      refreshEnvCheck();
    });
    if (typeof jsConfirm === 'function') {
      jsConfirm({ title: t('common.confirm'), body: msg, okText: t('common.ok'),
                  cancelText: t('common.cancel'), danger: true })
        .then(ok => { if (ok) go(); });
    } else {
      go();
    }
  }
  window.envRemove = envRemove;

  /* 「打开下载页手动下载」：走系统浏览器。地址在 config.FFMPEG_DOWNLOAD_URL。 */
  function openEnvDownloadPage() {
    call('open_url', 'https://www.gyan.dev/ffmpeg/builds/').then(() => {});
  }
  window.openEnvDownloadPage = openEnvDownloadPage;

  /* 编辑态只管按钮能不能按，文字始终不变 —— 变文字会让按钮宽度跳。 */
  /* 把"这条规则被占用"的锁套到编辑区上。
     占用中：参数控件、名字输入框、保存按钮全禁用，只有取消能点。
     独立成一个函数，因为占用状态随时会变，不一定伴随按钮状态变化。 */
  function applyRuleLock(locked, path) {
    const pane = document.getElementById('rule-edit-pane');
    const nameEl = document.getElementById('rule-name');
    const save = document.getElementById('btn-rule-save');
    if (nameEl) {
      nameEl.disabled = !!locked;
      nameEl.title = locked ? t('web.rules.locked_tip', { path }) : '';
    }
    if (pane) {
      pane.querySelectorAll('input,select,button').forEach(el => {
        if (el.id === 'btn-rule-cancel') return;     // 取消不改数据
        if (el.id === 'btn-rule-save') return;       // 由 setRuleDirty 管
        el.disabled = !!locked || el.dataset.ownDisabled === '1';
      });
      pane.classList.toggle('locked', !!locked);
    }
    if (locked && save) save.disabled = true;
  }
  window.applyRuleLock = applyRuleLock;

  function setRuleDirty(on) {
    RULE_DIRTY = !!on;
    const cur = (RULE_STATE.rule || {}).id;
    const busy = !!cur && cur === BUSY_RULE;
    const save = document.getElementById('btn-rule-save');
    const cancel = document.getElementById('btn-rule-cancel');
    if (save) {
      save.disabled = !RULE_DIRTY || busy;
      save.title = busy ? t('web.rules.locked_tip', { path: BUSY_PATH }) : '';
    }
    if (cancel) cancel.disabled = !RULE_DIRTY;
    // 编辑区整体禁用：参数控件、名字输入框
    const pane = document.getElementById('rule-edit-pane');
    if (pane) {
      pane.querySelectorAll('input,select,button').forEach(el => {
        if (el.id === 'btn-rule-cancel') return;   // 取消不改数据，可以点
        el.disabled = busy || el.dataset.ownDisabled === '1';
      });
    }
    if (busy) {
      const nameEl = document.getElementById('rule-name');
      if (nameEl) nameEl.disabled = true;
    }
  }
  window.setRuleDirty = setRuleDirty;

  /* 名字输入框只是"本地编辑"，不再一输入就落盘。
     改名和改参数一样，都要点保存才生效 —— 以前 onchange 直接提交，
     每敲一次就落盘一次，名字被反复拼接（踩过）。 */
  window.markRuleDirty = function () {
    const el = document.getElementById('rule-name');
    const cur = el ? el.value.trim() : '';
    const orig = ruleDisplayName(RULE_STATE.rule || {});
    if (cur !== orig) setRuleDirty(true);
  };

  /* 改一个字段：只进内存，不写盘、不提示。等用户点保存。 */
  /* 判断"值到底变没变"。数值字段按数字比，其余按字符串比 ——
     前端拿到的 1080 可能是 "1080"，直接 === 会误判成"变了"。 */
  function ruleValueChanged(key, next) {
    const cur = (RULE_STATE.rule || {})[key];
    if (cur === undefined || cur === null) return true;
    const isNum = typeof cur === 'number' || typeof next === 'number';
    if (isNum) {
      const a = Number(cur);
      const b = Number(next);
      if (!isNaN(a) && !isNaN(b)) return a !== b;
    }
    return String(cur) !== String(next);
  }

  window.applyRuleField = function (key, rawValue, label) {
    const id = RULE_STATE.active;
    if (!id) return;
    // 数值字段要转成数字，字符串字段原样传
    const numeric = ['short_side', 'fps_cap', 'vmaf_every',
                     'skip_factor', 'min_saving', 'custom_cq_av1',
                     'custom_cq_hevc', 'custom_cq_h264'];
    const value = numeric.indexOf(key) >= 0 ? Number(rawValue) : rawValue;

    // 值没变就什么都不做：点了当前已选中的那一项不该点亮"保存"
    if (!ruleValueChanged(key, value)) return;

    call('set_rule_field', id, key, value).then(r => {
      if (!r || !r.ok) {
        if (r && r.rejected) {
          // 选了本机不支持的编码格式：保留界面上这个选择（红色），
          // 只提示不能保存 —— 直接回滚会让人以为自己点错了。
          RULE_STATE.rule = Object.assign({}, RULE_STATE.rule, { [key]: value });
          renderEncoder(RULE_STATE);
          setRuleDirty(true);
          toast(r.message || t('web.rules.unsupported_save'));
          return;
        }
        toast((r && r.message) || t('web.rules.fail_edit'));
        refreshRules();       // 其他错误：回滚成后端的真实值
        return;
      }
      // 后端只改内存，把它的回包（已夹取过的值）贴回本地状态即可，
      // 不用整包刷新 —— 那样会重排界面，正在操作的控件会失焦。
      RULE_STATE.rule = r.rule;
      // 用后端算出来的脏标记：改回原值时它会返回 false，按钮要熄灭
      setRuleDirty(r.dirty !== false);
      // 值被夹取过要说明，否则用户以为自己填 99999 生效了。
      // **滑条不提示** —— 滑条本身有上下限，拖不出去，
      // 后端返回的 notes 只是"夹到边界"，对用户没有信息量；
      // 而且拖动时每松手一次就提交一次，会连弹好几条。
      // 只有手打数字框（值可能超出合法范围）才值得提示。
      const fromSlider = (key.indexOf('custom_cq_') === 0 && window.__cqFromSlider);
      const isSample = (key === 'sample_positions' || key === 'sample_clips'
                        || key === 'sample_duration');
      if (!fromSlider && r.notes && r.notes.length && !isSample) {
        toast(t('web.rules.adjusted', { detail: r.notes.join(lang() === 'en' ? '; ' : '；') }));
      }
      window.__cqFromSlider = false;
      if (key === 'encoder' || key === 'encoder_mode') {
        renderEncoder(RULE_STATE);
      }
      // 换编码器会改变 CQ 的查表结果，这行必须跟着变
      renderCqInput(r.rule);
      renderQualityHint(r.rule);
      // 输出位置那一行是自己画的（不是原生控件），改完必须主动重绘 ——
      // 否则切了模式、选了目录，下面那行还停在旧内容。
      if (key === 'output_mode' || key === 'output_dir') {
        renderOutputMode(r.rule);
      }
      if (key === 'sample_clips' || key === 'sample_duration'
          || key === 'sample_positions' || key === 'sample_preset') {
        renderSampleBlock(r.rule);
      }
    });
  };

  /* 质量档位分段按钮 */
  document.querySelectorAll('#seg-quality button').forEach(b => {
    b.addEventListener('click', () => {
      window.applyRuleField('quality', b.dataset.value, b.textContent);
    });
  });

  /* 编码格式分段按钮：不可用的项直接拦住，不发请求 */
  document.querySelectorAll('#seg-encoder button').forEach(b => {
    b.addEventListener('click', () => {
      if (b.disabled) return;
      window.applyRuleField('encoder', b.dataset.value, b.textContent);
    });
  });

  /* 新建 / 复制 / 删除 */
  /* ============================================================
     保存 / 取消 / 恢复默认
     ============================================================ */

  /* 保存成功的反馈：规则名那张卡亮一下 + 爆一簇彩片。
     不用浮空 toast —— 那个出现在屏幕底部，和"我按了哪个按钮"离得太远。 */
  function celebrateSaved() {
    const card = document.querySelector('#rule-list .rule-item.active')
      || document.querySelector('#rule-list .rule-item');
    if (!card) return;

    card.classList.remove('just-saved');
    void card.offsetWidth;          // 强制重排，让动画能重复触发
    card.classList.add('just-saved');
    setTimeout(() => card.classList.remove('just-saved'), 900);

    burstConfetti(card);
  }

  /* 从卡片中心往外撒小色片。纯 DOM + CSS 过渡，不引第三方库。 */
  function burstConfetti(card) {
    const box = document.createElement('div');
    box.className = 'confetti-layer';
    const r = card.getBoundingClientRect();
    box.style.left = (r.left + r.width / 2) + 'px';
    box.style.top = (r.top + r.height / 2) + 'px';

    const COLORS = ['#2f7cf6', '#34c77b', '#f5a623', '#ef5b5b',
                    '#a78bfa', '#38bdf8'];
    const N = 18;
    for (let i = 0; i < N; i++) {
      const bit = document.createElement('i');
      const angle = (Math.PI * 2 * i) / N + (Math.random() - 0.5) * 0.5;
      // 半径给点随机，避免看起来像一朵规整的花
      const dist = 46 + Math.random() * 58;
      const dx = Math.cos(angle) * dist;
      const dy = Math.sin(angle) * dist - 16;      // 略微上抛
      const size = 5 + Math.random() * 5;
      bit.style.width = size + 'px';
      bit.style.height = (size * (0.4 + Math.random() * 0.8)) + 'px';
      bit.style.background = COLORS[i % COLORS.length];
      bit.style.setProperty('--dx', dx.toFixed(1) + 'px');
      bit.style.setProperty('--dy', dy.toFixed(1) + 'px');
      bit.style.setProperty('--rot', (Math.random() * 540 - 270).toFixed(0) + 'deg');
      bit.style.animationDelay = (Math.random() * 60).toFixed(0) + 'ms';
      box.appendChild(bit);
    }
    document.body.appendChild(box);
    setTimeout(() => box.remove(), 1100);
  }

  window.VSACT_RULE = {
    new: () => {
      var go = function () {
        call('new_rule', '').then(r => {
          if (!r || !r.ok) { toast((r && r.message) || t('web.rules.fail_new')); return; }
          setRuleDirty(false);
          refreshRules();
        });
      };
      // 有未保存改动就先拦住，免得悄悄丢掉
      if (!RULE_DIRTY) { go(); return; }
      jsConfirm({
        title: t('dialog.discard_changes'),
        body: t('web.rules.confirm_new'),
        okText: t('btn.confirm'),
        danger: true
      }).then(function (ok) { if (ok) go(); });
    },
    clone: () => {
      var go = function () {
        call('clone_rule', RULE_STATE.active, '').then(r => {
          if (!r || !r.ok) { toast((r && r.message) || t('web.rules.fail_clone')); return; }
          setRuleDirty(false);
          refreshRules();
        });
      };
      if (!RULE_DIRTY) { go(); return; }
      jsConfirm({
        title: t('dialog.discard_changes'),
        body: t('web.rules.confirm_clone'),
        okText: t('btn.confirm'),
        danger: true
      }).then(function (ok) { if (ok) go(); });
    },
    del: () => {
      const rule = RULE_STATE.rule || {};
      jsConfirm({
        title: t('dialog.delete_rule'),
        body: t('web.rules.confirm_delete', { name: ruleDisplayName(rule) }),
        okText: t('btn.remove'),
        danger: true
      }).then(function (ok) {
        if (!ok) return;
        VSACT_RULE._doDelete();
      });
    },
    _doDelete: () => {
      call('delete_rule', RULE_STATE.active).then(r => {
        if (!r || !r.ok) { toast((r && r.message) || t('web.rules.fail_delete')); return; }
        setRuleDirty(false);
        refreshRules();
      });
    },
    save: () => {
      const id = RULE_STATE.active;
      if (!id || !RULE_DIRTY) return;
      // 名字和参数一起提交：名字先单独落盘（它有长度限制和重名检查，
      // 失败时不该把参数也一起存进去），成功后再存参数。
      const nameEl = document.getElementById('rule-name');
      const wantName = nameEl ? nameEl.value.trim() : '';
      const origName = ruleDisplayName(RULE_STATE.rule || {});
      const nameStep = (wantName && wantName !== origName)
        ? call('rename_rule', id, wantName).then(nr => {
            if (!nr || !nr.ok) {
              const key = RENAME_MSG[nr && nr.reason];
              toast(key ? t(key) : t('web.rules.fail_rename'));
              // 名字没存进去就把输入框还原，别让用户以为存上了
              if (nameEl) nameEl.value = origName;
              return false;
            }
            return true;
          })
        : Promise.resolve(true);
      nameStep.then(nameOk => {
        if (!nameOk) return;
        call('save_rule', id).then(r => {
        if (!r || !r.ok) {
          toast((r && r.message) || t('web.rules.fail_save'));
          return;
        }
        setRuleDirty(false);
        // 名字可能改过，要刷列表；但不整包重排编辑区，避免输入框失焦
        RULE_STATE.rule = r.rule;
        refreshRules().then(finish => {
          if (!finish) return;
          setRuleDirty(false);
          celebrateSaved();
        });
        });
      });
    },
    cancel: () => {
      if (!RULE_DIRTY) return;
      const id = RULE_STATE.active;
      call('cancel_rule', id).then(r => {
        if (!r || !r.ok) { toast(t('web.rules.fail_cancel')); return; }
        setRuleDirty(false);
        refreshRules();
      });
    },
    restore: () => {
      const rule = RULE_STATE.rule || {};
      const id = RULE_STATE.active;
      const what = rule.builtin
        ? t('web.rules.confirm_restore_default')
        : t('web.rules.confirm_restore_custom', { name: ruleDisplayName(rule) });
      jsConfirm({
        title: t('dialog.confirm'),
        body: what,
        okText: t('btn.confirm'),
        danger: true
      }).then(function (ok) {
        if (!ok) return;
        call('restore_default_rule', id).then(r => {
          if (!r || !r.ok) { toast((r && r.message) || t('web.rules.fail_restore')); return; }
          setRuleDirty(r.dirty !== false);
          refreshRules().then(() => setRuleDirty(r.dirty !== false));
        });
      });
    }
  };

  /* app.js 的 renderTable 在有后端时调这个，直接用快照里的数 */
  function renderStripFromSnapshot() {
    if (lastSnap) renderStrip(lastSnap);
  }
  window.renderStripFromSnapshot = renderStripFromSnapshot;

  /* 统计条：用后端算好的总数，不要前端自己再累加一遍 */
  function renderStrip(snap) {
    // 变量名避开 t：t() 是取词函数，同名会遮蔽它（踩过）
    const totals = snap.totals || {};
    const p = snap.progress || {};
    const set = (id, text) => {
      const el = document.getElementById(id);
      if (el) el.textContent = text;
    };
    // 队列口径优先：合计按"排队 + 正在跑"的任务算，
    // engine.totals 把还没扫的路径也算进去，文件数永远是 0
    const q = (snap.queue && snap.queue.totals) || null;
    const paths = q ? q.paths : (totals.paths || 0);
    const files = q ? q.files : (totals.files || 0);
    const count = document.getElementById('strip-count');
    if (count) {
      count.innerHTML =
        `${t('web.tasks.summary_total')} <b>${paths}</b> ${t('web.tasks.summary_paths')} · <b>${files}</b> ${t('web.tasks.summary_files')}`;
    }
    /* 「可压缩」直接用后端给的 encode，**不要用 files - skip 去减**：
       复用的成品既不在 skip 里、也不是待压，一减就被算成"要压"，
       于是界面显示"可压缩 1"、点开始却什么都不发生（2026-12-11 踩过）。 */
    set('strip-encode', q
      ? (q.encode || 0)
      : (totals.encode || 0));
    set('strip-skip', q ? (q.skip || 0) : (totals.skip || 0));
    set('strip-duration', totals.duration || '—');
    set('strip-size', q ? q.size : (totals.size || '—'));
    set('strip-out', q ? q.estimated : (totals.estimated || '—'));
    set('strip-eta', totals.eta || '—');

    const pct = p.percent || 0;
    const box = document.getElementById('strip-pct');
    if (box) {
      box.querySelector('.done').textContent = p.done || 0;
      box.querySelector('.total').textContent = p.total || 0;
      box.querySelector('.num').textContent = pct;
    }
    const bar = document.getElementById('strip-bar');
    if (bar) bar.style.width = pct + '%';

    // 底行硬件占用：跑任务才有值，空闲一律留空。
    // 不显示 — 也不显示 0%：0% 会被误读成"在跑但没效率"，
    // 一串横杠又显得界面缺了东西。
    // 留空不等于塌陷：b 是定宽的 inline-block，空着也占同样的位置，
    // 整条底栏不会因此跳动。
    const hw = snap.hw || {};
    const setHw = (id, v) => {
      const el = document.getElementById(id);
      if (el) el.textContent = v || '';
    };
    setHw('hw-enc', hw.enc);
    setHw('hw-dec', hw.dec);
    setHw('hw-io', hw.io);
    setHw('hw-speed', hw.speed);

    /* 底栏中段：正在压缩 / 正在采样 */
    renderNowBar(snap);

    // 完成后关机：跟随后端状态（每次触发后后端会自动复位）
    const chk = document.getElementById('opt-shutdown');
    if (chk && typeof snap.auto_shutdown === 'boolean') {
      chk.checked = snap.auto_shutdown;
    }
  }

  /* 完成后关机开关。
     打开时先弹确认框（介绍会做什么），确认后才真正开启；
     勾了「不再提示」就不再弹。取消则开关退回关闭态。 */
  /* 关于页拿到的版本与环境信息，复制报告时要拼进去 */
  let LAST_ABOUT = null;

  /* ============ 关于页 ============
     四个板块里只有后半段需要交互：打开说明、生成反馈包、复制摘要。
     赞助和介绍是纯展示，不需要 JS。 */

  function bindAbout() {
    // ① 版本号：从后端取，不在 HTML 里写死
    call('about_info').then(info => {
      if (!info) return;
      LAST_ABOUT = info;      // 复制报告时要用里面的环境信息
      const label = info.version_label || ('Beta ' + (info.version || ''));
      const side = document.getElementById('side-version');
      if (side) side.textContent = label;
      const main = document.getElementById('about-version');
      if (main) main.textContent = label;
      // 邮箱与 Issue 地址也从后端来，HTML 里不写死
      const to = document.getElementById('about-mail-to');
      if (to && info.mail) to.textContent = info.mail;
      const subj = document.getElementById('about-body-mail');
      if (subj && info.mail) subj.textContent = info.mail;
    });

    // ② 打开使用说明
    const guide = document.getElementById('about-guide-row');
    if (guide && !guide.dataset.bound) {
      guide.dataset.bound = '1';
      guide.addEventListener('click', () => {
        call('open_user_guide').then(r => {
          if (r && !r.ok) toast(r.message || t('web.about.guide_missing'));
        });
      });
    }

    // ③ 类型切换 + 标题 → 主题实时预览
    const seg = document.getElementById('about-type');
    if (seg && !seg.dataset.bound) {
      seg.dataset.bound = '1';
      seg.addEventListener('click', e => {
        const b = e.target.closest('button[data-type]');
        if (!b) return;
        seg.querySelectorAll('button').forEach(x => x.classList.toggle('active', x === b));
        refreshSubject();
      });
    }
    const titleInput = document.getElementById('about-title');
    if (titleInput && !titleInput.dataset.bound) {
      titleInput.dataset.bound = '1';
      titleInput.addEventListener('input', refreshSubject);
      titleInput.addEventListener('keydown', e => {
        if (e.key === 'Enter') e.preventDefault();
      });
    }

    // ④ 复制邮箱地址
    const copyMail = document.getElementById('about-copy-mail');
    if (copyMail && !copyMail.dataset.bound) {
      copyMail.dataset.bound = '1';
      copyMail.addEventListener('click', () => {
        const addr = ((document.getElementById('about-mail-to') || {}).textContent || '').trim();
        if (!addr) return;
        copyText(addr).then(ok => {
          toast(ok ? t('web.about.copy_mail_ok') : t('web.about.copy_fail'));
        });
      });
    }

    // ⑤ 复制问题报告（主操作）
    const compose = document.getElementById('about-compose');
    if (compose && !compose.dataset.bound) {
      compose.dataset.bound = '1';
      compose.addEventListener('click', () => {
        copyText(composeNotice()).then(ok => {
          toast(ok ? t('web.about.compose_ok') : t('web.about.copy_fail'));
        });
      });
    }

    // ⑥ 打开日志目录
    const logs = document.getElementById('about-logs');
    if (logs && !logs.dataset.bound) {
      logs.dataset.bound = '1';
      logs.addEventListener('click', () => call('open_logs'));
    }

    // ⑦ GitHub Issues
    const issueBtn = document.getElementById('about-issue-open');
    if (issueBtn && !issueBtn.dataset.bound) {
      issueBtn.dataset.bound = '1';
      issueBtn.addEventListener('click', () => call('open_issue_page'));
    }

    // 输入或切换类型时刷新预览，用户能看见自己将复制出的全文
    const noteEl = document.getElementById('about-note');
    if (noteEl && !noteEl.dataset.bound) {
      noteEl.dataset.bound = '1';
      noteEl.addEventListener('input', refreshPreview);
    }

    refreshPreview();
    bindSponsorChannels();
  }

  /* 赞助渠道（2026-12-25 v2）。
     下拉里只有两项：扫码打赏（微信 + 支付宝两个码并排）/ GitHub Sponsors（链接）。
     · 扫码打赏：两张二维码并排、平分宽度，微信绿框 / 支付宝蓝框；
       二维码图来自 web_build.py 内联的 window.__SPONSOR_QR。
     · GitHub Sponsors：只显示链接按钮。
     下拉本身用 .select 这套（和设置页一样），但**不走 data-select 委托** ——
     那套会按 data-key 去调 applySetting，赞助不是设置项。这里自己绑。 */
  let SPONSOR_LINKS = { github: '', afdian: '' };
  let SPONSOR_CHANNEL = 'qr';
  /* 三个渠道按钮（微信/支付宝、爱发电、GitHub Sponsors）。
     点哪个显示哪个；爱发电 / GitHub Sponsors 未开通 -> 按钮置灰不可点。
     applyLanguage 会把 [data-i18n] 刷回原文，所以切语言后也要重跑
     renderSponsorChannel()（内容区是 JS 拼的，不归 data-i18n 管）。 */
  function renderSponsorChannel() {
    const box = document.getElementById('sponsor-channels');
    if (!box) return;
    const ch = SPONSOR_CHANNEL || 'qr';
    box.querySelectorAll('.sp-channel').forEach(b => {
      b.classList.toggle('active', b.dataset.channel === ch);
      if (b.classList.contains('disabled')) b.title = t('web.about.sponsor.coming');
    });
    applySponsorChannel(ch);
  }
  window.renderSponsorChannel = renderSponsorChannel;

  function bindSponsorChannels() {
    const box = document.getElementById('sponsor-channels');
    if (!box || box.dataset.bound) return;
    box.dataset.bound = '1';

    box.addEventListener('click', e => {
      const b = e.target.closest('.sp-channel');
      if (!b || b.classList.contains('disabled')) return;
      SPONSOR_CHANNEL = b.dataset.channel || 'qr';
      renderSponsorChannel();
    });

    // 拉一次链接（about_info：github 赞助页地址）并填充两个二维码图
    call('about_info').then(info => {
      if (info) {
        SPONSOR_LINKS.github = info.sponsor_github || '';
        SPONSOR_LINKS.afdian = info.sponsor_afdian || '';
      }
      const qr = window.__SPONSOR_QR || {};
      const wx = document.getElementById('about-qr-wechat');
      const zfb = document.getElementById('about-qr-alipay');
      if (wx && qr.wechat) wx.src = qr.wechat;
      if (zfb && qr.alipay) zfb.src = qr.alipay;
      // 没开通的渠道按钮置灰不可点
      const gh = box.querySelector('.sp-channel[data-channel="github"]');
      if (gh && !SPONSOR_LINKS.github) {
        gh.classList.add('disabled');
        gh.title = t('web.about.sponsor.coming');
      }
      const af = box.querySelector('.sp-channel[data-channel="afdian"]');
      if (af && !SPONSOR_LINKS.afdian) {
        af.classList.add('disabled');
        af.title = t('web.about.sponsor.coming');
      }
      SPONSOR_CHANNEL = 'qr';
      renderSponsorChannel();
    });
  }

  function applySponsorChannel(ch) {
    const qrWrap = document.getElementById('about-qr-box');
    if (!qrWrap) return;
    if (ch === 'github') {
      const link = SPONSOR_LINKS.github || '';
      if (!link) return;
      qrWrap.innerHTML = '<div class="sp-link-wrap">' +
        '<button type="button" class="sp-link" id="sponsor-link-open">' +
        '<svg class="i i-sm"><use href="#i-link"/></svg><span>' +
        escapeHtml(t('web.about.sponsor.open')) + '</span></button>' +
        '<div class="sp-link-url" id="sponsor-link-url">' + escapeHtml(link) + '</div>' +
        '<div class="sp-link-hint">' + escapeHtml(t('web.about.sponsor.hint')) + '</div>' +
        '</div>';
      const b = document.getElementById('sponsor-link-open');
      if (b) b.addEventListener('click', () => call('open_url', link));
      return;
    }
    // 微信/支付宝：恢复两个二维码并排
    qrWrap.innerHTML =
      '<div class="sp-qr-pair" id="sp-qr-pair">' +
        '<div class="sp-qr-card sp-qr-wx"><img id="about-qr-wechat" alt="WeChat QR"></div>' +
        '<div class="sp-qr-card sp-qr-zfb"><img id="about-qr-alipay" alt="Alipay QR"></div>' +
      '</div>';
    const qr = window.__SPONSOR_QR || {};
    const wx = document.getElementById('about-qr-wechat');
    const zfb = document.getElementById('about-qr-alipay');
    if (wx && qr.wechat) wx.src = qr.wechat;
    if (zfb && qr.alipay) zfb.src = qr.alipay;
  }

  /* 当前选中的反馈类型：BUG 或 建议 */
  function currentType() {
    const seg = document.getElementById('about-type');
    const b = seg && seg.querySelector('button.active');
    return (b && b.dataset.type) || 'BUG';
  }

  /* 复制给用户的那段报告。
     第一行是固定格式的标题，收件端靠它自动归类 ——
     【vidslim】【BUG】  或  【vidslim】【建议】
     后面跟用户写的内容，再带一段环境信息（显卡、系统、版本），
     用户不用自己描述机器。 */
  function composeNotice() {
    const note = ((document.getElementById('about-note') || {}).value || '').trim();
    const head = '【vidslim】【' + currentType() + '】';
    const lines = [];
    lines.push(head);
    lines.push('');
    lines.push(note || '（请在此描述问题）');
    lines.push('');
    lines.push('---');
    if (LAST_ABOUT && LAST_ABOUT.version_label) {
      lines.push('版本：' + LAST_ABOUT.version_label);
    }
    if (LAST_ABOUT && LAST_ABOUT.os) lines.push('系统：' + LAST_ABOUT.os);
    if (LAST_ABOUT && LAST_ABOUT.gpu) lines.push('显卡：' + LAST_ABOUT.gpu);
    if (LAST_ABOUT && LAST_ABOUT.encoder) lines.push('编码器：' + LAST_ABOUT.encoder);
    lines.push('');
    lines.push('（如有日志，可把 session.log 一起附上）');
    return lines.join('\n');
  }

  /* 预览区实时更新 */
  function refreshPreview() {
    const el = document.getElementById('about-preview');
    if (el) el.textContent = composeNotice();
  }

  /* ---------- 规则页的 ⓘ 气泡 ----------
     气泡不写在 DOM 里，否则它 224px 的宽度会参与 label（170px）的宽度计算，
     把「跳过处理」这类长标签判成"放不下"（测试报过 10 处）。
     改成悬停时临时创建一个浮层，挂到 body 下用 fixed 定位，移开就删。 */
  var TIP_EL = null;
  var TIP_OWNER = null;

  function ensureTipEl() {
    if (TIP_EL) return TIP_EL;
    var el = document.createElement('div');
    el.className = 'info-pop info-pop-floating';
    document.body.appendChild(el);
    TIP_EL = el;
    return el;
  }

  function showTip(dot) {
    var key = dot.getAttribute('data-tip');
    if (!key) return;
    if (TIP_OWNER === dot && TIP_EL && TIP_EL.style.opacity !== '0') return;
    var el = ensureTipEl();
    el.textContent = t(key);
    el.style.opacity = '0';
    el.style.visibility = 'hidden';
    el.style.display = 'block';

    // 先量尺寸再定位
    var r = dot.getBoundingClientRect();
    var w = el.offsetWidth;
    var h = el.offsetHeight;
    // absolute 定位用页面坐标 = 视口坐标 + 滚动量
    var sx = window.pageXOffset || document.documentElement.scrollLeft || 0;
    var sy = window.pageYOffset || document.documentElement.scrollTop || 0;

    // 定位：**紧贴 ⓘ**，居中于图标。
    // 气泡挂在 body 下（不是 label 的子节点），所以完全不参与任何布局计算
    // —— 之前气泡写进 DOM 时，它 224px 的宽度会把 170px 的 label 判成放不下。
    var left = r.left + r.width / 2 - w / 2;
    left = Math.min(left, window.innerWidth - w - 12);
    left = Math.max(12, left);

    // 垂直：优先上方（离图标近，视线不用跳），上方不够才翻到下方
    var top = r.top - h - 7;
    if (top < 8) top = r.bottom + 7;
    if (top + h > window.innerHeight - 8) {
      top = Math.max(8, window.innerHeight - h - 8);
    }
    left += sx;
    top += sy;

    el.style.left = left + 'px';
    el.style.top = top + 'px';
    el.style.visibility = 'visible';
    el.style.opacity = '1';
    TIP_OWNER = dot;
  }

  function hideTip() {
    if (TIP_EL) {
      TIP_EL.style.opacity = '0';
      TIP_EL.style.display = 'none';
    }
    TIP_OWNER = null;
  }

  function bindInfoDots() {
    // 事件委托：ⓘ 是静态的，但语言切换会重建文字，用委托省得反复绑
    if (document.body.dataset.tipBound) return;
    document.body.dataset.tipBound = '1';

    document.body.addEventListener('mouseover', function (e) {
      var dot = e.target.closest && e.target.closest('.info-dot[data-tip]');
      if (dot) showTip(dot);
    });
    document.body.addEventListener('mouseout', function (e) {
      var dot = e.target.closest && e.target.closest('.info-dot[data-tip]');
      if (dot && !dot.contains(e.relatedTarget)) hideTip();
    });
    // 点在别处或滚动时收起来，避免气泡孤零零挂在那
    document.addEventListener('mousedown', hideTip);
    document.querySelectorAll('.settings-content, .settings-nav').forEach(function (el) {
      el.addEventListener('scroll', hideTip, { passive: true });
    });
  }

  /* 写剪贴板。
     pywebview 的 WebView2 有时不允许 navigator.clipboard（非安全上下文），
     所以留了 execCommand 兜底 —— 那条路旧但稳。 */
  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text)
        .then(() => true)
        .catch(() => legacyCopy(text));
    }
    return Promise.resolve(legacyCopy(text));
  }

  function legacyCopy(text) {
    try {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.cssText = 'position:fixed;left:-9999px;top:0;opacity:0';
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand('copy');
      document.body.removeChild(ta);
      return ok;
    } catch (e) {
      return false;
    }
  }

  /* 启动区的两个开关。
     autostart：失败时（比如启动文件夹没权限）要把开关弹回去并说明原因，
                不能假装开启成功 —— 实际状态以后端检查快捷方式为准。 */
  function bindStartupSwitches() {
    const autoEl = document.getElementById('opt-autostart');
    if (autoEl && !autoEl.dataset.bound) {
      autoEl.dataset.bound = '1';
      autoEl.addEventListener('change', function () {
        const want = autoEl.checked;
        autoEl.disabled = true;
        call('set_setting', 'autostart', want).then(function (r) {
          autoEl.disabled = false;
          if (r && r.ok) {
            if (LAST_CFG) LAST_CFG.autostart = want;
          } else {
            autoEl.checked = !want;
            toast((r && r.message) || t('web.setting.not_saved'));
          }
        }).catch(function () {
          autoEl.disabled = false;
          autoEl.checked = !want;
          toast(t('web.setting.not_saved'));
        });
      });
    }

    const resumeEl = document.getElementById('opt-resume');
    if (resumeEl && !resumeEl.dataset.bound) {
      resumeEl.dataset.bound = '1';
      resumeEl.addEventListener('change', function () {
        const want = resumeEl.checked;
        if (LAST_CFG) LAST_CFG.resume_on_start = want;
        call('set_setting', 'resume_on_start', want).then(function (r) {
          if (!r || !r.ok) {
            resumeEl.checked = !want;
            if (LAST_CFG) LAST_CFG.resume_on_start = !want;
            toast(t('web.setting.not_saved'));
          }
        });
      });
    }
  }

  function bindShutdown() {
    bindShutdownConfirmSwitch();
    bindStartupSwitches();
    // 浮窗两个按钮：取消（只取消这次，不动开关）与立即关机
    const stay = document.getElementById('sd-cancel');
    if (stay && !stay.dataset.bound) {
      stay.dataset.bound = '1';
      stay.addEventListener('click', () => {
        call('cancel_autoshutdown').then(() => {
          const mask = document.getElementById('sd-mask');
          if (mask) mask.classList.remove('show');
        });
      });
    }
    const go = document.getElementById('sd-ok');
    if (go && !go.dataset.bound) {
      go.dataset.bound = '1';
      go.addEventListener('click', () => {
        // 立刻执行，不等倒计时走完。后端到点后本来也会关，
        // 这里只是把等待时间缩到零。
        call('shutdown_now');
      });
    }
    const chk = document.getElementById('opt-shutdown');
    if (!chk || chk.dataset.bound) return;
    chk.dataset.bound = '1';
    chk.addEventListener('change', () => {
      if (!chk.checked) {
        applyShutdown(false);
        return;
      }
      if (shutdownDontAsk()) {
        applyShutdown(true);
        return;
      }
      // 先退回关闭态，确认后再打开，避免弹窗期间界面已经显示"已开启"
      chk.checked = false;
      openShutdownModal();
    });
  }

  /* 「关机确认提示」是否被关掉。
     存后端 runtime.json（设置页能改回来），不再用 localStorage ——
     那个勾一次就再也找不到入口。
     localStorage 只在旧版本残留时读一次，读到就迁过去。 */
  function shutdownDontAsk() {
    if (LAST_CFG && typeof LAST_CFG.shutdown_confirm_skip === 'boolean') {
      return LAST_CFG.shutdown_confirm_skip;
    }
    try {
      if (localStorage.getItem('vidslim.shutdown.dontask') === '1') {
        localStorage.removeItem('vidslim.shutdown.dontask');
        if (typeof VSACT !== 'undefined' && VSACT.saveSetting) {
          VSACT.saveSetting('shutdown_confirm_skip', true);
        }
        return true;
      }
    } catch (e) {}
    return false;
  }

  function openShutdownModal() {
    const m = document.getElementById('shutdown-modal');
    const cb = document.getElementById('shutdown-dontask');
    if (!m) return;
    if (cb) cb.checked = false;
    m.classList.add('show');
  }

  window.closeShutdownModal = function (ok) {
    const m = document.getElementById('shutdown-modal');
    const cb = document.getElementById('shutdown-dontask');
    if (m) m.classList.remove('show');
    if (ok) {
      // 勾了「不再提示」就写进配置，设置页里还能改回来
      if (cb && cb.checked) {
        if (LAST_CFG) LAST_CFG.shutdown_confirm_skip = true;
        if (typeof VSACT !== 'undefined' && VSACT.saveSetting) {
          VSACT.saveSetting('shutdown_confirm_skip', true);
        }
        syncShutdownConfirmSwitch();
      }
      applyShutdown(true);
    } else {
      const chk = document.getElementById('opt-shutdown');
      if (chk) chk.checked = false;
    }
  };

  /* 真正下发开关状态 */
  /* 设置页那个「关机确认提示」开关，跟配置同步 */
  function syncShutdownConfirmSwitch() {
    const el = document.getElementById('opt-shutdown-confirm-skip');
    if (!el) return;
    // 存的是"跳过"，界面上的文案是"先弹出说明"，所以这里取反
    const skip = !!(LAST_CFG && LAST_CFG.shutdown_confirm_skip);
    el.checked = !skip;
  }
  window.syncShutdownConfirmSwitch = syncShutdownConfirmSwitch;

  function bindShutdownConfirmSwitch() {
    const el = document.getElementById('opt-shutdown-confirm-skip');
    if (!el || el.dataset.bound) return;
    el.dataset.bound = '1';
    el.addEventListener('change', function () {
      const skip = !el.checked;
      if (LAST_CFG) LAST_CFG.shutdown_confirm_skip = skip;
      call('set_setting', 'shutdown_confirm_skip', skip).then(function (r) {
        if (!r || !r.ok) {
          el.checked = !el.checked;
          toast(t('web.setting.not_saved'));
        }
      });
    });
  }

  function applyShutdown(on) {
    const chk = document.getElementById('opt-shutdown');
    if (chk) chk.checked = on;
    call('set_auto_shutdown', on).then(r => {
      if (r && !r.ok) {
        if (chk) chk.checked = false;
        toast(r.message || t('web.setting.not_saved'));
      } else if (on) {
        toast(t('web.tasks.shutdown_armed'));
      }
    });
  }

  /* 工具栏：按运行状态切换按钮可用性 */
  function syncToolbar(snap) {
    /* 必须按 id 取，不能用 '.btn.primary' ——
       草稿区的「加入压缩任务」也是 primary，全局选择器会抓到它，
       把它改成"开始压缩"（真实踩过：第一行按钮文案莫名变了）。 */
    const btnStart = document.getElementById('btn-start');
    const btnPause = document.getElementById('btn-pause');
    if (btnStart) {
      // 环境缺 ffmpeg 时禁掉开始（界面照常开，引导去「环境检查」安装）
      const envReady = !snap.env || snap.env.ready !== false;
      btnStart.disabled = (!!snap.running && !snap.paused) || !envReady;
      // 文字在 <span data-i18n> 里，不是裸文本节点
      const label = btnStart.querySelector('span[data-i18n]');
      if (label) {
        label.textContent = snap.paused
          ? t('web.tasks.resume') : t('web.tasks.start');
      }
    }
    if (btnPause) {
      /* 只"没在跑"或"已经暂停"时禁用。
         以前是开关语义（点一下暂停、再点一下继续），禁用了就点不到继续，
         所以只在 !running 时禁。现在暂停和继续是两个按钮：
         暂停中该点主按钮的「继续压缩」，暂停键自身禁用，语义才清楚。 */
      btnPause.disabled = !snap.running || !!snap.paused;
    }
    syncSideStatus(snap);
  }

  /* 侧栏底部的两行状态灯：由快照驱动（2026-12-28 起，原来是写死的静态文案）。
     · 运行状态：running 时绿点 +「正在压缩中」，否则灰点 +「未开始压缩」
       （暂停也属于「没在压缩」—— 没有文件在跑，灯不该亮），
     · 睡眠状态：sleep_blocked（power.is_active()）时绿点 +「已阻止睡眠」，
       否则灰点 +「压缩时阻止睡眠」（表示这个功能会随压缩开启，现在未生效）。
     文字和点的颜色都由 JS 写，所以 <span> 不能带 data-i18n（否则切语言时
     applyLanguage 会把 textContent 覆盖回静态中文）。 */
  function syncSideStatus(snap) {
    const running = !!snap.running;
    const blocked = !!snap.sleep_blocked;
    const rDot = document.getElementById('side-run-dot');
    const rTxt = document.getElementById('side-run-text');
    const sDot = document.getElementById('side-sleep-dot');
    const sTxt = document.getElementById('side-sleep-text');
    if (rDot) rDot.classList.toggle('off', !running);
    if (rTxt) {
      rTxt.textContent = running ? t('web.tasks.running') : t('web.tasks.idle');
      rTxt.title = '';
    }
    if (sDot) sDot.classList.toggle('off', !blocked);
    if (sTxt) {
      sTxt.textContent = blocked ? t('web.tasks.sleep_off')
                                 : t('web.tasks.sleep_idle');
      sTxt.title = '';
    }
  }

  function refreshOpenReport() {
    if (!HAS_BACKEND || !window.pywebview.api) return;
    const rf = window.reportFor;
    // reportFor 可能是路径字符串（老入口）或 {path, taskId}（任务入口）
    const path = (rf && typeof rf === 'object') ? rf.path : rf;
    const tid = (rf && typeof rf === 'object') ? (rf.taskId || '') : '';
    window.pywebview.api.report_rows(path, tid).then(res => {
      if (res && res.ok && typeof renderReportData === 'function') {
        renderReportData(res);
      }
    });
  }

  /* ============================================================
     操作：界面 → Python
     ============================================================ */

  const api = () => (window.pywebview && window.pywebview.api) || null;

  function call(method, ...args) {
    const a = api();
    if (!a || !a[method]) return Promise.resolve(null);
    /* 调试通道埋点：这里是所有后端方法的唯一入口，包一层就全覆盖。
       默认关着时 tapStart 返回 0，下面几个 if 直接跳过，开销可以忽略。 */
    const tap = (window.VSDebugTap && window.VSDebugTap.apiCall)
      ? window.VSDebugTap : null;
    const t0 = tap ? Date.now() : 0;
    if (tap && method === 'debug_tap_push') {
      /* 通道自己推事件这一步不打点，否则每 200ms 刷一条，
         真问题会被自己的日志淹掉 */
      return a[method](...args).catch(() => null);
    }
    return a[method](...args).then(res => {
      if (tap) tap.apiCall(method, args, Date.now() - t0, true, res);
      return res;
    }).catch(err => {
      if (tap) tap.apiCall(method, args, Date.now() - t0, false,
                           String(err && err.message || err));
      console.error('[VS] ' + method + ' failed', err);
      return null;
    });
  }

  /* 加一条路径，返回后端结果。抽出来是因为子目录窗也要用。 */
  function addOne(p) {
    return call('add_folder', p);
  }

  /* 把一组文件夹路径收进草稿区：逐个子目录探测 → 需要时合并弹窗挑 →
     加草稿。点「添加文件夹」和拖拽文件夹都走这里，保证行为一致。 */
  function ingestFolders(paths) {
    var ok = 0, msgs = [];

    // 第一步：把所有路径都探一遍。
    // 以前是"探一个弹一个"，选了 3 个带子目录的文件夹就得连续关 3 个窗，
    // 用户不知道后面还有几个。现在先探完，需要挑的**合并成一份**一次弹。
    var probes = [];
    var chain = Promise.resolve();
    paths.forEach(function (p) {
      chain = chain.then(function () {
        return call('probe_subdirs', p).then(function (probe) {
          probes.push({ path: p, probe: probe || {} });
        });
      });
    });

    return chain.then(function () {
      var needPick = probes.filter(function (x) {
        return x.probe && x.probe.needs_pick;
      });
      var plain = probes.filter(function (x) {
        return !(x.probe && x.probe.needs_pick);
      });

      // 整棵树（含根层）都没有视频 → 空文件夹 / 无视频可压。
      // 直接红字提示，不创建路径行、不弹子目录窗。
      var empties = plain.filter(function (x) {
        return x.probe && x.probe.empty;
      });
      plain = plain.filter(function (x) {
        return !(x.probe && x.probe.empty);
      });
      if (empties.length) {
        notify(t('dropfiles.no_video_here'), 'err');
      }

      // 不需要挑的直接加
      var c2 = Promise.resolve();
      plain.forEach(function (x) {
        c2 = c2.then(function () {
          return addOne(x.path).then(function (r) {
            if (r && r.ok) ok += 1;
            else if (r && r.message) msgs.push(r.message);
          });
        });
      });

      return c2.then(function () {
        if (!needPick.length) return null;

        // 需要挑的合并成一个弹窗（多根目录时按根分组、可折叠）
        var merged = mergeProbes(needPick);
        return openSubPick(merged).then(function (chosen) {
          if (!chosen || !chosen.length) return null;
          return call('add_folders', chosen).then(function (r) {
            if (!r) return;
            ok += (r.added || 0);
            if (r.skipped) msgs.push(t('web.drafts.skipped_n', { n: r.skipped }));
          });
        });
      });
    }).then(function () {
      if (msgs.length === 1) toast(msgs[0]);
      else if (msgs.length > 1) toast(msgs[0] + ' 等 ' + msgs.length + ' 项无法添加');
      if (ok > 1) toast(t('web.drafts.added_many', { n: ok }));
    });
  }

  /* ---------- 选子目录弹窗 ----------
     弹窗数据来自 probe_subdirs：
       dirs: [{path, name, rel, count, size, current}]
     勾选后每个被勾的目录各加一条路径。 */
  var SUBPICK = { data: null, chosen: {}, expanded: {}, resolve: null };

  /* 把多个根目录的探测结果合成一份，供弹窗一次显示。
     结果里 roots = [{root, dirs:[...]}]，顺序跟用户选的顺序一致。

     为什么要合并：一次选 3 个带子目录的文件夹时，以前是依次弹 3 个窗，
     用户不知道还有几个在后面。合并后一次看完，还能跨根全选。 */
  function mergeProbes(items) {
    var roots = items.map(function (x) {
      return {
        root: x.probe.root,
        dirs: (x.probe.dirs || []).map(function (d) {
          return Object.assign({}, d, { _root: x.probe.root });
        })
      };
    });
    return {
      multi: roots.length > 1,
      roots: roots,
      // 兼容单根的老结构
      root: roots.length === 1 ? roots[0].root : '',
      dirs: roots.length === 1 ? roots[0].dirs : []
    };
  }

  function fmtSize(bytes) {
    var b = Number(bytes) || 0;
    if (b >= 1073741824) return (b / 1073741824).toFixed(1) + ' GB';
    if (b >= 1048576) return (b / 1048576).toFixed(1) + ' MB';
    if (b >= 1024) return (b / 1024).toFixed(0) + ' KB';
    return b + ' B';
  }

  function openSubPick(data) {
    SUBPICK.data = data;
    SUBPICK.chosen = {};
    SUBPICK.expanded = {};

    var roots = data.roots || [{ root: data.root, dirs: data.dirs || [] }];

    // 默认只展开第一个根，其余折叠 —— 三个片库同时铺开太长，看不出重点；
    // 展开第一个能让人立刻明白"这里面有东西可以选"。
    roots.forEach(function (r, i) {
      SUBPICK.expanded[r.root] = (i === 0);
    });

    // 默认全勾（含折叠起来的组）：用户点"添加文件夹"的本意通常是"都要"，
    // 折叠只是视觉收起，不代表不选。
    roots.forEach(function (r) {
      (r.dirs || []).forEach(function (d) { SUBPICK.chosen[d.path] = true; });
    });

    var rootEl = document.getElementById('subpick-root');
    if (rootEl) {
      if (roots.length > 1) {
        rootEl.textContent = data.multi
          ? t('subpick.roots_n', { n: roots.length })
          : roots[0].root;
      } else {
        rootEl.textContent = roots[0].root || '';
      }
    }

    renderSubPick();
    var mask = document.getElementById('subpick-modal');
    if (mask) mask.classList.add('show');

    return new Promise(function (resolve) {
      SUBPICK.resolve = resolve;
    });
  }

  /* 渲染一层目录（一个根目录下的）。返回 HTML 片段。
     单根时不出分组标题，直接铺列表；多根时每个根带一个可折叠的标题行。 */
  function renderOneRoot(r, idx, multi) {
    var dirs = r.dirs || [];
    var expanded = !!SUBPICK.expanded[r.root];
    var checkedCount = dirs.filter(function (d) { return SUBPICK.chosen[d.path]; }).length;

    var html = [];

    if (multi) {
      // 根目录标题：点击折叠/展开。父目录视觉上要跟"可勾选的子项"明显不同，
      // 所以标题用底色块 + 箭头，条目行是普通行。
      html.push(
        '<div class="subpick-rootrow' + (expanded ? ' open' : '') + '"' +
        ' data-root="' + escAttr(r.root) + '">' +
        '<span class="subpick-caret">' + (expanded ? '▾' : '▸') + '</span>' +
        '<span class="subpick-rootname" title="' + escAttr(r.root) + '">' +
        escHtml(r.root) + '</span>' +
        '<span class="subpick-rootmeta">' +
        t('subpick.root_summary', { n: checkedCount, total: dirs.length }) +
        '</span></div>');

      if (!expanded) return html.join('');
    }

    // 一个根下：补上路径上缺的父目录作为分组行，撑出层级
    var present = {};
    dirs.forEach(function (d) { present[d.rel === '.' ? '' : d.rel] = d; });

    var nodes = [];
    var seenGroup = {};

    dirs.forEach(function (d) {
      var segs = d.rel === '.' ? [] : d.rel.split(/[\\/]/);
      for (var i = 1; i < segs.length; i++) {
        var key = segs.slice(0, i).join('/');
        if (!present[key] && !seenGroup[key]) {
          seenGroup[key] = true;
          nodes.push({
            group: true, segs: segs.slice(0, i), depth: i,
            parent: segs.slice(0, i - 1).join('/'),
            name: segs[i - 1], isLast: true
          });
        }
      }
      nodes.push({
        group: false, d: d, segs: segs, depth: segs.length,
        parent: segs.slice(0, -1).join('/'),
        name: segs.length ? segs[segs.length - 1] : d.name,
        isLast: true
      });
    });

    var lastOf = {};
    nodes.forEach(function (n) { lastOf[n.parent] = n; });
    nodes.forEach(function (n) { n.isLast = (lastOf[n.parent] === n); });

    var byKey = {};
    nodes.forEach(function (n) { byKey[n.segs.join('/')] = n; });

    function prefixOf(n) {
      if (!n.depth) return '';
      var out = '';
      for (var i = 0; i < n.depth - 1; i++) {
        var ancestorKey = n.segs.slice(0, i + 1).join('/');
        var anc = byKey[ancestorKey];
        out += (anc && !anc.isLast) ? '│  ' : '   ';
      }
      out += n.isLast ? '└─ ' : '├─ ';
      return out;
    }

    nodes.forEach(function (n, i) {
      var pre = prefixOf(n);
      var preHtml = pre ? '<span class="subpick-tree">' + pre + '</span>' : '';

      // 父目录自己没有视频：显示但禁用勾选，用不同样式区分
      if (n.group) {
        html.push(
          '<div class="subpick-item subpick-group">' +
          '<input type="checkbox" disabled>' +
          preHtml +
          '<span class="subpick-name" title="' + t('subpick.no_video_here') + '">' +
          escHtml(n.name) + '</span>' +
          '<span class="subpick-meta">' + t('subpick.no_video') + '</span>' +
          '</div>');
        return;
      }

      var d = n.d;
      var checked = SUBPICK.chosen[d.path] ? ' checked' : '';
      var cur = d.current
        ? '<span class="subpick-cur">' + t('subpick.current') + '</span>' : '';
      html.push(
        '<label class="subpick-item' + (d.current ? ' is-current' : '') + '"' +
        ' data-path="' + escAttr(d.path) + '">' +
        '<input type="checkbox"' + checked + '>' +
        preHtml +
        '<span class="subpick-name" title="' + escAttr(d.path) + '">' +
        escHtml(d.name) + '</span>' +
        cur +
        '<span class="subpick-meta">' + d.count + ' ' + t('subpick.files') +
        ' · ' + fmtSize(d.size) + '</span>' +
        '</label>');
    });

    return html.join('');
  }

  function renderSubPick() {
    var list = document.getElementById('subpick-list');
    if (!list || !SUBPICK.data) return;

    var roots = SUBPICK.data.roots ||
      [{ root: SUBPICK.data.root, dirs: SUBPICK.data.dirs || [] }];
    var multi = roots.length > 1;

    var html = [];
    roots.forEach(function (r, idx) {
      html.push(renderOneRoot(r, idx, multi));
    });
    list.innerHTML = html.join('');

    // 勾选：事件委托，几百条逐个绑监听太慢
    list.onchange = function (e) {
      var cb = e.target.closest('input[type=checkbox]');
      if (!cb || cb.disabled) return;
      var item = cb.closest('.subpick-item');
      if (item && item.dataset.path) {
        SUBPICK.chosen[item.dataset.path] = cb.checked;
      }
      updateSubPickCount();
      // 多根时根标题上的计数也要跟着变
      if (SUBPICK.data.roots && SUBPICK.data.roots.length > 1) {
        var rootEl = document.querySelector('.subpick-rootrow');
        refreshRootCounts();
      }
    };

    // 点击根标题：折叠 / 展开
    list.onclick = function (e) {
      var row = e.target.closest('.subpick-rootrow');
      if (!row) return;
      var rk = row.dataset.root;
      SUBPICK.expanded[rk] = !SUBPICK.expanded[rk];
      renderSubPick();
    };

    updateSubPickCount();
  }

  /* 折叠时也要能看到每组选了几个，所以单独刷一次标题上的计数 */
  function refreshRootCounts() {
    var rows = document.querySelectorAll('.subpick-rootrow');
    var roots = SUBPICK.data.roots || [];
    rows.forEach(function (row) {
      var r = roots.filter(function (x) { return x.root === row.dataset.root; })[0];
      if (!r) return;
      var n = (r.dirs || []).filter(function (d) { return SUBPICK.chosen[d.path]; }).length;
      var meta = row.querySelector('.subpick-rootmeta');
      if (meta) meta.textContent =
        t('subpick.root_summary', { n: n, total: (r.dirs || []).length });
    });
  }

  /* 取全部根下的所有目录（多根时跨根统计） */
  function allDirs() {
    var d = SUBPICK.data;
    if (!d) return [];
    if (d.roots) {
      return d.roots.reduce(function (acc, r) { return acc.concat(r.dirs || []); }, []);
    }
    return d.dirs || [];
  }

  function updateSubPickCount() {
    var dirs = allDirs();
    var n = dirs.filter(function (d) { return SUBPICK.chosen[d.path]; }).length;
    var cnt = document.getElementById('subpick-count');
    if (cnt) cnt.textContent = t('subpick.chosen', { n: n, total: dirs.length });
    var all = document.getElementById('subpick-all');
    if (all) {
      all.checked = n === dirs.length && n > 0;
      all.indeterminate = n > 0 && n < dirs.length;
    }
    var ok = document.getElementById('subpick-ok');
    if (ok) ok.disabled = n === 0;
  }

  function escHtml(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function escAttr(s) { return escHtml(s); }

  function closeSubPick(result) {
    var mask = document.getElementById('subpick-modal');
    if (mask) mask.classList.remove('show');
    var fn = SUBPICK.resolve;
    SUBPICK.resolve = null;
    SUBPICK.data = null;
    if (fn) fn(result);
  }

  function bindSubPick() {
    var modal = document.getElementById('subpick-modal');
    if (!modal || modal.dataset.bound) return;
    modal.dataset.bound = '1';

    var closeX = document.getElementById('subpick-x');
    var cancel = document.getElementById('subpick-cancel');
    if (closeX) closeX.addEventListener('click', function () { closeSubPick(null); });
    if (cancel) cancel.addEventListener('click', function () { closeSubPick(null); });

    // 点遮罩空白处关闭 —— 和项目里其他弹窗一致
    modal.addEventListener('click', function (e) {
      if (e.target === modal) closeSubPick(null);
    });

    // 全选 / 反选 / 确定都跨根：多根时用户要能一次性全勾或全不勾
    var all = document.getElementById('subpick-all');
    if (all) all.addEventListener('change', function () {
      allDirs().forEach(function (d) { SUBPICK.chosen[d.path] = all.checked; });
      renderSubPick();
    });

    var inv = document.getElementById('subpick-invert');
    if (inv) inv.addEventListener('click', function () {
      allDirs().forEach(function (d) { SUBPICK.chosen[d.path] = !SUBPICK.chosen[d.path]; });
      renderSubPick();
    });

    var ok = document.getElementById('subpick-ok');
    if (ok) ok.addEventListener('click', function () {
      var paths = allDirs()
        .filter(function (d) { return SUBPICK.chosen[d.path]; })
        .map(function (d) { return d.path; });
      closeSubPick(paths);
    });

    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && modal.classList.contains('show')) closeSubPick(null);
    });
  }

  /* ---------- 队列级磁盘检查 ----------
     时机：点「开始压缩」前、往队列添加任务时。
     这两个时刻人一定在，提示才有意义。

     压缩进行中不再逐任务提示 —— 队列可以很长、压完还会自动关机，
     那时候用户早走了，弹窗只会晾在空椅子上。

     检查按**磁盘**分组（同一盘上的多条路径合起来算），
     因为分开看各自都"够"、合起来却可能写满。 */
  function fmtShortGroups(groups) {
    return groups.map(function (g) {
      return t('web.disk.group', {
        drive: g.drive || '?',
        need: g.need_text,
        free: g.free_text,
        n: g.count
      });
    }).join('\n');
  }

  /* 查一次，空间够就直接执行 next()；不够则弹确认。 */
  function checkDiskThen(next) {
    return call('check_disk_for_queue').then(function (r) {
      var groups = (r && r.groups) || [];
      if (!groups.length) return next();

      if (typeof window.jsConfirm !== 'function') {
        // 极端情况：确认框没加载，别卡死用户，直接放行
        return next();
      }
      return window.jsConfirm({
        title: t('web.disk.title'),
        body: fmtShortGroups(groups),
        okText: t('web.disk.start_anyway'),
        cancelText: t('web.disk.cancel'),
        danger: true
      }).then(function (ok) {
        return ok ? next() : null;
      });
    });
  }

  /* ---------- 窗口拖放：挡住浏览器默认行为 ----------
     没有 preventDefault 的话，把文件夹拖到窗口上会触发 WebView2 的
     默认导航 —— 打开该目录的索引页，整个界面被顶掉。
     真正的路径由 pywebview 的 DOM API 拿（web_app._bind_window_drop），
     这里只管把默认动作拦住。 */
  function initDropGuard() {
    var guard = function (e) {
      e.preventDefault();
      e.stopPropagation();
    };
    window.addEventListener('dragover', guard, false);
    window.addEventListener('drop', guard, false);
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initDropGuard);
  } else {
    initDropGuard();
  }

  /* ---------- 拖入文件 → 「是否直接创建任务」弹窗 ----------
     pywebview 把拖进来的视频文件路径送到这里。弹窗里选规则，
     确定 = 建任务并立刻采样（跳到任务队列），取消 = 什么都不做。 */
  var _dropFiles = null;

  window.openDropFilesModal = function (paths) {
    var mask = document.getElementById('dropfiles-modal');
    if (!mask || !paths || !paths.length) return;
    _dropFiles = paths.slice();

    var cnt = document.getElementById('dropfiles-count');
    if (cnt) {
      // 数字用强调色：先拿文案，把 {n} 替换成 span
      var raw = t('dropfiles.count', { n: '\u0000N\u0000' });
      cnt.innerHTML = escapeHtml(raw).replace('\u0000N\u0000',
        '<span class="dropfiles-n">' + _dropFiles.length + '</span>');
    }
    // 总大小 / 总时长：后端探测，异步填（弹窗先出来，不卡）
    var meta = document.getElementById('dropfiles-meta');
    if (meta) meta.textContent = '';
    if (typeof VSACT !== 'undefined' && VSACT.dropFilesInfo) {
      VSACT.dropFilesInfo(_dropFiles).then(function (r) {
        if (!r || !r.ok || !meta) return;
        var parts = [];
        if (r.size && r.size !== '—') parts.push(r.size);
        if (r.duration && r.duration !== '—') parts.push(r.duration);
        if (parts.length) {
          meta.textContent = t('dropfiles.total_meta', { parts: parts.join(' · ') });
        }
      });
    }

    // 规则下拉：沿用当前选中的规则作为默认项
    var rules = window.RULES || [];
    var cur = (RULE_STATE && RULE_STATE.active) || '';
    if (!cur && rules.length) cur = rules[0].id;
    var menu = document.getElementById('dropfiles-rule-menu');
    if (menu) {
      menu.innerHTML = rules.map(function (r) {
        return '<div class="opt' + (r.id === cur ? ' active' : '') +
          '" data-value="' + escapeHtml(r.id) + '">' +
          escapeHtml(r.name) + '</div>';
      }).join('');
      menu.querySelectorAll('.opt').forEach(function (opt) {
        opt.addEventListener('click', function () {
          menu.querySelectorAll('.opt').forEach(function (o) {
            o.classList.remove('active');
          });
          opt.classList.add('active');
          var lbl = document.getElementById('dropfiles-rule-label');
          if (lbl) lbl.textContent = opt.textContent;
          var box = document.querySelector('#dropfiles-rule-select .select-box');
          if (box) box.classList.remove('is-open');
          menu.classList.remove('is-open');
        });
      });
    }
    var sel = document.getElementById('dropfiles-rule-select');
    if (sel) {
      var box = sel.querySelector('.select-box');
      if (box) box.addEventListener('click', function () {
        var open = menu.classList.toggle('is-open');
        box.classList.toggle('is-open', open);
      });
    }
    var lbl = document.getElementById('dropfiles-rule-label');
    var curRule = rules.find(function (r) { return r.id === cur; });
    if (lbl) lbl.textContent = curRule ? curRule.name : ((rules[0] || {}).name || '');

    mask.classList.add('show');
  };

  window.closeDropFilesModal = function (ok) {
    var mask = document.getElementById('dropfiles-modal');
    if (mask) mask.classList.remove('show');
    if (!ok) { _dropFiles = null; return; }
    var files = _dropFiles;
    _dropFiles = null;
    if (!files || !files.length) return;

    // 取选中规则
    var active = document.querySelector('#dropfiles-rule-menu .opt.active');
    var ruleId = active ? active.dataset.value : '';
    if (!ruleId) {
      var rules = window.RULES || [];
      ruleId = rules.length ? rules[0].id : '';
    }

    // 建任务 + 立刻扫描，然后跳到任务队列
    return call('create_files_task', files, ruleId).then(function (r) {
      if (!r || !r.ok) {
        toast((r && r.message) || t('dropfiles.failed'), 'warn');
        return;
      }
      if (typeof switchView === 'function') switchView('tasks');
    });
  };

  window.VSACT = {
    /* 添加文件夹：系统选择框支持多选，逐个交给后端。

       每个路径先 probe_subdirs 探一下：
         · 下面有含视频的子目录 → 弹窗让用户勾选，不直接加父目录
         · 没有 → 直接加
       这样用户拿到一个大片库时，不用一个一个进文件夹去加。

       一次加多个时，重复/失败的路径只提示一次汇总数，
       不要把 N 条 toast 全弹出来刷屏 */
    addFolder: function () {
      return call('pick_folder').then(res => {
        if (!res) return;
        var paths = res.paths && res.paths.length ? res.paths
          : (res.path ? [res.path] : []);
        if (!paths.length) return;
        return ingestFolders(paths);
      });
    },

    /* 拖拽文件夹进窗口（pywebview 的 drop 回调把它调到这里）。
       与「添加文件夹」走同一条路：子目录探测 → 需要时弹选择框 → 加草稿。 */
    onFoldersDropped: function (paths) {
      if (typeof switchView === 'function') switchView('drafts');
      if (!paths || !paths.length) return;
      ingestFolders(paths);
    },

    /* 拖拽视频文件进窗口：弹「是否直接创建任务」框。 */
    onFilesDropped: function (paths) {
      if (!paths || !paths.length) return;
      if (typeof openDropFilesModal === 'function') {
        openDropFilesModal(paths);
      }
    },

    /* 拖放被拒绝（混合拖文件夹+文件、或文件跨了文件夹）。弹提示，
       否则用户拖了没反应，不知道为什么。 */
    onDropRejected: function (kind) {
      var map = {
        multi_folder: 'dropfiles.multi_folder',
        not_video: 'dropfiles.not_video',
        mixed: 'dropfiles.mixed'
      };
      var key = map[kind] || 'dropfiles.mixed';
      if (typeof notify === 'function') notify(t(key), 'err');
    },

    refreshChecked: function () {
      return call('refresh_checked').then(r => {
        if (r && r.message) toast(r.message);
      });
    },

    /* 开始压缩前先查磁盘。人一定在（是他点的），所以这时候提醒才有意义。
       不够就弹确认框：确认 = 照常开始，取消 = 什么都不做
       （任务仍留在队列里，用户可以去清点文件再回来点开始）。 */
    start: function () {
      /* 暂停中按主按钮 = 继续，不走 start。
         start() 会重置批次（done_count / started_at），中途接着跑
         会把进度条清零。按钮文案在 syncToolbar 里已经换成「继续压缩」。 */
      if (window.LAST_SNAP && window.LAST_SNAP.paused) {
        return call('resume');
      }
      return checkDiskThen(function () { return call('start'); });
    },
    /* 只暂停，不做切换。恢复走 start()（它内部按 paused 分流到 resume）。 */
    pause: function () { return call('pause'); },

    removeFolder: function (path) {
      return call('remove_folder', path);
    },

    setRule: function (path, ruleId) {
      return call('set_rule', path, ruleId);
    },

    /* ---- 草稿区与任务队列 ---- */

    setDraftRule: function (path, ruleId) {
      return call('set_draft_rule', path, ruleId);
    },

    enqueueDraft: function (path) {
      return call('enqueue_draft', path);
    },

    /* 全部加入压缩任务：先把草稿区里所有「待加入」的路径一起送进扫描。
       防误点：先弹确认框，确认后才发请求；没有可加入的路径时只提示。
       结果汇总成一条 toast（成功 N 条 / 跳过 M 条），不逐条弹。 */
    enqueueAllDrafts: function () {
      var q = (window.LAST_SNAP && window.LAST_SNAP.queue) || {};
      var pending = (q.drafts || []).filter(function (d) {
        return d.state !== 'scanning';
      });
      if (!pending.length) {
        toast(t('web.drafts.enqueue_all_none') || t('web.drafts.enqueue_failed'), 'info');
        return Promise.resolve(null);
      }
      var ask = (typeof jsConfirm === 'function')
        ? jsConfirm({
            title: t('web.drafts.enqueue_all'),
            body: t('web.drafts.enqueue_all_confirm'),
            okText: t('btn.confirm'),
            cancelText: t('btn.cancel'),
            // 只是批量入队、不是危险操作：主按钮走主题强调色
            primary: true
          })
        : Promise.resolve(window.confirm(t('web.drafts.enqueue_all_confirm')));
      return ask.then(function (ok) {
        if (!ok) return null;
        return call('enqueue_drafts', pending.map(function (d) { return d.path; }))
          .then(function (r) {
            if (!r || !r.ok) {
              toast((r && r.message) || t('web.drafts.enqueue_failed'), 'err');
              return r;
            }
            var queued = r.queued || 0, skipped = r.skipped || 0;
            if (skipped > 0 && queued === 0) {
              toast(t('web.drafts.enqueue_all_skipped', { n: skipped }), 'warn');
            } else if (skipped > 0) {
              toast(t('web.drafts.enqueue_all_partial', { queued: queued, skipped: skipped }), 'info');
            } else {
              toast(t('web.drafts.enqueue_all_done', { n: queued }), 'ok');
            }
            return r;
          });
      });
    },

    cancelEnqueue: function (path) {
      return call('cancel_enqueue', path);
    },

    removeTask: function (taskId) {
      return call('remove_task', taskId);
    },

    moveTask: function (taskId, delta) {
      return call('move_task', taskId, delta);
    },

    /* 拖拽排序：一次提交整份顺序，比逐条 move 稳 */
    reorderTasks: function (ids) {
      return call('reorder_tasks', ids);
    },

    /* 勾选 = 是否参与排队。没勾选的不执行，也不算磁盘空间 */
    setTaskChecked: function (taskId, checked) {
      return call('set_task_checked', taskId, !!checked);
    },

    rescanTask: function (taskId) {
      return call('rescan_task', taskId);
    },

    /* 重新添加失败视频：把已完成任务里的失败文件重新入队 */
    retryFailedVideos: function (taskId) {
      return call('retry_failed_videos', taskId);
    },

    /* 拖入文件弹窗的摘要：文件数/总大小/总时长（后端探测） */
    dropFilesInfo: function (files) {
      return call('drop_files_info', files);
    },

    /* 无边框窗口拖动：取原点 / 设位置 */
    windowPos: function () {
      return call('window_pos');
    },

    windowMove: function (x, y) {
      return call('window_move', Math.round(x), Math.round(y));
    },

    /* 拖边缩放：取基准矩形 / 按新矩形摆窗口 */
    windowRect: function () {
      return call('window_rect');
    },
    windowResize: function (x, y, w, h, mode) {
      return call('window_resize', Math.round(x), Math.round(y),
                  Math.round(w), Math.round(h), mode || '');
    },

    openFolder: function (path, kind) {
      return call('open_folder', path, kind || 'source');
    },

    openLogs: function () {
      return call('open_logs');
    },

    /* probeMedia=false 只 scandir（几毫秒），true 才跑 ffprobe。
       展开时先要前者，后者在后台补。 */
    folderFiles: function (path, probeMedia) {
      return call('folder_files', path, !!probeMedia);
    },

    openReport: function (path, taskId) {
      return call('report_rows', path, taskId || '');
    },

    /* 批量清理已完成任务。withReports=true 时连该路径的处理报告一起删。
       不可逆，调用方必须先走二次确认。 */
    clearCompleted: function (withReports) {
      return call('clear_completed', !!withReports);
    },

    /* 批量清空待执行页里未勾选的任务。不可逆，调用方必须先走二次确认。 */
    clearUnchecked: function () {
      return call('clear_unchecked');
    },

    /* ---- 调试工具（config.DEBUG_TOOLS 关掉后整块界面消失）---- */
    /* ---- 环境检查（2026-12-27）---- */
    envDownload: function () { return call('env_download'); },
    envRemove: function () { return call('env_remove'); },

    debugInfo: function () { return call('debug_info'); },
    debugMakeReport: function () { return call('debug_make_report'); },

    /* ---- 调试通道（文件轮询，见 vidslim/debugtap.py）----
       前端把操作事件写进 logs\debug\events.jsonl；后端把指令写进
       cmd.json，前端轮询执行后回写 result.json。
       不用网络端口：目录权限跟着文件系统走，不扩大攻击面。 */
    debugTapPoll: function () { return call('debug_tap_poll'); },
    debugTapPush: function (events) { return call('debug_tap_push', events); },
    debugTapResult: function (id, ok, value, err) {
      return call('debug_tap_result', id, !!ok, value, err || '');
    },
    debugTapState: function () { return call('debug_tap_state'); },
    debugTapSet: function (cfg) { return call('debug_tap_set', cfg); },
    debugTapClear: function () { return call('debug_tap_clear'); },
    debugClearReport: function () { return call('debug_clear_report'); },

    loadSettings: function () { return call('settings'); },

    /* ---- 压缩规则页 ---- */
    loadRules: function () { return call('rules'); },
    selectRule: function (id) { return call('select_rule', id); },
    setRuleField: function (id, key, value) {
      return call('set_rule_field', id, key, value);
    },
    newRule: function () { return call('new_rule', ''); },
    cloneRule: function (id) { return call('clone_rule', id, ''); },
    renameRule: function (id, name) { return call('rename_rule', id, name); },
    deleteRule: function (id) { return call('delete_rule', id); },
    saveSetting: function (key, value) { return call('set_setting', key, value); },
    clearData: function (kinds) { return call('clear_data', kinds); },

    /* 窗口按钮：无边框窗口没有系统标题栏，这三下必须接真实操作 */
    winMinimize: function () { return call('win_minimize'); },
    winToggleMax: function () {
      return call('win_toggle_max').then(r => {
        if (r) syncMaxButton(r.maximized);
      });
    },
    winClose: function () { return call('win_close'); }
  };

  /* 最大化按钮的图标要跟着**真实状态**走。
     不能只在点击后切换：窗口从托盘重新显示、被系统快捷键改了状态时，
     按钮会停在错的图标上（踩过：显示"最大化"图标但窗口已经最大化了）。 */
  function syncMaxButton(maximized) {
    const btn = document.getElementById('btn-max');
    if (!btn) return;
    btn.textContent = maximized ? '❐' : '▢';
    btn.title = maximized ? t('win.restore') : t('win.maximize');
  }
  window.syncMaxButton = syncMaxButton;

  /* 主动问一次后端当前状态 */
  window.refreshMaxButton = function () {
    return call('win_is_maximized').then(r => {
      if (r && r.ok) syncMaxButton(r.maximized);
    }).catch(() => {});
  };

  /* 极简提示条：3 秒后自己消失 */
  /* 提示统一走 notify.js 的悬浮通知层（右侧滑入、向上淡出）。
     这里留一个薄壳：老调用点不用一次全改，新代码直接调 notify()。 */
  function toast(text) {
    if (typeof window.notify === 'function') window.notify(text, 'info');
  }
  window.toast = toast;

  /* 后端就绪后立刻要一份数据（页面加载可能早于 api 注入） */
  function loadInitial() {
    bindShutdown();
    bindAbout();
    bindSubPick();
    bindInfoDots();
    bindOutputMode();
    // 先取词表再渲染，否则首屏会先闪一下中文
    call('settings').then(cfg => {
      if (!cfg) return;
      LAST_CFG = cfg;
      // 默认输出位置（安装目录）。规则页显示"未指定目录"时要用它拼路径。
      DEFAULT_OUTPUT_BASE = cfg.app_dir || '';
      loadStrings(cfg.language).then(() => {
        if (typeof applySettingsToUi === 'function') applySettingsToUi(cfg);
        // 首屏也要标「（推荐）」—— applySettingsToUi 之后才不会被覆盖
        markSuggestedConc();
      });
    });
    // 这里原来调 set_checked([]) 把勾选清空。那是旧方案（前端单独维护
    // 一份内存集合）的遗留 —— 现在勾选存在队列任务上，初始化时清掉
    // 等于"一启动就全部取消勾选"，会被算成 0 条待执行（踩过）。
    refreshRules();
    // 启动时问一次窗口状态，让最大化按钮的图标对上 ——
    // 上次退出时是最大化的，启动会恢复成最大化，图标不能还画着"最大化"。
    window.refreshMaxButton();
  }

  function whenReady() {
    const markBackend = () => {
      HAS_BACKEND = true;
      window.__hasBackend = true;
    };
    if (api()) {
      markBackend();
      loadInitial();
      return;
    }
    // pywebview 会在注入完成后派发这个事件
    window.addEventListener('pywebviewready', () => {
      markBackend();
      loadInitial();
    }, { once: true });

    // 兜底：某些版本不派发该事件，轮询几次
    let tries = 0;
    const poll = setInterval(() => {
      tries++;
      if (api()) {
        clearInterval(poll);
        markBackend();
        loadInitial();
      } else if (tries > 40) {
        clearInterval(poll);
      }
    }, 100);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', whenReady);
  } else {
    whenReady();
  }
})();
