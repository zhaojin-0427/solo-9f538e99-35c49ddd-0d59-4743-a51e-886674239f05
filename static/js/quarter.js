// 单节回看页主逻辑：标记录入、整秒时间轴、读数命中区间、圈选复核、证据复播
(function () {
  'use strict';

  const initial = window.__INITIAL__ || {};
  const QID = initial.quarter ? initial.quarter.id : null;
  const API = '/api/quarters/' + QID;

  const KIND_LABEL = { start: '开表', stop: '停表', adjust: '拨表' };

  const state = {
    quarter: initial.quarter || {},
    markers: initial.markers || [],
    evidence: initial.evidence || [],
    slots: [],
    lastSec: Number.isFinite(initial.quarter && initial.quarter.duration)
      ? Math.max(0, Math.ceil(initial.quarter.duration) - 1) : 0,
    duration: (initial.quarter && initial.quarter.duration) || 0,
    intervals: null,
    queryReading: null,
    circle: null,
    range: null,
  };

  // ------------------------------------------------------------- DOM
  const $ = (id) => document.getElementById(id);
  const video = $('video');
  const rangeOverlay = $('range-overlay');
  const curSecEl = $('cur-sec');
  const curReadingEl = $('cur-reading');
  const curModeEl = $('cur-mode');
  const entrySecInput = $('entry-sec-input');
  const syncSecBtn = $('sync-sec-btn');
  const initialRemainingInput = $('initial-remaining-input');
  const saveInitialBtn = $('save-initial-btn');
  const adjustRemainingInput = $('adjust-remaining');
  const markerRuleHint = $('marker-rule-hint');
  const ruler = $('ruler');
  const rulerTicks = $('ruler-ticks');
  const markerTbody = $('marker-tbody');
  const queryReadingInput = $('query-reading');
  const queryBtn = $('query-btn');
  const intervalList = $('interval-list');
  const circleCard = $('circle-card');
  const circleInfo = $('circle-info');
  const segStartRange = $('seg-start-range');
  const segEndRange = $('seg-end-range');
  const segStartNum = $('seg-start-num');
  const segEndNum = $('seg-end-num');
  const segStartLabel = $('seg-start-label');
  const segEndLabel = $('seg-end-label');
  const saveEvidenceBtn = $('save-evidence-btn');
  const cancelCircleBtn = $('cancel-circle-btn');
  const setStartCurrentBtn = $('set-start-current');
  const setEndCurrentBtn = $('set-end-current');
  const confirmedList = $('confirmed-list');
  const pendingList = $('pending-list');
  const confirmedCount = $('confirmed-count');
  const pendingCount = $('pending-count');

  // ------------------------------------------------------------- 工具
  function escapeHtml(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function fmtTime(sec) {
    sec = Math.max(0, Math.floor(Number(sec) || 0));
    return Math.floor(sec / 60) + ':' + String(sec % 60).padStart(2, '0');
  }

  async function apiJSON(url, options) {
    const resp = await fetch(url, options);
    let data = null;
    try { data = await resp.json(); } catch (e) { /* 非 JSON */ }
    if (!resp.ok) {
      const msg = (data && data.error) || ('请求失败（HTTP ' + resp.status + '）');
      const err = new Error(msg);
      err.status = resp.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  function durationSec() {
    return Math.max(1, Number(state.duration) || (state.lastSec + 1));
  }
  function pctT(t) { return (Number(t) / durationSec()) * 100; }

  function slotAtSec(sec) {
    if (!state.slots.length) return null;
    sec = Math.max(0, Math.min(state.lastSec, Number(sec) || 0));
    return state.slots[sec] || null;
  }

  function currentSec() {
    const t = Number(video.currentTime) || 0;
    let s = Math.floor(t);
    if (state.slots.length) s = Math.min(s, state.lastSec);
    return Math.max(0, s);
  }

  function parseWholeSecInput(input) {
    const v = String(input.value || '').trim();
    if (!/^\d+$/.test(v)) return null;
    return parseInt(v, 10);
  }

  // ------------------------------------------------------------- 数据刷新
  async function refreshDetail() {
    const data = await apiJSON(API);
    state.quarter = data.quarter;
    state.markers = data.markers || [];
    state.evidence = data.evidence || [];
    renderMeta();
    renderMarkerTable();
    renderEvidence();
  }

  async function refreshTimeline() {
    const tl = await apiJSON(API + '/timeline');
    state.slots = tl.slots || [];
    state.lastSec = tl.last_sec;
    if (tl.duration) state.duration = tl.duration;
    renderRuler();
    updateFrameReadout(true);
    updateMarkerGuard();
  }

  async function refreshAll() {
    await Promise.all([refreshDetail(), refreshTimeline()]);
  }

  async function requeryIfNeeded() {
    if (state.queryReading == null) return;
    try {
      const data = await apiJSON(API + '/intervals?reading=' + encodeURIComponent(state.queryReading));
      state.intervals = data.intervals || [];
      renderIntervalList();
      renderRuler();
    } catch (e) { /* 静默：用户可重新查询 */ }
  }

  // ------------------------------------------------------------- 元信息
  function renderMeta() {
    const q = state.quarter;
    $('q-title').textContent = q.title || '未命名节次';
    $('q-duration').textContent = '时长 ' + (q.duration ? Number(q.duration).toFixed(1) : '未知') + 's';
    $('q-initial').textContent = q.initial_remaining;
    if (document.activeElement !== initialRemainingInput) {
      initialRemainingInput.value = q.initial_remaining;
    }
    document.title = (q.title || '单节回看') + ' · 篮球技术台';
  }

  saveInitialBtn.addEventListener('click', async function () {
    const raw = String(initialRemainingInput.value || '').trim();
    if (!/^\d+$/.test(raw)) {
      window.toast('开局剩余秒数必须是非负整数', 'error');
      initialRemainingInput.focus();
      return;
    }
    const value = parseInt(raw, 10);
    saveInitialBtn.disabled = true;
    try {
      const data = await apiJSON(API + '/meta', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ initial_remaining: value }),
      });
      state.quarter.initial_remaining = data.quarter.initial_remaining;
      renderMeta();
      await refreshTimeline();
      await requeryIfNeeded();
      updateFrameReadout(true);
      window.toast('开局剩余秒数已保存为 ' + value + 's，计时已按新开局读数重算', 'success', 3200);
    } catch (e) {
      window.toast(e.message, 'error', 5000);
    } finally {
      saveInitialBtn.disabled = false;
    }
  });

  // ------------------------------------------------------------- 标记表
  function renderMarkerTable() {
    if (!state.markers.length) {
      markerTbody.innerHTML = '<tr><td colspan="6" class="table-empty">还没有标记。在视频当前整秒画面上点击「开表 / 停表 / 拨表」录入。</td></tr>';
      return;
    }
    markerTbody.innerHTML = state.markers.map(function (m) {
      const rem = m.kind === 'adjust' ? escapeHtml(m.remaining) + ' 秒' : '—';
      return '<tr data-marker-id="' + m.id + '">' +
        '<td class="sec-cell">' + m.sec + 's</td>' +
        '<td>' + fmtTime(m.sec) + '</td>' +
        '<td><span class="kind-tag kind-' + m.kind + '">' + KIND_LABEL[m.kind] + '</span></td>' +
        '<td>' + rem + '</td>' +
        '<td class="muted small">' + escapeHtml(m.created_at || '') + '</td>' +
        '<td style="text-align:right"><button type="button" class="icon-btn" data-delete-marker="' + m.id +
          '" title="删除该标记">删除</button></td>' +
        '</tr>';
    }).join('');
  }

  markerTbody.addEventListener('click', async function (ev) {
    const btn = ev.target.closest('[data-delete-marker]');
    if (!btn) return;
    const id = btn.getAttribute('data-delete-marker');
    if (!window.confirm('删除这条计时标记？删除后计时区间会按剩余标记重新计算。')) return;
    btn.disabled = true;
    try {
      await apiJSON(API + '/markers/' + id, { method: 'DELETE' });
      window.toast('标记已删除，计时已重算', 'success');
      await refreshAll();
      await requeryIfNeeded();
    } catch (e) {
      btn.disabled = false;
      window.toast(e.message, 'error', 5000);
    }
  });

  // ------------------------------------------------------------- 时间轴
  function chooseTickStep(dur) {
    const candidates = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800];
    for (const c of candidates) if (dur / c <= 12) return c;
    return 3600;
  }

  function renderRuler() {
    const dur = durationSec();
    const step = chooseTickStep(dur);
    ruler.style.setProperty('--tick-step', String(dur / step));

    const parts = [];

    // 命中区间带
    (state.intervals || []).forEach(function (iv, idx) {
      const endT = Math.min(iv.end_sec + 1, dur);
      const left = pctT(iv.start_sec);
      const width = Math.max(0.4, pctT(endT) - left);
      parts.push('<div class="ruler-band hit" data-iv-idx="' + idx + '" ' +
        'style="left:' + left.toFixed(3) + '%;width:' + width.toFixed(3) + '%" ' +
        'title="读数 ' + iv.reading + 's：' + fmtTime(iv.start_sec) + '–' + fmtTime(iv.end_sec) +
        '（' + escapeHtml(iv.origin_label) + '）"></div>');
    });

    // 证据片段带（已确认绿色，待核琥珀色）
    state.evidence.forEach(function (e) {
      const endT = Math.min(e.seg_end + 1, dur);
      const left = pctT(e.seg_start);
      const width = Math.max(0.4, pctT(endT) - left);
      const cls = e.status === 'confirmed' ? 'evidence' : 'evidence pending';
      parts.push('<div class="ruler-band ' + cls + '" style="left:' + left.toFixed(3) +
        '%;width:' + width.toFixed(3) + '%" title="' + (e.status === 'confirmed' ? '已确认证据' : '待核片段') +
        ' 读数 ' + e.query_reading + 's：' + fmtTime(e.seg_start) + '–' + fmtTime(e.seg_end) + '"></div>');
    });

    // 当前圈选片段
    if (state.circle) {
      const c = state.circle;
      const endT = Math.min(c.segEnd + 1, dur);
      const left = pctT(c.segStart);
      const width = Math.max(0.4, pctT(endT) - left);
      parts.push('<div class="ruler-band circle-band" style="left:' + left.toFixed(3) +
        '%;width:' + width.toFixed(3) + '%" title="正在圈选：' + fmtTime(c.segStart) + '–' + fmtTime(c.segEnd) + '"></div>');
    }

    // 标记刻度
    state.markers.forEach(function (m) {
      const left = pctT(Math.min(m.sec, dur));
      parts.push('<div class="ruler-marker ' + m.kind + '" style="left:' + left.toFixed(3) + '%" ' +
        'title="' + KIND_LABEL[m.kind] + ' @ ' + m.sec + 's' +
        (m.kind === 'adjust' && m.remaining != null ? ' → ' + m.remaining + 's' : '') + '"></div>');
    });

    // 播放头
    parts.push('<div class="ruler-playhead" id="ruler-playhead" style="left:' +
      pctT(Math.min(Number(video.currentTime) || 0, dur)).toFixed(3) + '%"></div>');

    ruler.innerHTML = parts.join('');

    // 刻度文字
    const ticks = [];
    for (let t = 0; t <= dur + 0.001; t += step) {
      const tt = Math.round(t * 100) / 100;
      if (tt > dur + 0.001) break;
      ticks.push('<span class="ruler-tick" style="left:' + pctT(Math.min(tt, dur)).toFixed(3) + '%">' +
        fmtTime(Math.min(tt, dur)) + '</span>');
    }
    rulerTicks.innerHTML = ticks.join('');
  }

  ruler.addEventListener('click', function (ev) {
    const rect = ruler.getBoundingClientRect();
    const t = ((ev.clientX - rect.left) / rect.width) * durationSec();
    const sec = Math.max(0, Math.min(state.lastSec, Math.floor(t)));
    seekToSec(sec);
    entrySecInput.value = sec;
    updateFrameReadout(true);
  });

  function updatePlayhead() {
    const ph = document.getElementById('ruler-playhead');
    if (ph) ph.style.left = pctT(Math.min(Number(video.currentTime) || 0, durationSec())).toFixed(3) + '%';
  }

  // ------------------------------------------------------------- 视频 / 读数
  function seekToSec(sec) {
    video.currentTime = Math.max(0, sec);
    if (video.readyState >= 1) { /* 元数据已加载即可 seek */ }
  }

  function updateFrameReadout(force) {
    const sec = currentSec();
    if (force || curSecEl.textContent !== String(sec)) curSecEl.textContent = sec;
    const slot = slotAtSec(sec);
    if (slot) {
      curReadingEl.textContent = slot.remaining;
      if (slot.running) {
        curModeEl.textContent = '走表中';
        curModeEl.className = 'mode-pill mode-running';
      } else {
        curModeEl.textContent = slot.remaining === 0 ? '已到 0 · 停住' : '停表';
        curModeEl.className = 'mode-pill mode-stopped';
      }
    } else {
      curReadingEl.textContent = '–';
      curModeEl.textContent = '状态未知';
      curModeEl.className = 'mode-pill mode-unknown';
    }
    updateMarkerGuard(sec);
  }

  function updateMarkerGuard(secOverride) {
    const sec = secOverride != null ? secOverride : (parseWholeSecInput(entrySecInput) ?? currentSec());
    const slot = slotAtSec(sec);
    if (slot && slot.running) {
      markerRuleHint.textContent = '第 ' + sec + ' 秒画面正在走表（读数 ' + slot.remaining +
        '）：拨表会被拒绝，请先在该画面录入「停表」。';
      markerRuleHint.style.color = 'var(--warn)';
    } else if (slot && slot.remaining === 0) {
      markerRuleHint.textContent = '计时已到 0 并自动停住：可拨表设置新剩余秒数后再开表。';
      markerRuleHint.style.color = 'var(--warn)';
    } else {
      markerRuleHint.textContent = '拨表只在停表时办理；同一整秒可按操作顺序连续录入「停表 → 拨表」。';
      markerRuleHint.style.color = '';
    }
  }

  syncSecBtn.addEventListener('click', function () {
    entrySecInput.value = currentSec();
    updateMarkerGuard();
    window.toast('已取当前画面整秒：' + currentSec() + 's', 'info', 1400);
  });
  entrySecInput.addEventListener('input', function () { updateMarkerGuard(); });

  video.addEventListener('loadedmetadata', function () {
    if (Number.isFinite(video.duration) && video.duration > 0) {
      state.duration = video.duration;
      renderRuler();
      if (!state.quarter.duration || Math.abs(Number(state.quarter.duration) - video.duration) > 0.5) {
        apiJSON(API + '/meta', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ duration: video.duration }),
        }).then(function (d) { state.quarter.duration = d.quarter.duration; }).catch(function () {});
      }
    }
  });
  video.addEventListener('error', function () {
    window.toast('视频无法在浏览器中播放，请确认上传的是 H.264 编码的 mp4/webm。', 'error', 6000);
  });

  // 轻量渲染循环：播放头 + 区间结束判定
  function loop() {
    updatePlayhead();
    checkRangeEnd();
    requestAnimationFrame(loop);
  }

  // ------------------------------------------------------------- 标记录入
  document.querySelectorAll('[data-marker-kind]').forEach(function (btn) {
    btn.addEventListener('click', function () { addMarker(btn.getAttribute('data-marker-kind')); });
  });

  async function addMarker(kind) {
    const sec = parseWholeSecInput(entrySecInput);
    if (sec == null) {
      window.toast('请在「录入秒数」中填写合法的非负整数整秒', 'error');
      entrySecInput.focus();
      return;
    }
    if (sec > state.lastSec && state.slots.length) {
      window.toast('第 ' + sec + ' 秒超出视频范围（最后整秒为第 ' + state.lastSec + ' 秒）', 'error', 5000);
      return;
    }

    let remaining = null;
    if (kind === 'adjust') {
      const raw = adjustRemainingInput.value.trim();
      if (raw === '') {
        const slot = slotAtSec(sec);
        if (!slot) { window.toast('请填写拨表后的剩余秒数', 'error'); return; }
        remaining = slot.remaining; // 默认取该整秒当前读数
      } else if (!/^\d+$/.test(raw)) {
        window.toast('拨表剩余秒数必须是非负整数', 'error');
        adjustRemainingInput.focus();
        return;
      } else {
        remaining = parseInt(raw, 10);
      }
      // 前端规则预检（服务端仍会强制校验）
      const slot = slotAtSec(sec);
      if (slot && slot.running) {
        window.toast('拨表只能在停表时办理：第 ' + sec + ' 秒仍在走表（读数 ' + slot.remaining +
          '）。请先录入「停表」。', 'error', 6000);
        return;
      }
    }

    const payload = { kind: kind, sec: sec };
    if (kind === 'adjust') payload.remaining = remaining;

    const buttons = document.querySelectorAll('[data-marker-kind]');
    buttons.forEach(function (b) { b.disabled = true; });
    try {
      const data = await apiJSON(API + '/markers', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      window.toast(KIND_LABEL[kind] + '标记已录入 @ ' + fmtTime(sec) +
        (kind === 'adjust' ? '，剩余 ' + data.marker.remaining + 's' : ''), 'success', 2600);
      if (kind === 'adjust') adjustRemainingInput.value = '';
      await refreshAll();
      await requeryIfNeeded();
      // 把视频停在录入的整秒，方便核对
      seekToSec(sec);
      entrySecInput.value = sec;
      updateFrameReadout(true);
    } catch (e) {
      window.toast(e.message, 'error', 6000);
    } finally {
      buttons.forEach(function (b) { b.disabled = false; });
    }
  }

  // ------------------------------------------------------------- 查询命中区间
  queryBtn.addEventListener('click', queryIntervals);
  queryReadingInput.addEventListener('keydown', function (ev) {
    if (ev.key === 'Enter') queryIntervals();
  });

  async function queryIntervals() {
    const raw = queryReadingInput.value.trim();
    if (!/^\d+$/.test(raw)) {
      window.toast('请输入非负整数的剩余秒数', 'error');
      queryReadingInput.focus();
      return;
    }
    const reading = parseInt(raw, 10);
    queryBtn.disabled = true;
    try {
      const data = await apiJSON(API + '/intervals?reading=' + encodeURIComponent(reading));
      state.queryReading = reading;
      state.intervals = data.intervals || [];
      renderIntervalList();
      renderRuler();
      if (!state.intervals.length) {
        window.toast('全片没有读数为 ' + reading + ' 秒的连续画面区间', 'info', 3600);
      } else {
        window.toast('命中 ' + state.intervals.length + ' 个连续画面区间', 'success', 2200);
      }
    } catch (e) {
      window.toast(e.message, 'error', 5000);
    } finally {
      queryBtn.disabled = false;
    }
  }

  function renderIntervalList() {
    if (state.queryReading == null) {
      intervalList.innerHTML = '<div class="placeholder-box">输入一个比赛钟剩余秒数开始查询。</div>';
      return;
    }
    if (!state.intervals.length) {
      intervalList.innerHTML = '<div class="placeholder-box">读数 <b>' + state.queryReading +
        's</b> 在本片没有命中区间。<br>可检查开局剩余秒数与拨表读数是否正确。</div>';
      return;
    }
    intervalList.innerHTML = state.intervals.map(function (iv, idx) {
      return '<div class="interval-card origin-' + iv.origin + '">' +
        '<div class="interval-top">' +
          '<span class="interval-range">' + fmtTime(iv.start_sec) + ' – ' + fmtTime(iv.end_sec) +
            ' <span class="muted small">(' + iv.start_sec + '–' + iv.end_sec + 's)</span></span>' +
          '<span class="interval-reading">读数 ' + iv.reading + 's</span>' +
        '</div>' +
        '<div class="interval-meta"><span class="badge badge-marker">' + escapeHtml(iv.origin_label) +
          '</span><span>连续 ' + iv.slot_count + ' 个整秒</span>' +
          '<span>' + (iv.running_at_start ? '区间起始走表' : '区间起始停表') + '</span></div>' +
        '<div class="interval-actions">' +
          '<button type="button" class="btn btn-primary btn-xs" data-iv-action="play" data-idx="' + idx + '">▶ 回放区间</button>' +
          '<button type="button" class="btn btn-ghost btn-xs" data-iv-action="circle" data-idx="' + idx + '">✂ 圈选片段</button>' +
        '</div>' +
      '</div>';
    }).join('');
  }

  intervalList.addEventListener('click', function (ev) {
    const btn = ev.target.closest('[data-iv-action]');
    if (!btn) return;
    const idx = parseInt(btn.getAttribute('data-idx'), 10);
    const iv = state.intervals[idx];
    if (!iv) return;
    if (btn.getAttribute('data-iv-action') === 'play') {
      playRange(iv.start_sec, iv.end_sec,
        '命中区间回放 · 原读数 ' + iv.reading + 's · ' + fmtTime(iv.start_sec) + '–' + fmtTime(iv.end_sec));
    } else {
      startCircle({
        reading: iv.reading,
        hitStart: iv.start_sec,
        hitEnd: iv.end_sec,
      });
    }
  });

  // ------------------------------------------------------------- 圈选
  function startCircle(spec) {
    state.circle = {
      reading: spec.reading,
      hitStart: spec.hitStart,
      hitEnd: spec.hitEnd,
      segStart: spec.segStart != null ? spec.segStart : spec.hitStart,
      segEnd: spec.segEnd != null ? spec.segEnd : spec.hitEnd,
    };
    circleCard.classList.remove('hidden');
    syncCircleControls();
    renderCircleInfo();
    renderRuler();
    if (typeof circleCard.scrollIntoView === 'function') {
      circleCard.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  }

  function syncCircleControls() {
    const c = state.circle;
    if (!c) return;
    [segStartRange, segEndRange, segStartNum, segEndNum].forEach(function (el) {
      el.min = c.hitStart;
      el.max = c.hitEnd;
    });
    segStartRange.value = c.segStart;
    segEndRange.value = c.segEnd;
    segStartNum.value = c.segStart;
    segEndNum.value = c.segEnd;
    segStartLabel.textContent = c.segStart;
    segEndLabel.textContent = c.segEnd;
  }

  function renderCircleInfo() {
    const c = state.circle;
    if (!c) { circleInfo.innerHTML = ''; return; }
    circleInfo.innerHTML =
      '原读数 <b>' + c.reading + 's</b> · 命中区间 <b>' + fmtTime(c.hitStart) + '–' + fmtTime(c.hitEnd) +
      '</b>（' + c.hitStart + '–' + c.hitEnd + 's，共 ' + (c.hitEnd - c.hitStart + 1) + ' 个整秒）<br>' +
      '当前圈选 <b>' + fmtTime(c.segStart) + '–' + fmtTime(c.segEnd) + '</b>' +
      '（' + c.segStart + '–' + c.segEnd + 's，共 ' + (c.segEnd - c.segStart + 1) + ' 个整秒）';
  }

  function setCircleBoundary(which, rawValue) {
    const c = state.circle;
    if (!c) return;
    let v = parseInt(rawValue, 10);
    if (!Number.isInteger(v)) { syncCircleControls(); return; }
    v = Math.max(c.hitStart, Math.min(c.hitEnd, v));
    if (which === 'start') {
      c.segStart = v;
      if (c.segStart > c.segEnd) c.segEnd = c.segStart;
    } else {
      c.segEnd = v;
      if (c.segEnd < c.segStart) c.segStart = c.segEnd;
    }
    syncCircleControls();
    renderCircleInfo();
    renderRuler();
  }

  segStartRange.addEventListener('input', function () { setCircleBoundary('start', segStartRange.value); });
  segEndRange.addEventListener('input', function () { setCircleBoundary('end', segEndRange.value); });
  segStartNum.addEventListener('change', function () { setCircleBoundary('start', segStartNum.value); });
  segEndNum.addEventListener('change', function () { setCircleBoundary('end', segEndNum.value); });

  setStartCurrentBtn.addEventListener('click', function () {
    if (!state.circle) return;
    setCircleBoundary('start', currentSec());
    window.toast('起秒取当前帧：' + currentSec() + 's', 'info', 1400);
  });
  setEndCurrentBtn.addEventListener('click', function () {
    if (!state.circle) return;
    setCircleBoundary('end', currentSec());
    window.toast('止秒取当前帧：' + currentSec() + 's', 'info', 1400);
  });

  cancelCircleBtn.addEventListener('click', function () {
    state.circle = null;
    circleCard.classList.add('hidden');
    renderRuler();
  });

  saveEvidenceBtn.addEventListener('click', saveEvidence);

  async function saveEvidence() {
    const c = state.circle;
    if (!c) return;
    if (c.segStart > c.segEnd) { window.toast('片段起秒不能晚于止秒', 'error'); return; }
    saveEvidenceBtn.disabled = true;
    saveEvidenceBtn.textContent = '正在按当前计时复核…';
    try {
      const result = await apiJSON(API + '/evidence', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          reading: c.reading,
          hit_start: c.hitStart,
          hit_end: c.hitEnd,
          seg_start: c.segStart,
          seg_end: c.segEnd,
        }),
      });
      if (result.status === 'confirmed') {
        window.toast(result.message, result.duplicate ? 'info' : 'success', 5200);
        state.circle = null;
        circleCard.classList.add('hidden');
      } else {
        window.toast(result.message, 'warn', 8000);
        // 保留圈选面板，方便裁判按提示重新选择
      }
      await refreshDetail();
      renderRuler();
      await requeryIfNeeded();
    } catch (e) {
      window.toast(e.message, 'error', 6000);
    } finally {
      saveEvidenceBtn.disabled = false;
      saveEvidenceBtn.textContent = '保存结果并确认';
    }
  }

  // ------------------------------------------------------------- 证据列表
  function renderEvidence() {
    const confirmed = state.evidence.filter(function (e) { return e.status === 'confirmed'; });
    const pending = state.evidence.filter(function (e) { return e.status === 'pending'; });
    confirmedCount.textContent = confirmed.length;
    pendingCount.textContent = pending.length;

    confirmedList.innerHTML = confirmed.length ? confirmed.map(evidenceCard).join('')
      : '<div class="evidence-empty">暂无已确认证据。查询读数并圈选片段后保存确认。</div>';
    pendingList.innerHTML = pending.length ? pending.map(evidenceCard).join('')
      : '<div class="evidence-empty">没有待核片段。</div>';
  }

  function evidenceCard(e) {
    const isOk = e.status === 'confirmed';
    const actions = isOk ?
      '<button type="button" class="btn btn-primary btn-xs" data-ev-action="replay" data-eid="' + e.id + '">▶ 按原区间复播</button>' +
      '<button type="button" class="btn btn-ghost btn-xs" data-ev-action="reconfirm" data-eid="' + e.id + '">重复确认</button>' +
      '<button type="button" class="btn btn-danger-ghost btn-xs" data-ev-action="delete" data-eid="' + e.id + '">删除</button>'
      :
      '<button type="button" class="btn btn-primary btn-xs" data-ev-action="reselect" data-eid="' + e.id + '">✂ 重新选择片段</button>' +
      '<button type="button" class="btn btn-danger-ghost btn-xs" data-ev-action="delete" data-eid="' + e.id + '">删除</button>';
    const mismatch = !isOk && e.mismatch_text
      ? '<div class="evidence-mismatch">' + escapeHtml(e.mismatch_text) + '</div>' : '';
    const confirmedAt = isOk && e.confirmed_at ? ' · 确认于 ' + escapeHtml(e.confirmed_at) : '';
    return '<div class="evidence-card ' + (isOk ? 'is-confirmed' : 'is-pending') + '" data-eid="' + e.id + '">' +
      '<div class="evidence-head">' +
        '<span class="evidence-title">原读数 ' + e.query_reading + 's · ' + fmtTime(e.seg_start) + '–' + fmtTime(e.seg_end) + '</span>' +
        '<span class="evidence-status ' + e.status + '">' + (isOk ? '已确认' : '待核') + '</span>' +
      '</div>' +
      '<div class="evidence-detail">命中区间 ' + fmtTime(e.hit_start) + '–' + fmtTime(e.hit_end) +
        '（' + e.hit_start + '–' + e.hit_end + 's）· 圈选 ' + e.seg_start + '–' + e.seg_end + 's' + confirmedAt + '</div>' +
      mismatch +
      '<div class="evidence-actions">' + actions + '</div>' +
    '</div>';
  }

  function findEvidence(id) {
    return state.evidence.find(function (e) { return String(e.id) === String(id); });
  }

  document.addEventListener('click', async function (ev) {
    const btn = ev.target.closest('[data-ev-action]');
    if (!btn) return;
    const action = btn.getAttribute('data-ev-action');
    const eid = btn.getAttribute('data-eid');
    const e = findEvidence(eid);
    if (!e) return;

    if (action === 'replay') {
      playRange(e.seg_start, e.seg_end,
        '已确认证据复播 · 原读数 ' + e.query_reading + 's · ' + fmtTime(e.seg_start) + '–' + fmtTime(e.seg_end));
    } else if (action === 'reselect') {
      startCircle({ reading: e.query_reading, hitStart: e.hit_start, hitEnd: e.hit_end });
    } else if (action === 'reconfirm') {
      btn.disabled = true;
      try {
        const result = await apiJSON(API + '/evidence', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            reading: e.query_reading, hit_start: e.hit_start, hit_end: e.hit_end,
            seg_start: e.seg_start, seg_end: e.seg_end,
          }),
        });
        window.toast(result.message, result.duplicate ? 'info' : 'success', 5000);
        await refreshDetail();
      } catch (err) {
        window.toast(err.message, 'error', 5000);
        btn.disabled = false;
      }
    } else if (action === 'delete') {
      if (!window.confirm('删除这条证据记录？')) return;
      try {
        await apiJSON('/api/evidence/' + eid, { method: 'DELETE' });
        window.toast('证据已删除', 'success');
        await refreshDetail();
        renderRuler();
      } catch (err) {
        window.toast(err.message, 'error');
      }
    }
  });

  // ------------------------------------------------------------- 区间回放
  function playRange(a, b, label) {
    const videoDur = Number.isFinite(video.duration) && video.duration > 0 ? video.duration : (b + 1);
    const endTime = Math.min(b + 1, videoDur);
    state.range = { a: a, b: b, end: endTime };
    rangeOverlay.textContent = label || ('回放 ' + fmtTime(a) + '–' + fmtTime(b));
    rangeOverlay.classList.remove('hidden');
    try { video.currentTime = a; } catch (e) { /* ignore */ }
    const p = video.play();
    if (p && typeof p.catch === 'function') p.catch(function () {
      window.toast('浏览器阻止了自动播放，请再次点击回放按钮', 'warn');
    });
  }

  function checkRangeEnd() {
    const r = state.range;
    if (!r || video.paused || video.ended) return;
    if (video.currentTime >= r.end - 0.03) {
      video.pause();
      state.range = null;
      rangeOverlay.classList.add('hidden');
    }
  }

  video.addEventListener('ended', function () {
    state.range = null;
    rangeOverlay.classList.add('hidden');
  });

  // ------------------------------------------------------------- 启动
  renderMeta();
  renderMarkerTable();
  renderEvidence();
  renderRuler();
  updateFrameReadout(true);
  requestAnimationFrame(loop);

  refreshAll().then(function () {
    updateFrameReadout(true);
  }).catch(function (e) {
    window.toast('页面数据加载失败：' + e.message, 'error', 6000);
  });
})();
