import { follow, lines, locate, plainText } from './match.js';
import { customDialogueMessage, prioritizeMatches } from './current-line.js';

const $ = s => document.querySelector(s);
const player = $('#player');
const dialog = $('#fb');
let project = null;
let last = null;          // 上一次的 /api/lp/state
let stream = null;        // 分頁擷取串流，整個工作階段共用
let captureDenied = false;
// 桌面程式（WebKitGTK）的 getDisplayMedia 不會回應：改請外殼的 capture_view 把主視窗畫成 PNG
const desktopCapture = !!window.__TAURI_INTERNALS__;
let captureError = '';    // 最近一次截圖失敗的原因，顯示在回饋視窗標題下
let shot = null;          // 這次回饋的截圖 data URL
let paused = [];          // 開面板時暫停的 <audio>/<video>
let trail = [];
let urlError = null;      // 網址帶了找不到的卡片：常駐顯示，直到下一次跳卡           // 走過的位置 {nodeId, lineIndex}，按 ← 回上一張卡時用
let dialogueLine = null;
let dialogueAt = null;

const api = async (path, body) => (await fetch(path, body === undefined ? {} : {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
})).json();

// 跳到某張卡的第幾句，並把位置寫進網址（?card=&line=），重新整理或存書籤都會回到這裡
// 白板：官方的 /preview/<token>?view=board，serve.py 回 /api/preview/local。放在同一個 iframe，改檔自動重整照樣有效
const PLAY_URL = '/play/market/local';
const BOARD_URL = '/preview/local?view=board';
function setView(board) {
  const u = new URL(location.href);
  board ? u.searchParams.set('view', 'board') : u.searchParams.delete('view');
  history.replaceState(null, '', u);
    $('#view-toggle').setAttribute('aria-pressed', String(board));
  if (player.getAttribute('src') !== (board ? BOARD_URL : PLAY_URL)) player.src = board ? BOARD_URL : PLAY_URL;
}
const inBoard = () => new URL(location.href).searchParams.get('view') === 'board';

async function go(card, line = 0) {
  if (inBoard()) setView(false);   // 從選單跳卡是要播那張卡，不是停在白板
  urlError = null;
  const u = new URL(location.href);
  if (card) { u.searchParams.set('card', card); u.searchParams.set('line', line); }
  else { u.searchParams.delete('card'); u.searchParams.delete('line'); }
  history.replaceState(null, '', u);
  return api('/api/lp/card', { card: card || null, line });
}

function fillJump() {
  const sel = $('#jump');
  const keep = sel.value;
  sel.replaceChildren(new Option('跳到…（從頭播）', ''));
  for (const b of project?.boards || []) {
    const g = document.createElement('optgroup');
    g.label = b.name || b.id;
    for (const n of b.nodes || []) {
      const d = n.data || {};
      if (d.type === 'group') continue;
      g.append(new Option(d.title || n.id, n.id));
    }
    sel.append(g);
  }
  sel.value = keep;
}

async function refreshProject() {
  const r = await fetch('/api/lp/project');
  if (r.ok) { project = await r.json(); fillJump(); }
}

function banner(text, isError = false) {
  const b = $('#banner');
  b.hidden = !text;
  b.textContent = text || '';
  b.classList.toggle('error', isError);
}

