// 轻量全局提示：window.toast(message, type='info', timeout=3600)
(function () {
  function ensureRoot() {
    let root = document.getElementById('toast-root');
    if (!root) {
      root = document.createElement('div');
      root.id = 'toast-root';
      root.className = 'toast-root';
      document.body.appendChild(root);
    }
    return root;
  }

  window.toast = function (message, type, timeout) {
    type = type || 'info';
    timeout = timeout == null ? 3800 : timeout;
    const root = ensureRoot();
    const el = document.createElement('div');
    el.className = 'toast ' + (type === 'success' || type === 'warn' || type === 'error' ? type : '');
    el.textContent = message;
    root.appendChild(el);
    if (timeout > 0) {
      setTimeout(function () {
        el.classList.add('out');
        setTimeout(function () { el.remove(); }, 280);
      }, timeout);
    }
    return el;
  };
})();
