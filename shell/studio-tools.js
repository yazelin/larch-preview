// 本機 Studio：在官方編輯器上多掛一顆「本機工具」按鈕，點了打開 /shell/tools.html（素材、雲端比對與推送）。
// 官方前端一行不改，這支由 serve.py 在 /studio 的頁面最後插進來。
(() => {
  if (document.getElementById('lp-tools-button')) return;
  const btn = document.createElement('button');
  btn.id = 'lp-tools-button';
  btn.type = 'button';
  btn.textContent = '本機工具';
  btn.title = '素材抓回本機、推上 GitHub、跟 Larch 雲端比對與推送';
  Object.assign(btn.style, {
    position: 'fixed', left: '16px', bottom: '72px', zIndex: 2147483000, padding: '6px 12px',
    font: '13px system-ui, sans-serif', borderRadius: '8px', border: '1px solid #d0d0d0',
    background: '#fff', color: '#222', boxShadow: '0 2px 8px rgba(0,0,0,.12)', cursor: 'pointer',
  });
  let layer = null;
  const close = () => { layer?.remove(); layer = null; };
  btn.addEventListener('click', () => {
    if (layer) return close();
    layer = document.createElement('div');
    layer.id = 'lp-tools-layer';
    Object.assign(layer.style, {
      position: 'fixed', inset: '0', zIndex: 2147483001, background: 'rgba(0,0,0,.35)',
      display: 'flex', alignItems: 'center', justifyContent: 'center',
    });
    const frame = document.createElement('iframe');
    frame.src = '/shell/tools.html';
    frame.title = '本機工具';
    Object.assign(frame.style, { width: 'min(720px, 94vw)', height: 'min(640px, 90vh)', border: '0', borderRadius: '12px', background: '#fff' });
    layer.appendChild(frame);
    layer.addEventListener('click', e => { if (e.target === layer) close(); });
    document.body.appendChild(layer);
  });
  addEventListener('message', e => {
    if (e.origin !== location.origin) return;
    if (e.data?.type === 'lp-tools:close') close();
    if (e.data?.type === 'lp-tools:reload') location.reload();
  });
  addEventListener('keydown', e => { if (e.key === 'Escape' && layer) close(); });
  document.body.appendChild(btn);
  // 按「播放」試玩時（.preview-layer 蓋滿畫面）把按鈕收起來，免得擋到遊戲的按鈕
  setInterval(() => { btn.style.display = document.querySelector('.preview-layer') ? 'none' : ''; }, 500);
})();