// RPG 地圖在 sandbox iframe 裡，DOM 讀不到；引擎會用 postMessage 把變數（含 rpgState：每張地圖的主角座標）送給播放器那一層，
// 這裡旁聽，回饋時附上「哪張地圖、座標、劇情變數、最近的事件」，讓修的人對得到位置。
let rpg = { vars: {}, card: null, map: null, pos: null, recent: [] };
function onRpgMsg(e) {
  const d = e.data;
  if (!d || typeof d.type !== 'string' || !d.type.startsWith('larch:')) return;
  if (d.pluginCardId && d.pluginCardId !== 'map') rpg.card = d.pluginCardId;   // 送訊息的插件卡（RPG 地圖卡 id）
  if (d.type === 'larch:set') {
    if (d.name === 'rpgState') {
      try {
        const st = JSON.parse(d.value || '{}');
        for (const [k, v] of Object.entries(st)) {
          if (k.startsWith('@') || !v || typeof v.x !== 'number') continue;
          const old = rpg.vars['@pos:' + k];
          const now = `${v.x},${v.y},${v.direction || ''}`;
          if (old !== now) { rpg.vars['@pos:' + k] = now; rpg.map = k; rpg.pos = { x: v.x, y: v.y, direction: v.direction }; }
        }
      } catch { /* 不是 JSON：略過 */ }
      return;
    }
    rpg.vars[d.name] = d.value;
    rpg.recent.push({ set: d.name, value: d.value });
  } else {
    if (d.type === 'larch:ready' || d.type === 'larch:rpg-assets-wanted') return;   // 載入雜訊
    const { type, eventId, target, battle, actionId } = d;
    rpg.recent.push(Object.fromEntries(Object.entries({ type, eventId, target, battle, actionId }).filter(([, v]) => v !== undefined)));
  }
  if (rpg.recent.length > 15) rpg.recent.splice(0, rpg.recent.length - 15);
}
function rpgContext() {
  const vars = Object.fromEntries(Object.entries(rpg.vars).filter(([k]) => !k.startsWith('@pos:')).map(([k, v]) => [k, typeof v === 'string' && v.length > 200 ? v.slice(0, 200) + '…' : v]));
  if (!rpg.map && !rpg.card && !Object.keys(vars).length) return null;
  return { card: rpg.card, map: rpg.map, pos: rpg.pos, vars, recent: rpg.recent.slice() };
}
const cardTitle = id => { for (const b of project?.boards || []) for (const n of b.nodes || []) if (n.id === id) return n.data?.title || n.data?.name || ''; return ''; };
function rpgSummary(c) {
  if (!c) return '';
  const id = c.map || c.card, title = id ? cardTitle(id) : '';
  const pick = ['phase', 'year'].filter(k => k in c.vars).map(k => `${k}=${c.vars[k]}`).join('，');
  return `RPG：${id ? (title ? `${title}（${id}）` : id) : '（地圖未知）'}${c.pos ? `（${c.pos.x}, ${c.pos.y}）` : ''}${pick ? '　' + pick : ''}`;
}

const isRpgCard = id => (project?.boards || []).some(b => (b.nodes || []).some(n => n.id === id && n.data?.pluginId === 'larch-rpg-system'));

function shownLine() {
  const doc = player.contentDocument;
  const textEl = doc?.querySelector('.vn2-text');
  if (textEl) {
    const text = plainText(textEl).trim();
    const speaker = doc.querySelector('.vn2-nameplate b')?.textContent.trim() || '';
    return { speaker, text };
  }
  if (customDialogueFrame() && dialogueLine) return { ...dialogueLine, custom: true };
  return null;
}

function here() {
  const s = shownLine();
  if (!s || !project) return [];
  const cands = locate(project, s.speaker, s.text);
  return s.custom ? prioritizeMatches(project, cands, dialogueAt, last?.card) : cands;
}

function currentHere(preferredNodeId = last?.card) {
  const s = shownLine();
  const cands = here();
  return s?.custom
    ? prioritizeMatches(project || {}, cands, dialogueAt, preferredNodeId)[0]
    : follow(cands, preferredNodeId);
}

function customDialogueFrame() {
  return player.contentDocument?.querySelector('iframe.custom-interface-frame.custom-interface-dialogue') || null;
}

function onCustomDialogueMessage(e) {
  const frame = customDialogueFrame();
  if (!frame || e.source !== frame.contentWindow) return;
  if (e.data?.type === 'larch-preview:custom-dialogue-back') {
    back();
    return;
  }
  const line = customDialogueMessage(e.data);
  if (!line || !line.text.trim()) return;
  const cands = locate(project || {}, line.speaker, line.text);
  if (!cands.length) return;
  dialogueLine = line;
  dialogueAt = prioritizeMatches(project || {}, cands, dialogueAt, last?.card)[0] || dialogueAt;
}

function reloadPlayer() {
  player.contentWindow.location.reload();
  refreshProject();
}

async function poll() {
  try {
    const s = await api('/api/lp/state');
    if (urlError) banner(urlError, true);
    else if (s.error) banner(`專案 JSON 有錯，畫面停在上一版：${s.error}`, true);
    else if (s.notice) banner(s.notice);
    // RPG 地圖之間的移動寫在地圖資料裡、不是白板連線，白板上本來就走不到，不必警告
    else if (s.card && !s.reachable && !isRpgCard(s.card)) banner('這張卡從起點走不到，背景與音樂可能與實際不同。');
    else if (s.card) banner('跳卡模式：變數與條件分支不會照實際路線。');
    else banner('');
    if (!s.error && last) {
      if (s.mtime !== last.mtime) {
        const cur = currentHere(s.card);
        if (cur && (cur.nodeId !== s.card || cur.lineIndex !== s.line)) {   // 改檔重整後停在同一句
          await go(cur.nodeId, cur.lineIndex);
          s.card = cur.nodeId; s.line = cur.lineIndex;
        }
        reloadPlayer();
      } else if (s.card !== last.card || s.line !== last.line) {
        reloadPlayer();
      }
    }
    if (!s.error) last = s;
    if (document.activeElement !== $('#jump')) $('#jump').value = s.card || '';
    remember();
  } catch { /* 伺服器關了：保持畫面 */ }
  setTimeout(poll, 1000);
}

