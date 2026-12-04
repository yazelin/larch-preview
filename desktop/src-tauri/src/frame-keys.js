// 外殼的快捷鍵在 iframe 裡（預覽頁的遊戲、白板、本機工具、素材庫）也要有效。
// 這支注入到每個 frame 的最前面（比遊戲自己的按鍵處理早註冊），只處理快捷鍵，交給最外層的 inject.js 執行。
(() => {
  if (window.top === window) return;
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
  window.addEventListener('keydown', (e) => {
    for (const [match, id] of KEYS) {
      if (!match(e)) continue;
      e.preventDefault();
      e.stopImmediatePropagation();
      try { window.top.postMessage({ lslKey: id }, '*'); } catch (_) { /* 最外層不在了 */ }
      return;
    }
  }, true);
})();
