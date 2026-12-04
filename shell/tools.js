// 本機工具面板（/shell/tools.html）：素材抓回本機、推上 GitHub、跟 Larch 雲端比對與推送。
const $ = s => document.querySelector(s);
const post = async (path, body = {}) => {
  const r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const data = await r.json().catch(() => ({}));
  if (!r.ok || data.error) throw new Error(data.error || `失敗（${r.status}）`);
  return data;
};
const show = (el, text, bad = false) => { el.textContent = text; el.classList.toggle('is-error', bad); };
// 桌面外殼直接開這頁（?focus=larch／?focus=github）時不在 iframe 裡：只留那一區，關閉就關掉視窗
const standalone = parent === window;
const focus = new URLSearchParams(location.search).get('focus');
if (standalone) document.body.classList.add('standalone');
// 左邊導覽：一次顯示一區，跟官方設定視窗一樣
function select(key) {
  document.querySelectorAll('main > section').forEach(s => { s.hidden = s.id !== `sec-${key}`; });
  document.querySelectorAll('.lu-nav button').forEach(b => b.setAttribute('aria-current', String(b.dataset.sec === key)));
}
document.querySelectorAll('.lu-nav button').forEach(b => b.addEventListener('click', () => select(b.dataset.sec)));
select(focus || 'ai');
const reloadEditor = () => standalone ? null : parent.postMessage({ type: 'lp-tools:reload' }, location.origin);

async function run(button, out, busy, fn) {
  button.disabled = true;
  const label = button.innerHTML;
  button.innerHTML = window.LarchIcons.icon('loader-circle', 16).replace('class="lu-ico"', 'class="lu-ico lu-spin"') + busy;
  show(out, '');
  try {
    await fn();
  } catch (e) {
    show(out, e.message, true);
  } finally {
    button.disabled = false;
    button.innerHTML = label;
  }
}

function addReload(out) {
  const b = document.createElement('button');
  b.type = 'button';
  b.className = 'lu-btn lu-btn--sm';
  b.innerHTML = window.LarchIcons.icon('refresh-cw', 16) + '重新載入編輯器';
  b.style.marginTop = '10px';
  b.addEventListener('click', reloadEditor);
  out.append('\n', b);
}

// 單獨開的頁面（桌面程式從選單打開）關閉＝回編輯器；不能用 window.close()，那會把桌面程式的主視窗整個關掉
const closePanel = () => standalone ? location.assign('/studio') : parent.postMessage({ type: 'lp-tools:close' }, location.origin);
$('#close').addEventListener('click', closePanel);
addEventListener('keydown', e => { if (e.key === 'Escape') closePanel(); });
if (standalone) { $('#close').innerHTML = window.LarchIcons.icon('arrow-left', 16) + '回到編輯器'; $('#bar-hint').textContent = 'Esc 也可以回去'; }

$('#pull-assets').addEventListener('click', e => run(e.target, $('#pull-out'), '下載中…', async () => {
  const r = await post('/api/lp/assets/pull');
  const lines = [`新下載 ${r.downloaded} 個、沿用本機已有 ${r.reused} 個，專案裡改了 ${r.changed} 個網址。`];
  if (r.failed.length) lines.push(`有 ${r.failed.length} 個抓不到，網址保留原樣：\n` + r.failed.slice(0, 8).map(f => `${f.url}（${f.error}）`).join('\n'));
  if (r.backup) lines.push(`改之前的專案檔：${r.backup}`);
  show($('#pull-out'), lines.join('\n'), r.failed.length > 0);
  if (r.changed) addReload($('#pull-out'));
}));

