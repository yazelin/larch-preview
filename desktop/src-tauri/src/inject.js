// 桌面外殼注入到本機 serve.py 頁面（/studio、預覽、白板）的程式。官方前端一行不改，只在外面包三件事：
// 1. 存檔撞到 409（專案檔在編輯器打開後被外部改過）時，在畫面頂端提示，提供重新整理。
// 2. 把 .zip 拖進視窗就匯入成新專案；其他檔案照常交給編輯器。
// 3. /studio 的白板卡片畫出來後回報給外殼（視窗標題、自我測試用）。
(function () {
  if (window.__lslInjected) return;
  window.__lslInjected = true;
  if (location.protocol !== 'http:' || location.hostname !== '127.0.0.1') return;

  const T = () => window.__TAURI_INTERNALS__;
  const report = (kind, data) => {
    try { if (T()) T().invoke('page_report', { kind, data: data || {} }).catch(() => {}); } catch (e) { /* 外殼不在就算了 */ }
  };

  function banner(text, tone) {
    const old = document.getElementById('lsl-banner');
    if (old) old.remove();
    const d = document.createElement('div');
    d.id = 'lsl-banner';
    d.setAttribute('role', 'alert');
    d.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:2147483647;display:flex;gap:12px;align-items:center;' +
      'justify-content:center;padding:10px 16px;font:14px/1.5 system-ui,"Noto Sans TC",sans-serif;color:#fff;' +
      'background:' + (tone === 'info' ? '#2d5a45' : '#b3261e') + ';box-shadow:0 2px 8px rgba(0,0,0,.25)';
    const span = document.createElement('span');
    span.textContent = text;
    d.appendChild(span);
    if (tone !== 'info') {
      const reload = document.createElement('button');
      reload.textContent = '重新整理';
      reload.style.cssText = 'border:0;border-radius:6px;padding:4px 12px;background:#fff;color:#b3261e;font:inherit;cursor:pointer';
      reload.onclick = () => location.reload();
      d.appendChild(reload);
    }
    const close = document.createElement('button');
    close.textContent = '關閉';
    close.setAttribute('aria-label', '關閉提示');
    close.style.cssText = 'border:1px solid rgba(255,255,255,.6);border-radius:6px;padding:4px 10px;background:transparent;color:#fff;font:inherit;cursor:pointer';
    close.onclick = () => d.remove();
    d.appendChild(close);
    (document.body || document.documentElement).appendChild(d);
    if (tone === 'info') setTimeout(() => d.remove(), 6000);
  }
  window.__lslBanner = banner;

  const origFetch = window.fetch;
  window.fetch = async function (input, init) {
    const res = await origFetch.apply(this, arguments);
    try {
      const url = typeof input === 'string' ? input : (input && input.url) || String(input);
      const method = ((init && init.method) || (input && input.method) || 'GET').toUpperCase();
      if (res.status === 409 && method !== 'GET' && /\/api\/account\/projects\//.test(url)) {
        banner('專案檔在編輯器打開後被外部改過（例如 VS Code 或 agent），這次存檔沒有寫入。重新整理載入最新版再改。', 'error');
        report('conflict', { url });
      }
    } catch (e) { /* 只是提示，不影響原本的回應 */ }
    return res;
  };

  const isZip = (f) => f && /\.zip$/i.test(f.name || '');
  window.addEventListener('drop', async (e) => {
    const files = Array.from((e.dataTransfer && e.dataTransfer.files) || []);
    const zip = files.find(isZip);
    if (!zip || !T()) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    banner('正在匯入 ' + zip.name + '…', 'info');
    try {
      const buf = new Uint8Array(await zip.arrayBuffer());
      await T().invoke('import_zip_bytes', buf, { headers: { 'x-name': encodeURIComponent(zip.name) } });
    } catch (err) {
      banner('匯入失敗：' + (err && err.message ? err.message : err), 'error');
    }
  }, true);

  report('boot', { url: location.href, ipc: !!T() });

  if (location.pathname === '/studio') {
    let tries = 0;
    const timer = setInterval(() => {
      tries += 1;
      const nodes = document.querySelectorAll('.react-flow__node').length;
      if (nodes > 0 || tries > 180) {
        clearInterval(timer);
        report('studio', { nodes, url: location.href });
      }
    }, 500);
  }
})();
