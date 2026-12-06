// 首页：上传表单（自动读取时长）、演示种子、删除节次
(function () {
  'use strict';

  const form = document.getElementById('upload-form');
  const fileInput = document.getElementById('video-file');
  const fileMeta = document.getElementById('file-meta');
  const durationInput = document.getElementById('duration-input');
  const hint = document.getElementById('upload-hint');
  const uploadBtn = document.getElementById('upload-btn');
  const seedBtn = document.getElementById('demo-seed-btn');

  function fmtSize(bytes) {
    if (!bytes) return '';
    const units = ['B', 'KB', 'MB', 'GB'];
    let v = bytes, i = 0;
    while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
    return v.toFixed(i === 0 ? 0 : 1) + ' ' + units[i];
  }

  // 选择文件后用离屏 video 读取时长（秒），随表单一起提交
  fileInput.addEventListener('change', function () {
    const file = fileInput.files && fileInput.files[0];
    durationInput.value = '';
    if (!file) { fileMeta.textContent = '尚未选择文件'; return; }
    fileMeta.textContent = '已选择：' + file.name + '（' + fmtSize(file.size) + '），正在读取时长…';
    const url = URL.createObjectURL(file);
    const probe = document.createElement('video');
    probe.preload = 'metadata';
    probe.src = url;
    probe.addEventListener('loadedmetadata', function () {
      if (Number.isFinite(probe.duration) && probe.duration > 0) {
        durationInput.value = probe.duration.toFixed(2);
        fileMeta.textContent = '已选择：' + file.name + '（' + fmtSize(file.size) +
          '）· 时长 ' + probe.duration.toFixed(1) + ' 秒';
      } else {
        fileMeta.textContent = '已选择：' + file.name + '（' + fmtSize(file.size) + '）· 未能读取时长';
      }
      URL.revokeObjectURL(url);
    });
    probe.addEventListener('error', function () {
      fileMeta.textContent = '已选择：' + file.name + '（' + fmtSize(file.size) +
        '）· 浏览器无法解析该视频编码，上传后仍可尝试';
      URL.revokeObjectURL(url);
    });
  });

  form.addEventListener('submit', async function (ev) {
    ev.preventDefault();
    hint.textContent = '';
    if (!fileInput.files || !fileInput.files[0]) {
      hint.textContent = '请先选择本节原片视频。';
      return;
    }
    uploadBtn.disabled = true;
    uploadBtn.textContent = '上传中，请稍候…';
    try {
      const resp = await fetch(form.action, { method: 'POST', body: new FormData(form) });
      const data = await resp.json().catch(() => null);
      if (!resp.ok || !data || !data.quarter) {
        const msg = (data && data.error) || ('上传失败（HTTP ' + resp.status + '）');
        hint.textContent = msg;
        window.toast(msg, 'error', 6000);
        return;
      }
      window.toast('上传完成，正在进入回看页…', 'success', 1200);
      window.location.href = '/quarters/' + data.quarter.id;
    } catch (err) {
      hint.textContent = '网络错误：' + err.message;
      window.toast('上传失败：' + err.message, 'error', 6000);
    } finally {
      uploadBtn.disabled = false;
      uploadBtn.textContent = '上传并进入回看页';
    }
  });

  if (seedBtn) {
    seedBtn.addEventListener('click', async function () {
      seedBtn.disabled = true;
      const oldText = seedBtn.textContent;
      seedBtn.textContent = '正在载入演示数据…';
      try {
        const resp = await fetch('/api/demo/seed', { method: 'POST' });
        const data = await resp.json().catch(() => null);
        if (!resp.ok || !data || !data.quarter_id) {
          window.toast((data && data.error) || '演示数据载入失败', 'error', 6000);
          return;
        }
        window.location.href = '/quarters/' + data.quarter_id;
      } catch (err) {
        window.toast('演示数据载入失败：' + err.message, 'error', 6000);
      } finally {
        seedBtn.disabled = false;
        seedBtn.textContent = oldText;
      }
    });
  }

  document.addEventListener('click', async function (ev) {
    const btn = ev.target.closest('[data-delete-quarter]');
    if (!btn) return;
    const id = btn.getAttribute('data-delete-quarter');
    const title = btn.getAttribute('data-title') || ('#' + id);
    if (!window.confirm('确定删除节次「' + title + '」？\n其标记、证据与上传的视频文件都会一并删除，且不可恢复。')) return;
    btn.disabled = true;
    try {
      const resp = await fetch('/api/quarters/' + id, { method: 'DELETE' });
      if (!resp.ok) throw new Error('HTTP ' + resp.status);
      const item = document.querySelector('.quarter-item[data-id="' + id + '"]');
      if (item) item.remove();
      window.toast('节次已删除', 'success');
      if (!document.querySelector('.quarter-item')) window.location.reload();
    } catch (err) {
      btn.disabled = false;
      window.toast('删除失败：' + err.message, 'error');
    }
  });
})();