$('#publish').addEventListener('click', e => run(e.target, $('#publish-out'), '推送中…', async () => {
  const repo = $('#repo').value.trim();
  if (!await window.LarchConfirm({
    title: '把本機素材推到 GitHub？',
    message: `要推到公開 repo ${repo || '（設定檔裡的 repo）'}。推上去的檔案任何人都看得到。`,
    okText: '推到 GitHub', danger: true,
  })) return;
  const r = await post('/api/lp/assets/publish', { repo });
  if (!r.files) return show($('#publish-out'), '專案裡沒有本機素材要推。');
  if (r.bad.length) {
    return show($('#publish-out'), `推了 ${r.files} 個檔（${r.tags.join('、')}），但有 ${r.bad.length} 個網址打不開，專案 JSON 沒有改：\n`
      + r.bad.slice(0, 8).map(b => b.url).join('\n'), true);
  }
  show($('#publish-out'), `推了 ${r.files} 個檔，tag：${r.tags.join('、')}，網址都檢查過打得開。\n改之前的專案檔：${r.backup}`);
  addReload($('#publish-out'));
}));

// 比對：列出雲端與本機差在哪。推送按鈕一直能按，按下去會自己先比對，沒改動就直接說，不會停在灰色讓人猜原因。
async function compare() {
  const r = await post('/api/lp/sync/diff', { projectId: $('#pid').value.trim() });
  const detail = r.diff.boards.flatMap(b => [
    ...b.changed.slice(0, 12).map(n => `　改　${b.name}／${n.label}（${n.fields.join('、')}）`),
    ...b.added.slice(0, 6).map(n => `　新增　${b.name}／${n.label}`),
    ...b.removed.slice(0, 6).map(n => `　刪掉　${b.name}／${n.label}`),
  ]);
  return { r, text: [`雲端：${r.title}（版本 ${r.revision}）`, ...r.lines, ...detail].join('\n') };
}

$('#diff').addEventListener('click', e => run(e.target, $('#cloud-out'), '比對中…', async () => {
  const { text } = await compare();
  show($('#cloud-out'), text);
}));

$('#push').addEventListener('click', e => run(e.target, $('#cloud-out'), '先比對雲端…', async () => {
  const { r, text } = await compare();
  show($('#cloud-out'), text);
  if (r.diff.same) return;
  if (!await window.LarchConfirm({
    title: '把這些改動推上 Larch 雲端？',
    message: '雲端那份會被本機這份蓋掉。推之前本機會先備份。',
    detail: text, okText: '推送', danger: true,
  })) return;
  const res = await post('/api/lp/sync/push', { projectId: $('#pid').value.trim(), etag: r.etag });
  show($('#cloud-out'), `推好了，雲端版本 ${res.revision}。本機推之前的備份：${res.backup}\n\n${text}`);
}));

$('#pull').addEventListener('click', e => run(e.target, $('#cloud-out'), '拉取中…', async () => {
  if (!await window.LarchConfirm({
    title: '從 Larch 雲端拉回本機？',
    message: '本機這份會被雲端那份蓋掉。蓋之前本機會先備份。',
    okText: '拉回本機', danger: true,
  })) return;
  const r = await post('/api/lp/sync/pull', { projectId: $('#pid').value.trim() });
  show($('#cloud-out'), `拉回來了（雲端版本 ${r.revision}）。本機原本那份備份在：${r.backup}`);
  addReload($('#cloud-out'));
}));

(async () => {
  const info = await (await fetch('/api/lp/tools/info')).json();
  $('#title').textContent = info.title || '';
  $('#pid').value = info.projectId || '';
  $('#repo').value = info.github?.repo || '';
  $('#image-status').textContent = info.image.configured
    ? '已開啟：編輯器裡的 AI 生圖會送到 .11 的 codex-image，產出存進專案資料夾的 media/ai/。'
    : info.image.error;
  $('#image-note').className = 'lu-note ' + (info.image.configured ? 'lu-note--ok' : 'lu-note--warn');
  $('#image-note').querySelector('[data-icon]').innerHTML = window.LarchIcons.icon(info.image.configured ? 'check' : 'triangle-alert', 17);
  $('#config').textContent = `設定檔：${info.configPath}\n專案檔：${info.projectPath}${info.hasKey ? '' : '\n沒有 Larch API 金鑰，雲端功能用不了'}`;
  $('#config').style.whiteSpace = 'pre-line';
})();
