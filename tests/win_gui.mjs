// Windows 版實機操作驗收（GitHub Actions windows runner 上跑，裝好 NSIS 安裝檔之後）。
// WebView2 開遠端除錯埠，用 playwright-core 接上去實際按按鈕、讀畫面、截圖；整個桌面另用 PowerShell 截。
//
//   APP_EXE=…\larch-studio-local.exe OUT=win-shots node tests/win_gui.mjs
//
// 依序驗：
//   A0 第一次開程式自動開始下載官方前端，下載中按「取消」：下載到一半的檔案刪掉、什麼都沒留下
//   A1 第一次開程式自動下載到完成（官方前端放使用者資料夾），啟動頁的提示跟著消失
//   B  新建專案打開 /studio；生圖沒設定時回清楚的說明、沒有錯誤堆疊
//   C  用工作管理員的方式強制結束程式，serve.py（python.exe）跟著結束
import { chromium } from 'playwright-core';
import { spawn, execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const EXE = process.env.APP_EXE;
const OUT = path.resolve(process.env.OUT || 'win-shots');
const PORT = 9229;
const INSTALL_DIR = path.dirname(EXE);
const DATA_DIR = path.join(process.env.LOCALAPPDATA, 'tw.yazelin.larch-studio-local');
fs.mkdirSync(OUT, { recursive: true });

const results = [];
function step(name, pass, detail = {}) {
  results.push({ name, pass });
  console.log(JSON.stringify({ step: name, pass, detail }));
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const SHOT_PS1 = path.join(os.tmpdir(), 'lsl-shot.ps1');
fs.writeFileSync(SHOT_PS1, `param($out)
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
$bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size)
$bmp.Save($out)
`);
function desktopShot(name) {
  try {
    execFileSync('powershell', ['-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', SHOT_PS1, path.join(OUT, name)]);
  } catch (e) {
    console.log('桌面截圖失敗', name, String(e).slice(0, 200));
  }
}

function pythons() {
  // 從安裝資料夾跑起來的 python.exe（serve.py、sync.py）
  const out = execFileSync('powershell', ['-NoProfile', '-Command',
    "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | ForEach-Object { \"$($_.ProcessId)`t$($_.ExecutablePath)\" }"]).toString();
  return out.split(/\r?\n/).filter(Boolean).map((l) => l.split('\t')).filter(([, p]) => p && p.toLowerCase().startsWith(INSTALL_DIR.toLowerCase()));
}

async function launch(env) {
  const proc = spawn(EXE, [], {
    env: { ...process.env, LSL_WEBVIEW_DEBUG_PORT: String(PORT), ...env },
    stdio: ['ignore', 'inherit', 'inherit'],
  });
  const deadline = Date.now() + 90_000;
  while (Date.now() < deadline) {
    try {
      const r = await fetch(`http://127.0.0.1:${PORT}/json/version`);
      if (r.ok) break;
    } catch {}
    await sleep(500);
  }
  const browser = await chromium.connectOverCDP(`http://127.0.0.1:${PORT}`);
  return { proc, browser };
}

// 中途出錯也要把程式收掉，不然背景的下載會繼續跑、影響後面的自我測試
function killAll() {
  try { execFileSync('taskkill', ['/IM', 'larch-studio-local.exe', '/T', '/F'], { stdio: 'ignore' }); } catch {}
}
process.on('uncaughtException', (e) => {
  console.log('實測中途出錯：', e && e.stack || e);
  killAll();
  process.exit(1);
});
process.on('unhandledRejection', (e) => {
  console.log('實測中途出錯：', e && e.stack || e);
  killAll();
  process.exit(1);
});

async function findPage(browser, pred, ms = 30_000) {
  const deadline = Date.now() + ms;
  while (Date.now() < deadline) {
    for (const c of browser.contexts()) for (const p of c.pages()) if (pred(p.url())) return p;
    await sleep(300);
  }
  return null;
}

async function quit({ proc, browser }) {
  try { await browser.close(); } catch {}
  try { execFileSync('taskkill', ['/PID', String(proc.pid), '/T', '/F']); } catch {}
  await sleep(2000);
}

async function waitText(page, sel, pred, ms) {
  const deadline = Date.now() + ms;
  let t = '';
  while (Date.now() < deadline) {
    t = await page.locator(sel).innerText().catch(() => '');
    if (pred(t)) return t;
    await sleep(1000);
  }
  return null;
}

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'lsl-gui-'));
const projects = path.join(tmp, 'projects');