const withTimeout = (p, ms, msg) => {
  const t = new Promise((_, no) => setTimeout(() => no(Object.assign(new Error(msg), { name: 'TimeoutError' })), ms));
  t.catch(() => {});
  return Promise.race([p, t]);
};
const nextFrames = () => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));

// 桌面程式：先藏起工具列與提示、等兩個畫格讓畫面更新，再請外殼截主視窗
async function grabDesktop() {
  document.body.classList.add('grabbing');
  try {
    await nextFrames();
    const buf = await withTimeout(window.__TAURI_INTERNALS__.invoke('capture_view'), 8000, '截圖逾時');
    const blob = new Blob([buf], { type: 'image/png' });
    return await new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = () => no(r.error); r.readAsDataURL(blob); });
  } finally {
    document.body.classList.remove('grabbing');
  }
}

async function grab() {
  captureError = '';
  if (desktopCapture) {
    try { return await grabDesktop(); } catch (e) { captureError = String(e?.message || e); return null; }
  }
  if (captureDenied) return null;
  try {
    if (!stream) {
      // 授權視窗一直沒回應時，6 秒後先開回饋，不附截圖
      stream = await withTimeout(navigator.mediaDevices.getDisplayMedia({ video: true, audio: false, preferCurrentTab: true }), 6000, '授權逾時');
      stream.getVideoTracks()[0].addEventListener('ended', () => { stream = null; });
    }
    document.body.classList.add('grabbing');
    const v = document.createElement('video');
    v.srcObject = stream;
    v.muted = true;
    await v.play();
    await nextFrames();
    const c = document.createElement('canvas');
    c.width = v.videoWidth;
    c.height = v.videoHeight;
    c.getContext('2d').drawImage(v, 0, 0);
    v.srcObject = null;
    return c.toDataURL('image/png');
  } catch (e) {
    if (e.name === 'NotAllowedError') captureDenied = true;
    captureError = e.name === 'TimeoutError' ? e.message : '';
    return null;
  } finally {
    document.body.classList.remove('grabbing');
  }
}

function shotStatus() {
  $('#fb-shot-status').textContent = shot ? '已附截圖' : captureDenied ? '截圖：未授權' : `截圖失敗${captureError ? '：' + captureError : ''}`;
  $('#fb-regrant').hidden = !!shot && !desktopCapture;   // 桌面程式隨時可以重截
  $('#fb-regrant').textContent = desktopCapture || !captureDenied ? '重新截圖' : '重新授權截圖';
}

function option(line, label) {
  const o = document.createElement('option');
  o.value = JSON.stringify(line);
  o.textContent = label;
  return o;
}

function fillAt(cands) {
  const sel = $('#fb-at');
  sel.replaceChildren();
  const short = l => `${l.nodeId} #${l.lineIndex}　${l.speaker ? l.speaker + '：' : ''}${l.text.slice(0, 24)}`;
  for (const c of cands) sel.append(option(c, short(c)));
  sel.append(option({ matched: 'none', nodeId: null }, '（不指定位置）'));
  const all = document.createElement('optgroup');
  all.label = '全部台詞';
  for (const l of lines(project || {})) all.append(option({ ...l, matched: 'picked' }, short(l)));
  sel.append(all);
  sel.selectedIndex = 0;
}

function selectedAt() {
  return JSON.parse($('#fb-at').value);
}

async function showHistory() {
  const at = selectedAt();
  const rows = (await api('/api/lp/feedback')).filter(r => at.nodeId && r.at?.nodeId === at.nodeId);
  const ul = $('#fb-history');
  ul.replaceChildren(...rows.map(r => {
    const li = document.createElement('li');
    li.className = r.status;
    li.textContent = `${r.status === 'done' ? '已處理' : '待處理'}　${r.text?.to || r.voice?.chars || r.staging?.note || r.note || ''}`
      + (r.resolution ? `　→ ${r.resolution}` : '');
    return li;
  }));
}

