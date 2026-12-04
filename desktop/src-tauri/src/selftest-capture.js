// --selftest 的回饋截圖步驟：在預覽外框（/）裡照使用者的操作走一遍——等播放器載好、（可選）跑情境腳本、
// 按「回饋」、填備註、送出，結果用 page_report('capture') 回報給外殼。外殼再去讀存下來的 PNG 驗內容。
(async () => {
  const rep = (data) => window.__TAURI_INTERNALS__.invoke('page_report', { kind: 'capture', data });
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const until = async (f, ms) => {
    const t = Date.now();
    while (Date.now() - t < ms) { try { const v = f(); if (v) return v; } catch (_) {} await sleep(200); }
    return null;
  };
  try {
    const ready = await until(() => {
      const d = document.getElementById('player')?.contentDocument;
      return d && d.readyState === 'complete' && d.body && d.body.children.length > 0;
    }, 60000);
    if (!ready) return rep({ ok: false, error: '播放器沒載入' });
    await sleep(4000);
    /*SCENARIO*/
    document.getElementById('fb-open').click();
    if (!await until(() => document.getElementById('fb').open, 20000)) return rep({ ok: false, error: '回饋視窗沒打開' });
    const status = document.getElementById('fb-shot-status').textContent;
    document.getElementById('fb-note').value = '自我測試：回饋截圖';
    document.getElementById('fb-submit').click();
    const closed = await until(() => !document.getElementById('fb').open, 20000);
    rep({ ok: !!closed, status, error: closed ? null : (document.getElementById('fb-error').textContent || '送不出去') });
  } catch (e) {
    rep({ ok: false, error: String(e) });
  }
})();