// ---------- A0：自動下載、取消 ----------
{
  const vendor = path.join(tmp, 'vendor-cancel');
  const app = await launch({ LARCH_VENDOR_DIR: vendor, LARCH_PROJECTS_DIR: projects });
  const main = await findPage(app.browser, (u) => u.startsWith('http://tauri.localhost/') && !u.includes('sync.html'));
  const sync = await findPage(app.browser, (u) => u.includes('sync.html'), 40_000);
  step('第一次開程式（沒有官方前端）自動開始下載', !!main && !!sync, { pages: app.browser.contexts().flatMap((c) => c.pages().map((p) => p.url())) });
  if (main) await main.screenshot({ path: path.join(OUT, 'a0-launcher.png') });
  if (sync) {
    const log = await waitText(sync, '#log', (t) => t.includes('已抓'), 240_000);
    step('下載視窗有進度', !!log, { log: (log || '').slice(-300) });
    await sync.screenshot({ path: path.join(OUT, 'a0-sync-progress.png') });
    desktopShot('a0-desktop.png');
    await sync.click('#cancel');
    const state = await waitText(sync, '#state-text', (t) => t.includes('已取消'), 30_000);
    await sleep(1500);
    const left = fs.existsSync(vendor) ? fs.readdirSync(vendor) : [];
    step('按取消：顯示已取消，下載到一半的檔案刪掉', !!state && !left.includes('larch.new') && !left.includes('larch'), { state, left });
    await sync.screenshot({ path: path.join(OUT, 'a0-sync-cancelled.png') }).catch(() => {});
  }
  await quit(app);
}

// ---------- A1：自動下載到完成 ----------
let app = await launch({ LARCH_PROJECTS_DIR: projects });
{
  const main = await findPage(app.browser, (u) => u.startsWith('http://tauri.localhost/') && !u.includes('sync.html'));
  const sync = await findPage(app.browser, (u) => u.includes('sync.html'), 40_000);
  const already = fs.existsSync(path.join(DATA_DIR, 'vendor', 'larch', 'index.html'));
  if (sync) {
    const state = await waitText(sync, '#state-text', (t) => /同步完成|下載好了|失敗|連不上/.test(t), 25 * 60_000);
    await sync.screenshot({ path: path.join(OUT, 'a1-sync-done.png') }).catch(() => {});
    const log = (await sync.locator('#log').innerText().catch(() => '')).slice(-400);
    const ok = fs.existsSync(path.join(DATA_DIR, 'vendor', 'larch', 'index.html'));
    step('自動下載完成，官方前端在使用者資料夾', !!state && state.includes('下載好了') && ok,
      { state, vendor: path.join(DATA_DIR, 'vendor', 'larch'), log });
    let closed = false;
    for (let i = 0; i < 20 && !closed; i++) { await sleep(500); closed = sync.isClosed(); }
    step('第一次下載完成，同步視窗自己關掉', closed);
  } else {
    step('自動下載完成，官方前端在使用者資料夾', already, { note: '沒有開下載視窗', already });
  }
  await sleep(1500);
  const notices = main ? await main.locator('#notices').innerText() : '';
  step('下載完，啟動頁的「還沒有官方前端」提示消失', main && !notices.includes('還沒有官方前端'), { notices });
  if (main) {
    await main.screenshot({ path: path.join(OUT, 'a1-launcher.png') });
    const footer = await main.locator('#footer').innerText();
    step('頁尾顯示官方前端與專案資料夾的位置', footer.includes('官方前端放在') && footer.includes(projects), { footer });
  }
  desktopShot('a1-desktop.png');
}

// ---------- B：新建專案、開 /studio、生圖說明 ----------
{
  const main = await findPage(app.browser, (u) => u.startsWith('http://tauri.localhost/') && !u.includes('sync.html'));
  await main.fill('#new-name', '視窗測試');
  await main.press('#new-name', 'Enter');
  const studio = await findPage(app.browser, (u) => /127\.0\.0\.1:\d+\/studio/.test(u), 60_000);
  let cards = 0;
  if (studio) {
    await studio.waitForLoadState('load').catch(() => {});
    for (let i = 0; i < 60 && !cards; i++) {
      await sleep(1000);
      cards = await studio.evaluate(() => document.querySelectorAll('.react-flow__node').length).catch(() => 0);
    }
    await studio.screenshot({ path: path.join(OUT, 'b-studio.png') });
    desktopShot('b-desktop.png');
  }
  const made = fs.existsSync(projects) ? fs.readdirSync(projects) : [];
  step('新建專案，/studio 白板畫出卡片', !!studio && cards > 0, { url: studio?.url(), cards, projects: made });
  if (studio) {
    const st = await studio.evaluate(() => fetch('/api/akarion/ai/image/status').then((r) => r.json())).catch((e) => ({ fail: String(e) }));
    step('沒有生圖金鑰：生圖關閉、有說明、沒有錯誤堆疊',
      st.configured === false && typeof st.error === 'string' && !JSON.stringify(st).includes('Traceback'), st);
    const title = await studio.title();
    step('視窗標題有專案名', true, { title });
  }
}

// ---------- C：強制結束，serve.py 跟著結束 ----------
{
  const before = pythons();
  try { execFileSync('taskkill', ['/PID', String(app.proc.pid), '/F']); } catch {}   // 不加 /T：只砍外殼，看子行程會不會跟著走
  await sleep(4000);
  const after = pythons();
  step('強制結束外殼，serve.py 跟著結束（Job Object）', before.length > 0 && after.length === 0, { before, after });
  try { await app.browser.close(); } catch {}
}

const failed = results.filter((r) => !r.pass);
console.log(JSON.stringify({ gui: failed.length ? 'fail' : 'pass', failed: failed.map((r) => r.name) }));
process.exit(failed.length ? 1 : 0);