function onAtChange() {
  $('#fb-text').value = selectedAt().text || '';
  showHistory();
}

function resetForm() {
  $('#fb-form').reset();
  $('#fb-error').hidden = true;
}

// 回饋、雲端視窗開著時把遊戲凍結：播放器藏起來（display: none：WebKitGTK 對 visibility: hidden 的 iframe 照樣重繪，遊戲畫布還會蓋在對話框背景上），換成定格畫面。
// 桌面程式實測（Xvfb、RPG 地圖）：不凍結時頁面行程 CPU 吃滿一核，回饋備註快速打 50 字只進 9 字。
let still = null;
function freeze(image) {
  if (image) {
    if (!still) {
      still = document.createElement('img');
      still.id = 'player-still';
      still.alt = '';
      player.after(still);
    }
    still.src = image;
    still.hidden = false;
  } else if (still) {
    still.hidden = true;
  }
  document.body.classList.add('frozen');
  paused = paused.length ? paused : pauseMedia();
}
function unfreeze() {
  document.body.classList.remove('frozen');
  if (still) still.hidden = true;
}
function pauseMedia() {
  const doc = player.contentDocument;
  const list = doc ? [...doc.querySelectorAll('audio, video')].filter(m => !m.paused) : [];
  list.forEach(m => m.pause());
  return list;
}

async function openPanel() {
  if (dialog.open) return;
  shot = await grab();
  paused = pauseMedia();
  freeze(shot);
  resetForm();
  fillAt(here());
  onAtChange();
  shotStatus();
  { const c = rpgContext(), el = $('#fb-rpg'); if (el) { el.textContent = rpgSummary(c); el.hidden = !c; } }
  dialog.showModal();
}

function closePanel() {
  dialog.close();
  unfreeze();
  paused.forEach(m => m.play().catch(() => {}));
  paused = [];
  player.focus();
}

async function submit() {
  const at = selectedAt();
  const entry = { at };
  const to = $('#fb-text').value;
  if (at.nodeId && to.trim() && to !== at.text) entry.text = { from: at.text, to };
  const kind = $('#fb-voice-kind').value;
  if (kind) {
    entry.voice = { kind, chars: $('#fb-voice-chars').value, should: $('#fb-voice-should').value, note: $('#fb-voice-note').value };
  }
  const tags = [...document.querySelectorAll('#fb-staging input:checked')].map(i => i.value);
  const stNote = $('#fb-staging-note').value.trim();
  if (tags.length || stNote) entry.staging = { tags, note: stNote };
  const note = $('#fb-note').value.trim();
  if (note) entry.note = note;
  const rc = rpgContext();
  if (rc) entry.rpg = rc;
  if (!entry.text && !entry.voice && !entry.staging && !entry.note) {
    $('#fb-error').textContent = '沒有填任何內容。';
    $('#fb-error').hidden = false;
    return;
  }
  const r = await fetch('/api/lp/feedback', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ entry, screenshot: shot }),
  });
  if (!r.ok) {
    $('#fb-error').textContent = `寫入失敗：${(await r.json()).error || r.status}`;
    $('#fb-error').hidden = false;
    return;
  }
  closePanel();
}

function remember() {
  const cur = currentHere();
  const top = trail[trail.length - 1];
  if (cur && !(top && top.nodeId === cur.nodeId && top.lineIndex === cur.lineIndex)) trail = [...trail.slice(-200), cur];
}

// 播放器沒有「回上一句」：同一張卡就從上一句重播，已經在第一句就回上一張卡的最後一句
async function back() {
  remember();
  const cur = currentHere();
  if (!cur) return;
  let to = null;
  if (cur.lineIndex > 0) to = { card: cur.nodeId, line: cur.lineIndex - 1 };
  else {
    // 走過的紀錄優先（有分支時才回得到真的走過的那張）；沒有紀錄（例如直接跳卡進來）就照連線往回找
    const edge = (project.boards || []).flatMap(bd => bd.edges || []).find(e => e.target === cur.nodeId);
    const prev = [...trail].reverse().find(t => t.nodeId !== cur.nodeId) || (edge && { nodeId: edge.source });
    if (!prev) return;
    const n = lines(project).filter(l => l.nodeId === prev.nodeId).length;
    to = { card: prev.nodeId, line: Math.max(0, n - 1) };
    trail = trail.slice(0, trail.lastIndexOf(prev) + 1);
  }
  const sameStart = last?.card === to.card && (Number(last?.line) || 0) === to.line;
  await go(to.card, to.line);
  if (sameStart) reloadPlayer();
}

