// 本機 Studio：在官方編輯器上多掛一顆「本機工具」按鈕，點了打開 /shell/tools.html（素材、雲端比對與推送）。
// 官方前端一行不改，這支由 serve.py 在 /studio 的頁面最後插進來。
// 外觀照官方左下「回饋｜AI 協助」那顆膠囊（量自實際畫面：半透明米白底、細框、圓角 11、陰影 0 8px 24px），緊貼在它右邊。
(() => {
  if (document.getElementById('lp-tools-button')) return;
  const ICON = '<svg xmlns="http://www.w3.org/2000/svg" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.106-3.105c.32-.322.863-.22.983.218a6 6 0 0 1-8.259 7.057l-7.91 7.91a1 1 0 0 1-2.999-3l7.91-7.91a6 6 0 0 1 7.057-8.259c.438.12.54.662.219.984z"/></svg>';
  const style = document.createElement('style');
  style.textContent = `
    #lp-tools-button { position: fixed; left: 156px; bottom: 14px; z-index: 2147483000; display: inline-flex; align-items: center; gap: 6px;
      height: 40px; padding: 0 14px; border-radius: 11px; border: 1px solid rgba(53, 56, 48, .13); background: rgba(250, 250, 247, .9);
      box-shadow: 0 8px 24px rgba(34, 36, 31, .09); color: rgb(104, 108, 98); cursor: pointer;
      font: 700 11px/1 Inter, "SF Pro Display", var(--larch-cjk-font, "Noto Sans TC"), sans-serif; backdrop-filter: blur(8px); }
    #lp-tools-button:hover { color: #171716; background: #fff; }
    #lp-tools-button:focus-visible { outline: 3px solid #b9b9ff; outline-offset: 2px; }
    #lp-tools-layer { position: fixed; inset: 0; z-index: 2147483001; display: flex; align-items: center; justify-content: center;
      background: rgba(40, 40, 36, .38); animation: lp-tools-in .14s ease-out; }
    #lp-tools-layer iframe { width: min(1060px, 94vw); height: min(720px, 90vh); border: 1px solid #e5e5df; border-radius: 22px; background: #fff;
      box-shadow: 0 38px 110px rgba(10, 10, 8, .34); }
    @keyframes lp-tools-in { from { opacity: 0; } }
    @media (prefers-reduced-motion: reduce) { #lp-tools-layer { animation: none; } }`;
  document.head.appendChild(style);

  const btn = document.createElement('button');
  btn.id = 'lp-tools-button';
  btn.type = 'button';
  btn.innerHTML = ICON + '<span>本機工具</span>';
  btn.title = '素材抓回本機、推上 GitHub、跟 Larch 雲端比對與推送';
  let layer = null;
  const close = () => { layer?.remove(); layer = null; btn.focus(); };
  btn.addEventListener('click', () => {
    if (layer) return close();
    layer = document.createElement('div');
    layer.id = 'lp-tools-layer';
    const frame = document.createElement('iframe');
    frame.src = '/shell/tools.html';
    frame.title = '本機工具';
    layer.appendChild(frame);
    layer.addEventListener('click', e => { if (e.target === layer) close(); });
    document.body.appendChild(layer);
    frame.addEventListener('load', () => frame.focus());
  });
  addEventListener('message', e => {
    if (e.origin !== location.origin) return;
    if (e.data?.type === 'lp-tools:close') close();
    if (e.data?.type === 'lp-tools:reload') location.reload();
  });
  addEventListener('keydown', e => { if (e.key === 'Escape' && layer) close(); });
  document.body.appendChild(btn);
  // 按「播放」試玩時（.preview-layer 蓋滿畫面）把按鈕收起來，免得擋到遊戲的按鈕；
  // 左下官方膠囊寬度會隨語言變，跟著它貼齊
  setInterval(() => {
    btn.style.display = document.querySelector('.preview-layer') ? 'none' : '';
    const pill = document.querySelector('.canvas-community-links');
    if (pill) {
      const r = pill.getBoundingClientRect();
      if (r.width) { btn.style.left = `${Math.round(r.right + 8)}px`; btn.style.bottom = `${Math.round(innerHeight - r.bottom)}px`; }
    }
  }, 500);
})();
