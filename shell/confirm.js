// Larch 風格的確認視窗，取代瀏覽器的 confirm()／alert()。
// 桌面程式（WebKitGTK）的 confirm() 是系統對話框：標題是「JavaScript - 網址」、按鈕是英文的 Cancel／OK，跟介面不搭。
//
// 用法：
//   const ok = await window.LarchConfirm({ title, message, detail, okText, cancelText, danger, focus });
//   await window.LarchAlert({ title, message, detail });
// - detail 是可捲動的清單區（例如推送前的改動清單），等寬字、保留換行。
// - danger：蓋掉雲端或本機這種會覆蓋資料的動作，主按鈕用警示樣式，而且預設焦點在「取消」，誤按 Enter 不會執行。
// - Esc＝取消；Enter 按下目前焦點所在的按鈕（焦點不在按鈕上時＝確定）。
// 用 <dialog>.showModal()：在別的 modal（例如預覽頁的雲端同步對話框）上面也能正確疊在最上層。
(function () {
  if (window.LarchConfirm) return;

  function open(opts, withCancel) {
    const o = Object.assign({ title: '確認', message: '', detail: '', okText: '確定', cancelText: '取消', danger: false }, opts || {});
    const focusCancel = withCancel && (o.focus ? o.focus === 'cancel' : o.danger);
    return new Promise((resolve) => {
      const d = document.createElement('dialog');
      d.className = 'lu lu-confirm';
      d.setAttribute('aria-labelledby', 'lu-confirm-title');
      d.innerHTML =
        '<div class="lu-confirm-body">' +
          '<h2 class="lu-confirm-title" id="lu-confirm-title"></h2>' +
          '<p class="lu-confirm-msg"></p>' +
          '<pre class="lu-confirm-detail"></pre>' +
        '</div>' +
        '<div class="lu-confirm-actions">' +
          (withCancel ? '<button type="button" class="lu-btn" data-act="cancel"></button>' : '') +
          '<button type="button" class="lu-btn ' + (o.danger ? 'lu-btn--danger-solid' : 'lu-btn--primary') + '" data-act="ok"></button>' +
        '</div>';
      d.querySelector('.lu-confirm-title').textContent = o.title;
      const msg = d.querySelector('.lu-confirm-msg');
      msg.textContent = o.message;
      msg.hidden = !o.message;
      const det = d.querySelector('.lu-confirm-detail');
      det.textContent = o.detail;
      det.hidden = !o.detail;
      const ok = d.querySelector('[data-act="ok"]');
      const cancel = d.querySelector('[data-act="cancel"]');
      ok.textContent = withCancel ? o.okText : (opts && opts.okText) || '知道了';
      if (cancel) cancel.textContent = o.cancelText;

      let done = false;
      const finish = (value) => {
        if (done) return;
        done = true;
        d.close();
        d.remove();
        resolve(value);
      };
      ok.addEventListener('click', () => finish(true));
      if (cancel) cancel.addEventListener('click', () => finish(false));
      d.addEventListener('cancel', (e) => { e.preventDefault(); finish(!withCancel); });   // Esc
      d.addEventListener('keydown', (e) => {
        e.stopPropagation();   // 別讓預覽頁的快捷鍵（F、B、S、←）在確認視窗開著時動作
        if (e.key === 'Enter' && !e.isComposing) {
          const b = document.activeElement;
          e.preventDefault();
          if (b && b.tagName === 'BUTTON' && d.contains(b)) b.click();
          else finish(true);
        }
      });
      (document.body || document.documentElement).appendChild(d);
      d.showModal();
      (focusCancel ? cancel : ok).focus();
    });
  }

  window.LarchConfirm = (opts) => open(opts, true);
  window.LarchAlert = (opts) => open(opts, false);
})();