const syncDialog = $('#sync-dialog');

async function openSync() {
  if (syncDialog.open) return;
  if (dialog.open) closePanel();
  // 桌面程式截圖不用授權，跟回饋一樣凍結遊戲；Chrome 截圖要跳授權視窗，雲端視窗不值得，照常開
  if (desktopCapture) freeze(await grab());
  $('#sync-error').hidden = true;
  $('#sync-status').textContent = '讀取中…';
  syncDialog.showModal();

  try {
    const res = await fetch('/api/lp/sync/info');
    if (res.ok) {
      const info = await res.json();
      if (info.projectId && !$('#sync-pid').value) {
        $('#sync-pid').value = info.projectId;
      }
      $('#sync-key-summary').textContent = info.hasKey ? 'API 金鑰（已就緒）' : 'API 金鑰（還沒設定）';
      $('#sync-status').textContent = info.hasKey ? '金鑰已就緒' : '找不到金鑰';
    }
  } catch (e) {
    $('#sync-status').textContent = '';
  }
}

function closeSync() {
  syncDialog.close();
  if (document.body.classList.contains('frozen')) {
    unfreeze();
    paused.forEach(m => m.play().catch(() => {}));
    paused = [];
  }
}

async function handlePull() {
  const pid = $('#sync-pid').value.trim();
  if (!pid) {
    $('#sync-error').textContent = '請填寫專案 ID';
    $('#sync-error').hidden = false;
    return;
  }
  if (!await window.LarchConfirm({
    title: '從 Larch 雲端拉回本機？',
    message: '本機的專案檔會被雲端那份蓋掉。蓋之前會自動建立 .bak 備份。',
    okText: '拉回本機', danger: true,
  })) return;

  const btn = $('#sync-pull-btn');
  btn.disabled = true;
  btn.querySelector('span').textContent = '拉取中…';
  $('#sync-error').hidden = true;

  try {
    const customKey = $('#sync-key').value.trim();
    const res = await api('/api/lp/sync/pull', { projectId: pid, apiKey: customKey || undefined });
    if (res.error) throw new Error(res.error);
    banner(`已從 Larch 拉回專案（雲端版本 ${res.revision}），本機原本那份已備份成 .bak`);
    closeSync();
    reloadPlayer();
  } catch (e) {
    $('#sync-error').textContent = e.message;
    $('#sync-error').hidden = false;
  } finally {
    btn.disabled = false;
    btn.querySelector('span').textContent = '從 Larch 拉回';
  }
}

async function handlePush() {
  const pid = $('#sync-pid').value.trim();
  if (!pid) {
    $('#sync-error').textContent = '請填寫專案 ID';
    $('#sync-error').hidden = false;
    return;
  }
  const btn = $('#sync-push-btn');
  btn.disabled = true;
  btn.querySelector('span').textContent = '比對中…';
  $('#sync-error').hidden = true;

  try {
    const customKey = $('#sync-key').value.trim();
    // 先比對雲端：列出差在哪幾張卡，確認了才推；比對之後雲端又被改過，伺服器會擋下
    const d = await api('/api/lp/sync/diff', { projectId: pid, apiKey: customKey || undefined });
    if (d.error) throw new Error(d.error);
    if (d.diff.same) {
      // 頁面上方的提示列在雲端視窗的背景底下看不到，改用疊在最上面的訊息視窗
      await window.LarchAlert({ title: '沒有要推的改動', message: `本機這份跟雲端的「${d.title}」一樣（雲端版本 ${d.revision ?? ''}）。` });
      return;
    }
    if (!await window.LarchConfirm({
      title: '把這些改動推上 Larch 雲端？',
      message: `雲端的「${d.title}」會被本機這份蓋掉。推之前本機會先備份。`,
      detail: [
        `雲端版本 ${d.revision ?? ''}`.trim(),
        ...d.lines,
        ...d.diff.boards.flatMap(bd => [
          ...bd.changed.slice(0, 12).map(n => `　改　${bd.name}／${n.label}（${n.fields.join('、')}）`),
          ...bd.added.slice(0, 6).map(n => `　新增　${bd.name}／${n.label}`),
          ...bd.removed.slice(0, 6).map(n => `　刪掉　${bd.name}／${n.label}`),
        ]),
      ].join('\n'), okText: '推送', danger: true,
    })) return;
    btn.querySelector('span').textContent = '推送中…';
    const res = await api('/api/lp/sync/push', { projectId: pid, apiKey: customKey || undefined, etag: d.etag });
    if (res.error) throw new Error(res.error);
    banner(`已推上 Larch 雲端（雲端版本 ${res.revision}）`);
    closeSync();
  } catch (e) {
    $('#sync-error').textContent = e.message;
    $('#sync-error').hidden = false;
  } finally {
    btn.disabled = false;
    btn.querySelector('span').textContent = '推送到 Larch';
  }
}

