// 桌面外殼注入到主視窗每一頁的程式。官方前端一行不改，只在外面包這幾件事：
// 1. 上方中央一條 Larch 風格的浮動選單（取代 GTK 原生選單列）：專案名選單、編輯／預覽／白板切換；快捷鍵也在這裡接。
// 2. 存檔撞到 409（專案檔在編輯器打開後被外部改過）時，在畫面頂端提示，提供重新整理。
// 3. 把 .zip 拖進視窗就匯入成新專案；其他檔案由外殼讀進來、在原位置重新觸發 drop 交給編輯器（__lslNativeDrop）。
// 4. /studio 的白板卡片畫出來後回報給外殼（視窗標題、自我測試用）。
// 圖示是 lucide-static 1.87.0（ISC），跟官方編輯器同一套；樣式數值量自官方畫面，見 shell/larch-ui.css。
(function () {
  if (window.__lslInjected || window.top !== window) return;   // 只管最外層；iframe 的快捷鍵由 frame-keys.js 轉送
  window.__lslInjected = true;
  const local = location.protocol === 'http:' && location.hostname === '127.0.0.1';
  const launcher = !local && /^(tauri:|https?:\/\/tauri\.localhost)/.test(location.href);
  if (!local && !launcher) return;

  const T = () => window.__TAURI_INTERNALS__;
  const call = (cmd, args) => { try { return T() ? T().invoke(cmd, args || {}) : Promise.reject(new Error('no shell')); } catch (e) { return Promise.reject(e); } };
  const report = (kind, data) => { call('page_report', { kind, data: data || {} }).catch(() => {}); };
  // 頁面上沒接住的錯誤寫進外殼的紀錄（終端機看得到），WebKitGTK 跟 Chrome 行為不同時才查得到原因
  if (local) {
    window.addEventListener('error', (e) => report('error', { message: String(e.message || e), at: (e.filename || '') + ':' + (e.lineno || 0), url: location.pathname }));
    window.addEventListener('unhandledrejection', (e) => report('error', { message: String((e.reason && (e.reason.stack || e.reason.message)) || e.reason), url: location.pathname }));
  }
  const action = (id) => call('menu_action', { id }).catch(() => {});

  const P = {"chevron-down": "<path d=\"m6 9 6 6 6-6\"/>", "square-pen": "<path d=\"M12 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7\"/><path d=\"M18.375 2.625a1 1 0 0 1 3 3l-9.013 9.014a2 2 0 0 1-.853.505l-2.873.84a.5.5 0 0 1-.62-.62l.84-2.873a2 2 0 0 1 .506-.852z\"/>", "play": "<path d=\"M5 5a2 2 0 0 1 3.008-1.728l11.997 6.998a2 2 0 0 1 .003 3.458l-12 7A2 2 0 0 1 5 19z\"/>", "waypoints": "<path d=\"m10.586 5.414-5.172 5.172\"/><path d=\"m18.586 13.414-5.172 5.172\"/><path d=\"M6 12h12\"/><circle cx=\"12\" cy=\"20\" r=\"2\"/><circle cx=\"12\" cy=\"4\" r=\"2\"/><circle cx=\"20\" cy=\"12\" r=\"2\"/><circle cx=\"4\" cy=\"12\" r=\"2\"/>", "house": "<path d=\"M15 21v-8a1 1 0 0 0-1-1h-4a1 1 0 0 0-1 1v8\"/><path d=\"M3 10a2 2 0 0 1 .709-1.528l7-6a2 2 0 0 1 2.582 0l7 6A2 2 0 0 1 21 10v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z\"/>", "file-json": "<path d=\"M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.704.706l3.588 3.588A2.4 2.4 0 0 1 20 8v12a2 2 0 0 1-2 2z\"/><path d=\"M14 2v5a1 1 0 0 0 1 1h5\"/><path d=\"M10 12a1 1 0 0 0-1 1v1a1 1 0 0 1-1 1 1 1 0 0 1 1 1v1a1 1 0 0 0 1 1\"/><path d=\"M14 18a1 1 0 0 0 1-1v-1a1 1 0 0 1 1-1 1 1 0 0 1-1-1v-1a1 1 0 0 0-1-1\"/>", "folder-open": "<path d=\"m6 14 1.5-2.9A2 2 0 0 1 9.24 10H20a2 2 0 0 1 1.94 2.5l-1.54 6a2 2 0 0 1-1.95 1.5H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h3.9a2 2 0 0 1 1.69.9l.81 1.2a2 2 0 0 0 1.67.9H18a2 2 0 0 1 2 2v2\"/>", "clock": "<circle cx=\"12\" cy=\"12\" r=\"10\"/><path d=\"M12 6v6l4 2\"/>", "file-archive": "<path d=\"M13.659 22H18a2 2 0 0 0 2-2V8a2.4 2.4 0 0 0-.706-1.706l-3.588-3.588A2.4 2.4 0 0 0 14 2H6a2 2 0 0 0-2 2v11.5\"/><path d=\"M14 2v5a1 1 0 0 0 1 1h5\"/><path d=\"M8 12v-1\"/><path d=\"M8 18v-2\"/><path d=\"M8 7V6\"/><circle cx=\"8\" cy=\"20\" r=\"2\"/>", "folder": "<path d=\"M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z\"/>", "cloud-upload": "<path d=\"M12 13v8\"/><path d=\"M5 16.75A7 7 0 1 1 15.71 9h1.79a4.5 4.5 0 0 1 1.5 8.742\"/><path d=\"m9 16 3-3 3 3\"/>", "git-branch": "<path d=\"M15 6a9 9 0 0 0-9 9V3\"/><circle cx=\"18\" cy=\"6\" r=\"3\"/><circle cx=\"6\" cy=\"18\" r=\"3\"/>", "refresh-cw": "<path d=\"M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8\"/><path d=\"M21 3v5h-5\"/><path d=\"M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16\"/><path d=\"M8 16H3v5\"/>", "rotate-ccw": "<path d=\"M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8\"/><path d=\"M3 3v5h5\"/>", "keyboard": "<path d=\"M10 8h.01\"/><path d=\"M12 12h.01\"/><path d=\"M14 8h.01\"/><path d=\"M16 12h.01\"/><path d=\"M18 8h.01\"/><path d=\"M6 8h.01\"/><path d=\"M7 16h10\"/><path d=\"M8 12h.01\"/><rect width=\"20\" height=\"16\" x=\"2\" y=\"4\" rx=\"2\"/>", "log-out": "<path d=\"m16 17 5-5-5-5\"/><path d=\"M21 12H9\"/><path d=\"M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4\"/>", "circle-alert": "<circle cx=\"12\" cy=\"12\" r=\"10\"/><line x1=\"12\" x2=\"12\" y1=\"8\" y2=\"12\"/><line x1=\"12\" x2=\"12.01\" y1=\"16\" y2=\"16\"/>", "x": "<path d=\"M18 6 6 18\"/><path d=\"m6 6 12 12\"/>", "loader-circle": "<path d=\"M21 12a9 9 0 1 1-6.219-8.56\"/>", "check": "<path d=\"M20 6 9 17l-5-5\"/>", "wrench": "<path d=\"M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.106-3.105c.32-.322.863-.22.983.218a6 6 0 0 1-8.259 7.057l-7.91 7.91a1 1 0 0 1-2.999-3l7.91-7.91a6 6 0 0 1 7.057-8.259c.438.12.54.662.219.984z\"/>", "message-square": "<path d=\"M22 17a2 2 0 0 1-2 2H6.828a2 2 0 0 0-1.414.586l-2.202 2.202A.71.71 0 0 1 2 21.286V5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2z\" />", "images": "<path d=\"m22 11-1.296-1.296a2.4 2.4 0 0 0-3.408 0L11 16\" /><path d=\"M4 8a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2\" /><circle cx=\"13\" cy=\"7\" r=\"1\" fill=\"currentColor\" /><rect x=\"8\" y=\"2\" width=\"14\" height=\"14\" rx=\"2\" />", "cloud": "<path d=\"M17.5 19H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9\" />", "list": "<path d=\"M3 5h.01\" /><path d=\"M3 12h.01\" /><path d=\"M3 19h.01\" /><path d=\"M8 5h13\" /><path d=\"M8 12h13\" /><path d=\"M8 19h13\" />"};
  const ico = (n, s) => '<svg xmlns="http://www.w3.org/2000/svg" width="' + (s || 16) + '" height="' + (s || 16) + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + P[n] + '</svg>';
  const FONT = 'Inter,"SF Pro Display",var(--larch-cjk-font,"Noto Sans TC"),"Microsoft JhengHei",sans-serif';

  // ---------- 快捷鍵（原生選單列拿掉了，快捷鍵改在頁面接） ----------
  const KEYS = [
    [(e) => e.ctrlKey && e.shiftKey && e.code === 'KeyO', 'launcher'],
    [(e) => e.ctrlKey && !e.shiftKey && e.code === 'KeyO', 'open_file'],
    [(e) => e.ctrlKey && e.code === 'Digit1', 'view_studio'],
    [(e) => e.ctrlKey && e.code === 'Digit2', 'view_play'],
    [(e) => e.ctrlKey && e.code === 'Digit3', 'view_board'],
    [(e) => e.ctrlKey && !e.shiftKey && e.code === 'KeyR', 'reload'],
    [(e) => e.key === 'F12', 'devtools'],
    [(e) => e.ctrlKey && e.code === 'KeyQ', 'quit'],
  ];
  const onKey = (e) => {
    for (const [match, id] of KEYS) {
      if (match(e)) {
        if (launcher && /^view_/.test(id)) return;
        e.preventDefault();
        e.stopPropagation();
        action(id);
        return;
      }
    }
  };
  window.addEventListener('keydown', onKey, true);
  // 焦點在 iframe 裡時，frame-keys.js（注入每個 frame）把快捷鍵轉過來；只收同源 frame 送的
  const KEY_IDS = new Set(KEYS.map((k) => k[1]));
  window.addEventListener('message', (e) => {
    const id = e.data && e.data.lslKey;
    if (!id || !KEY_IDS.has(id) || e.origin !== location.origin) return;
    if (launcher && /^view_/.test(id)) return;
    action(id);
  });

  // 注入時機在頁面最前面，document 可能還沒有任何元素：要動 DOM 的事都排到 DOM 好了再做
  function whenDom(fn) {
    if (document.body) fn();
    else document.addEventListener('DOMContentLoaded', fn, { once: true });
  }
  function css(text) {
    whenDom(() => {
      const s = document.createElement('style');
      s.textContent = text;
      (document.head || document.documentElement).appendChild(s);
    });
  }

  // ---------- 提示（409、匯入中） ----------
  css(`
    #lsl-banner { position: fixed; top: 66px; left: 50%; transform: translateX(-50%); z-index: 2147483647; display: flex; gap: 10px; align-items: center;
      max-width: min(760px, calc(100vw - 32px)); padding: 8px 8px 8px 14px; border-radius: 14px; background: #fff; border: 1px solid #e5e5df;
      box-shadow: 0 14px 40px rgba(24, 24, 20, .16); color: #161615; font: 700 13px/1.5 ${FONT}; }
    #lsl-banner > svg { flex: none; }
    #lsl-banner.is-error > svg { color: #c4321f; }
    #lsl-banner.is-info > svg { animation: lsl-spin 1s linear infinite; }
    #lsl-banner span { flex: 1; }
    #lsl-banner button { flex: none; display: inline-flex; align-items: center; gap: 6px; height: 32px; padding: 0 11px; border-radius: 9px; cursor: pointer;
      font: 700 12px/1 ${FONT}; border: 1px solid #dcdcd7; background: #fff; color: #161615; }
    #lsl-banner button.primary { background: #111210; border-color: #111210; color: #fff; }
    #lsl-banner button.x { width: 32px; padding: 0; justify-content: center; border-color: transparent; color: #666760; }
    #lsl-banner button:hover { background: #efefeb; } #lsl-banner button.primary:hover { background: #2a2b28; }
    @keyframes lsl-spin { to { transform: rotate(360deg); } }
    @media (prefers-reduced-motion: reduce) { #lsl-banner.is-info > svg { animation: none; } }`);

  function banner(text, tone) {
    const old = document.getElementById('lsl-banner');
    if (old) old.remove();
    const d = document.createElement('div');
    d.id = 'lsl-banner';
    d.className = tone === 'info' ? 'is-info' : 'is-error';
    d.setAttribute('role', 'alert');
    d.innerHTML = ico(tone === 'info' ? 'loader-circle' : 'circle-alert', 18) + '<span></span>';
    d.querySelector('span').textContent = text;
    if (tone !== 'info') {
      const reload = document.createElement('button');
      reload.className = 'primary';
      reload.innerHTML = ico('rotate-ccw', 15) + '重新整理';
      reload.onclick = () => location.reload();
      d.appendChild(reload);
    }
    const close = document.createElement('button');
    close.className = 'x';
    close.innerHTML = ico('x', 16);
    close.setAttribute('aria-label', '關閉提示');
    close.onclick = () => d.remove();
    d.appendChild(close);
    (document.body || document.documentElement).appendChild(d);
    if (tone === 'info') setTimeout(() => d.remove(), 6000);
  }
  window.__lslBanner = banner;

  // ---------- 訊息視窗（取代外殼的 GTK 原生訊息框：打不開專案、匯入匯出結果） ----------
  css(`
    #lsl-notice { width: min(480px, calc(100vw - 32px)); padding: 0; border: 1px solid #e5e5df; border-radius: 22px; background: #fff; color: #161615;
      box-shadow: 0 38px 110px rgba(10, 10, 8, .34); font-family: ${FONT}; }
    #lsl-notice::backdrop { background: rgba(40, 40, 36, .38); }
    #lsl-notice .b { display: grid; grid-template-columns: 34px 1fr; gap: 4px 12px; padding: 22px 24px 8px; }
    #lsl-notice .i { grid-row: span 2; width: 34px; height: 34px; border-radius: 9px; display: inline-flex; align-items: center; justify-content: center; background: #111210; color: #fff; }
    #lsl-notice.is-error .i { background: #fdecea; color: #c4321f; }
    #lsl-notice h2 { margin: 6px 0 0; font: 800 16px/1.4 ${FONT}; }
    #lsl-notice p { margin: 0; font: 400 13px/1.7 ${FONT}; color: #33342f; white-space: pre-wrap; word-break: break-word; }
    #lsl-notice .a { display: flex; justify-content: flex-end; padding: 14px 24px 20px; }
    #lsl-notice button { height: 38px; padding: 0 16px; border-radius: 10px; border: 1px solid #111210; background: #111210; color: #fff; font: 700 13px/1 ${FONT}; cursor: pointer; }
    #lsl-notice button:hover { background: #2a2b28; }
    #lsl-notice button:focus-visible { outline: 3px solid #b9b9ff; outline-offset: 2px; }`);
  function notice(kind, title, msg) {
    whenDom(() => {
      const old = document.getElementById('lsl-notice');
      if (old) old.remove();
      const d = document.createElement('dialog');
      d.id = 'lsl-notice';
      d.className = kind === 'error' ? 'is-error' : 'is-info';
      d.innerHTML = '<div class="b"><span class="i">' + ico(kind === 'error' ? 'circle-alert' : 'check', 18) + '</span><h2></h2><p></p></div>'
        + '<div class="a"><button type="button">知道了</button></div>';
      d.querySelector('h2').textContent = title;
      d.querySelector('p').textContent = msg;
      const close = () => { d.close(); d.remove(); };
      d.querySelector('button').onclick = close;
      d.addEventListener('cancel', (e) => { e.preventDefault(); close(); });
      d.addEventListener('keydown', (e) => e.stopPropagation());
      document.body.appendChild(d);
      d.showModal();
      d.querySelector('button').focus();
    });
  }
  window.__lslNotice = notice;

  // ---------- 拖檔進視窗（外殼接到後叫這支，見 lib.rs on_file_drop） ----------
  // WebKitGTK 自己收外部拖進來的檔案時 dataTransfer.files 是空的，所以由外殼接。
  // zip：外殼已經自己在匯入，這裡只收掉頁面的「放開就匯入」提示。
  // 其他檔案：在同一個位置重新觸發 dragenter／dragover／drop，帶真的 File，編輯器照常收。
  window.__lslNativeDrop = function (d) {
    const x = d.x || 0, y = d.y || 0;
    const el = document.elementFromPoint(x, y) || document.body || document.documentElement;
    const dt = new DataTransfer();
    for (const f of d.files || []) {
      const bin = atob(f.b64);
      const u = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i);
      dt.items.add(new File([u], f.name, { type: f.type }));
    }
    const fire = (type) => el.dispatchEvent(new DragEvent(type, { bubbles: true, cancelable: true, composed: true, clientX: x, clientY: y, dataTransfer: dt }));
    if (d.zip) {
      fire('dragleave');
      window.dispatchEvent(new Event('lsl-drop-done'));
      banner('正在匯入 ' + d.zip + '…', 'info');
      return;
    }
    if (d.skipped && d.skipped.length) banner('這些檔案太大，沒有放進去（單檔上限 25 MB）：' + d.skipped.join('、'), 'error');
    if (!dt.files.length) { fire('dragleave'); window.dispatchEvent(new Event('lsl-drop-done')); return; }
    fire('dragenter');
    fire('dragover');
    fire('drop');
    window.dispatchEvent(new Event('lsl-drop-done'));
  };

  if (local) {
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
  }

  // ---------- 浮動選單（只在專案頁；專案清單頁有自己的上方列） ----------
  if (!local || !T()) return;
  // 預覽外框（/）裡按 B 會在同一頁切白板，所以目前在哪個檢視要每次重新看網址
  const onShell = location.pathname === '/';
  const curView = () => location.pathname === '/studio' ? 'studio' : /view=board/.test(location.search) ? 'board' : onShell ? 'play' : '';
  const view = curView();
  css(`
    html.lsl-desktop #lp-tools-button { display: none !important; }
    html.lsl-desktop #controls { display: none !important; }
    /* 回饋截圖的那一瞬間（預覽外框在 body 加 grabbing）把浮動列與提示藏起來，截到的只有作品畫面 */
    body.grabbing #lsl-bar, body.grabbing #lsl-banner, body.grabbing #lsl-menu { visibility: hidden !important; }
    html.lsl-desktop.lsl-board body { background: #f5f5f2 !important; }
    html.lsl-desktop.lsl-board #player { top: 68px !important; height: calc(100% - 68px) !important; }
    #lsl-bar .jump { display: inline-flex; align-items: center; gap: 4px; height: 34px; padding: 0 2px 0 10px; border-radius: 10px; color: #666760; cursor: pointer; }
    #lsl-bar .jump:hover { background: #efefeb; }
    #lsl-bar #jump { -webkit-appearance: none; appearance: none; max-width: 200px; height: 34px; padding: 0 24px 0 2px; border: 0; border-radius: 8px; color: #161615; font: 700 12px/1 ${FONT}; cursor: pointer;
      background: transparent url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23666760' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='m6 9 6 6 6-6'/%3E%3C/svg%3E") no-repeat right 4px center / 15px; }
    #lsl-lib { position: fixed; inset: 0; z-index: 2147483602; display: flex; align-items: center; justify-content: center; background: rgba(40, 40, 36, .38); }
    #lsl-lib iframe { width: min(1180px, 94vw); height: min(860px, 90vh); border: 1px solid #e5e5df; border-radius: 22px; background: #f5f5f2; box-shadow: 0 38px 110px rgba(10, 10, 8, .34); }
    #lsl-lib .close { position: absolute; top: max(5vh, calc(50vh - 430px)); right: max(3vw, calc(50vw - 590px)); margin: 12px; width: 36px; height: 36px; display: grid; place-items: center;
      border: 1px solid #e5e5df; border-radius: 10px; background: #fff; color: #161615; cursor: pointer; }
    #lsl-bar { position: fixed; top: 16px; left: 50%; transform: translateX(-50%); z-index: 2147483600; display: flex; align-items: center; gap: 4px;
      padding: 5px; border-radius: 16px; background: rgba(255, 255, 255, .97); border: 1px solid #e5e5df; box-shadow: 0 10px 26px rgba(24, 24, 20, .10);
      font: 700 12px/1 ${FONT}; color: #161615; }
    #lsl-bar button { display: inline-flex; align-items: center; gap: 6px; height: 34px; padding: 0 10px; border: 0; border-radius: 10px; background: transparent;
      color: #161615; font: inherit; cursor: pointer; white-space: nowrap; }
    #lsl-bar button svg { color: #666760; flex: none; }
    #lsl-bar button:hover { background: #efefeb; }
    #lsl-bar button[aria-pressed="true"] { background: #111210; color: #fff; } #lsl-bar button[aria-pressed="true"] svg { color: #fff; }
    #lsl-bar button:focus-visible, #lsl-menu button:focus-visible { outline: 3px solid #b9b9ff; outline-offset: 1px; }
    #lsl-bar .name { max-width: 220px; overflow: hidden; text-overflow: ellipsis; font-weight: 800; font-size: 13px; }
    #lsl-bar .sep { width: 1px; height: 22px; background: #e5e5df; margin: 0 3px; }
    #lsl-menu { position: fixed; z-index: 2147483601; min-width: 280px; max-width: 360px; padding: 6px; border-radius: 14px; background: #fff; border: 1px solid #e5e5df;
      box-shadow: 0 24px 60px rgba(24, 24, 20, .18); font: 700 13px/1.3 ${FONT}; color: #161615; }
    #lsl-menu button { display: flex; width: 100%; align-items: center; gap: 10px; height: 36px; padding: 0 10px; border: 0; border-radius: 9px; background: transparent;
      color: inherit; font: inherit; text-align: left; cursor: pointer; }
    #lsl-menu button svg { color: #666760; flex: none; }
    #lsl-menu button:hover, #lsl-menu button:focus { background: #efefeb; outline: none; }
    #lsl-menu button:disabled { opacity: .42; cursor: not-allowed; }
    #lsl-menu button span { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    #lsl-menu kbd { font: 600 11px/1 ui-monospace, SFMono-Regular, Menlo, monospace; color: #8a8b84; }
    #lsl-menu .label { padding: 10px 10px 4px; font: 800 11px/1 ${FONT}; color: #8a8b84; }
    #lsl-menu hr { border: 0; border-top: 1px solid #efefeb; margin: 5px 4px; }
    #lsl-bar.compact .views span, #lsl-bar.compact .tools span, #lsl-bar.compact .page > button span { display: none; }
    #lsl-bar.compact #jump { max-width: 120px; }
    #lsl-bar.compact .name { max-width: 120px; }
    #lsl-bar.tight .name, #lsl-bar.tight .proj > svg:last-child { display: none; }`);
  whenDom(() => document.documentElement.classList.add('lsl-desktop'));

  const bar = document.createElement('nav');
  bar.id = 'lsl-bar';
  bar.setAttribute('aria-label', '本機工作室');
  bar.innerHTML = '<button type="button" class="proj" aria-haspopup="menu" aria-expanded="false">' + ico('house', 16) + '<span class="name">專案</span>' + ico('chevron-down', 15) + '</button>' +
    '<span class="sep"></span><span class="views" style="display:flex;gap:2px">' +
    '<button type="button" data-view="studio" title="編輯（Ctrl+1）">' + ico('square-pen', 16) + '<span>編輯</span></button>' +
    '<button type="button" data-view="play" title="預覽播放（Ctrl+2）">' + ico('play', 16) + '<span>預覽</span></button>' +
    '<button type="button" data-view="board" title="白板，唯讀（Ctrl+3）">' + ico('waypoints', 16) + '<span>白板</span></button></span>' +
    (view === 'studio' ? '<span class="sep"></span><button type="button" class="tools" title="素材抓回本機、推上 GitHub、Larch 雲端">' + ico('wrench', 16) + '<span>本機工具</span></button>' : '') +
    // 預覽外框自己的工具列（回饋、素材庫、雲端、跳到哪張卡）在桌面程式裡收進這一條
    (onShell ? '<span class="sep"></span><span class="page" style="display:flex;gap:2px;align-items:center">' +
      '<button type="button" data-click="fb-open" title="回饋（F）">' + ico('message-square', 16) + '<span>回饋</span></button>' +
      '<button type="button" class="lib" title="素材庫（唯讀）">' + ico('images', 16) + '<span>素材庫</span></button>' +
      '<button type="button" data-click="sync-open" title="雲端同步（S）">' + ico('cloud', 16) + '<span>雲端</span></button></span>' : '');
  const markView = () => {
    bar.querySelectorAll('[data-view]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.view === curView())));
    // 白板頁上方有自己的標題，播放器往下讓出浮動列的高度；播放時遊戲照常滿版
    if (onShell && document.documentElement) document.documentElement.classList.toggle('lsl-board', curView() === 'board');
  };
  markView();
  bar.querySelectorAll('[data-view]').forEach((b) => {
    b.onclick = () => {
      const want = b.dataset.view;
      const toggle = onShell && document.getElementById('view-toggle');
      // 播放與白板都在預覽外框裡：同一頁切換，不重新載入
      if (toggle && want !== 'studio') { if (want !== curView()) toggle.click(); markView(); return; }
      action('view_' + want);
    };
  });
  bar.querySelectorAll('[data-click]').forEach((b) => { b.onclick = () => { const t = document.getElementById(b.dataset.click); if (t) t.click(); }; });
  let lib = null;
  const closeLib = () => { if (lib) { lib.remove(); lib = null; const b = bar.querySelector('.lib'); if (b) b.focus(); } };
  const libBtn = bar.querySelector('.lib');
  if (libBtn) libBtn.onclick = () => {
    if (lib) return closeLib();
    lib = document.createElement('div');
    lib.id = 'lsl-lib';
    lib.innerHTML = '<iframe src="/shell/library.html" title="素材庫"></iframe><button type="button" class="close" aria-label="關閉素材庫" title="關閉（Esc）">' + ico('x', 18) + '</button>';
    lib.onclick = (e) => { if (e.target === lib || e.target.closest('.close')) closeLib(); };
    document.body.appendChild(lib);
    const f = lib.querySelector('iframe');
    f.addEventListener('load', () => f.focus());
  };
  window.addEventListener('message', (e) => { if (e.origin === location.origin && e.data && e.data.type === 'lp-library:close') closeLib(); });
  window.addEventListener('keydown', (e) => { if (e.key === 'Escape' && lib) { e.preventDefault(); closeLib(); } }, true);
  const toolsBtn = bar.querySelector('.tools');
  if (toolsBtn) toolsBtn.onclick = () => { const b = document.getElementById('lp-tools-button'); if (b) b.click(); };

  let info = null;
  const loadInfo = () => call('env_info').then((v) => {
    info = v;
    const cur = v && v.current;
    const hit = cur && (v.recent || []).find((r) => r.path === cur);
    bar.querySelector('.name').textContent = (hit && hit.name) || '專案';
  }).catch(() => {});
  loadInfo();
  window.addEventListener('lsl-state', loadInfo);

  let menu = null;
  const proj = bar.querySelector('.proj');
  function closeMenu() { if (menu) { menu.remove(); menu = null; proj.setAttribute('aria-expanded', 'false'); } }
  function openMenu() {
    closeMenu();
    menu = document.createElement('div');
    menu.id = 'lsl-menu';
    menu.setAttribute('role', 'menu');
    const item = (icon, label, id, kbd, enabled) => '<button type="button" role="menuitem" data-id="' + id + '"' + (enabled === false ? ' disabled' : '') + '>' + ico(icon, 16) +
      '<span></span>' + (kbd ? '<kbd>' + kbd + '</kbd>' : '') + '</button>';
    const recent = ((info && info.recent) || []).slice(0, 5);
    let html = item('house', '專案清單', 'launcher', 'Ctrl+Shift+O') + item('file-json', '開啟專案 JSON', 'open_file', 'Ctrl+O') + item('folder-open', '開啟專案資料夾', 'open_folder');
    if (recent.length) html += '<hr><div class="label">最近開啟</div>' + recent.map((r, i) => item('clock', r.name, 'recent_' + i, '', r.exists)).join('');
    html += '<hr>' + item('file-archive', '匯出 zip', 'export_zip') + item('folder', '在檔案管理員顯示', 'reveal') +
      '<hr>' + item('cloud-upload', '推回 Larch', 'push_larch') + item('git-branch', '推素材到 GitHub', 'push_github') + item('refresh-cw', '更新官方前端', 'sync_vendor') +
      '<hr>' + item('rotate-ccw', '重新整理', 'reload', 'Ctrl+R') + item('keyboard', '開發者工具', 'devtools', 'F12') + item('log-out', '結束', 'quit', 'Ctrl+Q');
    menu.innerHTML = html;
    const labels = { launcher: '專案清單', open_file: '開啟專案 JSON', open_folder: '開啟專案資料夾', export_zip: '匯出 zip', reveal: '在檔案管理員顯示',
      push_larch: '推回 Larch', push_github: '推素材到 GitHub', sync_vendor: '更新官方前端', reload: '重新整理', devtools: '開發者工具', quit: '結束' };
    menu.querySelectorAll('button').forEach((b) => {
      const id = b.dataset.id;
      const r = /^recent_(\d+)$/.exec(id);
      b.querySelector('span').textContent = r ? recent[+r[1]].name : labels[id];
      if (r) b.title = recent[+r[1]].path;
      b.onclick = () => { closeMenu(); action(id); };
    });
    document.body.appendChild(menu);
    const rect = proj.getBoundingClientRect();
    menu.style.top = Math.round(rect.bottom + 8) + 'px';
    menu.style.left = Math.round(Math.max(8, rect.left - 5)) + 'px';
    proj.setAttribute('aria-expanded', 'true');
    menu.querySelector('button:not([disabled])').focus();
    menu.addEventListener('keydown', (e) => {
      const items = [...menu.querySelectorAll('button:not([disabled])')];
      const i = items.indexOf(document.activeElement);
      if (e.key === 'ArrowDown') { e.preventDefault(); items[(i + 1) % items.length].focus(); }
      if (e.key === 'ArrowUp') { e.preventDefault(); items[(i - 1 + items.length) % items.length].focus(); }
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeMenu(); proj.focus(); }
    });
  }
  proj.onclick = () => (menu ? closeMenu() : openMenu());
  document.addEventListener('pointerdown', (e) => { if (menu && !menu.contains(e.target) && !proj.contains(e.target)) closeMenu(); }, true);

  whenDom(() => {
    if (!document.getElementById('lsl-bar')) document.body.appendChild(bar);
    // 跳卡選單整個搬進來（事件還掛在原本的 select 上）
    const jump = onShell && document.querySelector('#controls .jump');
    if (jump) { jump.removeAttribute('title'); bar.querySelector('.page').appendChild(jump); }
  });
  // 編輯器上方左邊是官方工具列、右邊是「播放」：浮動選單放在兩者中間的空檔，空檔不夠就收成只剩圖示
  // 按鈕上看得到字就不掛 title（滑過會跳出蓋住畫面的提示）；收成只剩圖示時才掛
  bar.querySelectorAll('button[title]').forEach((b) => { b.dataset.tip = b.title; b.removeAttribute('title'); });
  function fit(gap) {
    bar.classList.remove('compact', 'tight');
    if (bar.offsetWidth > gap) bar.classList.add('compact');
    if (bar.offsetWidth > gap) bar.classList.add('tight');
    const compact = bar.classList.contains('compact');
    bar.querySelectorAll('button[data-tip]').forEach((b) => {
      const label = b.querySelector('span');
      const hidden = compact || (label && !label.offsetWidth);
      if (hidden) { b.title = b.dataset.tip; b.setAttribute('aria-label', label ? label.textContent : b.dataset.tip); } else b.removeAttribute('title');
    });
  }
  function place() {
    bar.style.display = document.querySelector('.preview-layer') || document.body.classList.contains('grabbing') ? 'none' : '';
    markView();
    if (bar.style.display === 'none' || view === '') return;
    let left = 0, right = innerWidth;
    if (view !== 'studio') {
      // 預覽外框：右上角是播放器的全螢幕與關閉鈕，左右各讓出一塊
      left = 100; right = innerWidth - 100;
      fit(right - left);
      return;
    }
    const tb = document.querySelector('.canvas-navbar-bar');
    if (tb) left = Math.max(left, tb.getBoundingClientRect().right);
    for (const b of document.querySelectorAll('button')) {
      if (bar.contains(b)) continue;
      const r = b.getBoundingClientRect();
      if (r.width && r.top < 70 && r.left > innerWidth / 2) right = Math.min(right, r.left);
    }
    const gap = right - left - 24;
    fit(gap);
    bar.style.left = Math.round(left + 12 + Math.max(0, (gap - bar.offsetWidth) / 2)) + 'px';
    bar.style.transform = 'none';
  }
  setInterval(place, 500);
  addEventListener('resize', place);
})();