function onKey(e) {
  // 任何對話框（回饋、雲端、確認視窗）開著時，預覽頁的快捷鍵都不動作；字是要打進欄位的
  if (document.querySelector('dialog[open]')) return;
  if (e.key === 'ArrowLeft' && !dialog.open && !syncDialog?.open && !(e.ctrlKey || e.metaKey || e.altKey)
      && !e.target.closest?.('input, textarea, select, [contenteditable="true"]')
      && (player.contentDocument?.querySelector('.vn2-text') || customDialogueFrame())) {
    e.preventDefault();
    e.stopImmediatePropagation();
    back();
    return;
  }
  if ((e.key === 'b' || e.key === 'B') && !dialog.open && !syncDialog?.open && !(e.ctrlKey || e.metaKey || e.altKey)
      && !e.target.closest?.('input, textarea, select, [contenteditable="true"]')) {
    e.preventDefault();
    e.stopImmediatePropagation();
    setView(!inBoard());
    return;
  }
  if ((e.key === 's' || e.key === 'S') && !dialog.open && !syncDialog?.open && !(e.ctrlKey || e.metaKey || e.altKey)
      && !e.target.closest?.('input, textarea, select, [contenteditable="true"]')) {
    e.preventDefault();
    e.stopImmediatePropagation();
    openSync();
    return;
  }
  if (e.key !== 'f' && e.key !== 'F') return;
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.target.closest?.('input, textarea, select, [contenteditable="true"]')) return;
  e.preventDefault();
  e.stopImmediatePropagation();
  openPanel();
}

document.addEventListener('keydown', onKey, true);
const hookPlayerKeys = () => {
  dialogueLine = null;
  dialogueAt = null;
  player.contentWindow.addEventListener('keydown', onKey, true);
  rpg = { vars: {}, card: null, map: null, pos: null, recent: [] };   // 播放器重整＝重新開始，舊的 RPG 狀態不算
  player.contentWindow.addEventListener('message', onRpgMsg);
};
window.addEventListener('message', onCustomDialogueMessage);
player.addEventListener('load', hookPlayerKeys);
if (player.contentDocument?.readyState === 'complete') hookPlayerKeys();
$('#fb-open').addEventListener('click', openPanel);
$('#lib-open').addEventListener('click', () => window.open('/shell/library.html', 'larch-library'));
$('#fb-cancel').addEventListener('click', closePanel);
$('#fb-submit').addEventListener('click', submit);
$('#fb-at').addEventListener('change', onAtChange);
$('#fb-here').addEventListener('click', async () => {
  const at = selectedAt();
  if (at.nodeId) { await go(at.nodeId); closePanel(); }
});
$('#fb-restart').addEventListener('click', async () => { await go(null); closePanel(); });
$('#view-toggle').addEventListener('click', () => setView(!inBoard()));
if (inBoard()) setView(true);
$('#jump').addEventListener('change', e => { go(e.target.value || null); e.target.blur(); player.focus(); });
$('#fb-regrant').addEventListener('click', async () => { captureDenied = false; dialog.close(); unfreeze(); shot = await grab(); freeze(shot); dialog.showModal(); shotStatus(); });
dialog.addEventListener('cancel', e => { e.preventDefault(); closePanel(); });

$('#sync-open').addEventListener('click', openSync);
$('#sync-cancel-btn').addEventListener('click', closeSync);
$('#sync-pull-btn').addEventListener('click', handlePull);
$('#sync-push-btn').addEventListener('click', handlePush);
syncDialog.addEventListener('cancel', e => { e.preventDefault(); closeSync(); });

await refreshProject();
{ // 網址帶 ?card=<卡片id>&line=<第幾句> 就直接從那裡開始
  const q = new URLSearchParams(location.search);
  if (q.get('card')) {
    const r = await go(q.get('card'), Number(q.get('line')) || 0);
    if (r.error) { await go(null); urlError = `網址裡的卡片：${r.error}，改成從頭播。`; }
  }
}
poll();

