// 桌面程式的回饋截圖（頁面這一側）：預覽外框在 __TAURI_INTERNALS__ 存在時改叫外殼的 capture_view，
// 截圖要在回饋視窗打開之前、工具列藏起來的時候截；截到的 PNG 跟著回饋存進 feedback/。外殼不回應時 8 秒內照樣打開回饋、寫明原因。
// 外殼那一側（WebKit 真的截出畫面）由 larch-studio-local --selftest 的「回饋截圖」步驟驗。
// 執行：node tests/test_desktop_feedback.mjs
import { chromium } from 'playwright-core';
import { spawn } from 'node:child_process';
import { cpSync, mkdtempSync, readFileSync, readdirSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const INJECT = readFileSync(new URL('../desktop/src-tauri/src/inject.js', import.meta.url), 'utf8');
const dir = mkdtempSync(join(tmpdir(), 'larch-desktop-fb-'));
cpSync('fixtures/demo', dir, { recursive: true });
const server = spawn('python3', ['serve.py', join(dir, 'project.json'), '--port', '0'], { stdio: ['ignore', 'pipe', 'inherit'] });
const BASE = await new Promise((ok, bad) => {
  server.stdout.on('data', (d) => { const m = d.toString().match(/預覽：(http:\/\/127\.0\.0\.1:\d+)/); if (m) ok(m[1]); });
  server.on('exit', (c) => bad(new Error(`serve.py 結束了（${c}）`)));
});

// 假的外殼：capture_view 記下當下畫面狀態（工具列藏了沒、回饋視窗開了沒），回一張 2×2 的 PNG
const PNG = 'iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAFklEQVR4nGP8z8DAwMDAxMDAwMDAAAANHQEDasKb6QAAAABJRU5ErkJggg==';
const mock = (mode) => `
  window.__capture = [];
  window.__TAURI_INTERNALS__ = { invoke: (cmd) => {
    if (cmd === 'capture_view') {
      const bar = document.getElementById('lsl-bar');
      window.__capture.push({ grabbing: document.body.classList.contains('grabbing'), dialogOpen: !!document.getElementById('fb')?.open,
        barHidden: !bar || getComputedStyle(bar).visibility === 'hidden' });
      if (${JSON.stringify(mode)} === 'hang') return new Promise(() => {});
      if (${JSON.stringify(mode)} === 'error') return Promise.reject('WebKit 截圖失敗：測試');
      const b = atob('${PNG}'); const u = new Uint8Array(b.length); for (let i = 0; i < b.length; i++) u[i] = b.charCodeAt(i);
      return Promise.resolve(u.buffer);
    }
    if (cmd === 'env_info') return Promise.resolve({ current: null, recent: [] });
    return Promise.resolve();
  } };`;

let failed = 0;
const check = (name, ok, detail) => { console.log(`${ok ? 'ok ' : 'NG '} ${name}${ok ? '' : '：' + JSON.stringify(detail)}`); if (!ok) failed++; };
const browser = await chromium.launch({ executablePath: process.env.CHROME || '/opt/google/chrome/chrome', headless: true });
const open = async (mode) => {
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  await page.addInitScript(mock(mode));
  await page.addInitScript(INJECT);
  await page.goto(BASE + '/');
  await page.waitForSelector('#lsl-bar');
  await page.waitForTimeout(1500);
  return page;
};

try {
  // 1. 正常：截圖附上、存進 feedback/
  let page = await open('ok');
  await page.click('#lsl-bar [data-click="fb-open"]');
  await page.waitForSelector('#fb[open]');
  const cap = await page.evaluate(() => window.__capture);
  check('打開回饋前先叫外殼截圖一次', cap.length === 1, cap);
  check('截圖時工具列與浮動列藏起來、回饋視窗還沒開', cap[0]?.grabbing && cap[0]?.barHidden && !cap[0]?.dialogOpen, cap);
  check('標題寫「已附截圖」、有「重新截圖」', (await page.innerText('#fb-shot-status')) === '已附截圖' && (await page.innerText('#fb-regrant')) === '重新截圖' && await page.isVisible('#fb-regrant'));
  await page.click('#fb-regrant');
  await page.waitForSelector('#fb[open]');
  const cap2 = await page.evaluate(() => window.__capture);
  check('重新截圖時先關掉回饋視窗再截', cap2.length === 2 && !cap2[1].dialogOpen, cap2);
  const frozen = await page.evaluate(() => {
    const still = document.getElementById('player-still'), player = document.getElementById('player');
    const r = still?.getBoundingClientRect();
    return { body: document.body.classList.contains('frozen'), stillShown: !!still && getComputedStyle(still).display !== 'none' && r.width > 1000 && r.height > 700,
      stillSrc: (still?.getAttribute('src') || '').slice(0, 22), stillLoaded: still?.complete && still?.naturalWidth > 0,
      playerHidden: getComputedStyle(player).visibility === 'hidden' };
  });
  check('回饋開著時遊戲凍結：播放器藏起來、定格畫面蓋滿整頁', frozen.body && frozen.stillShown && frozen.stillLoaded && frozen.playerHidden && frozen.stillSrc === 'data:image/png;base64,', frozen);
  await page.fill('#fb-note', '桌面截圖測試');
  await page.click('#fb-submit');
  await page.waitForFunction(() => !document.getElementById('fb').open);
  const thawed = await page.evaluate(() => ({ body: document.body.classList.contains('frozen'), player: getComputedStyle(document.getElementById('player')).visibility,
    still: getComputedStyle(document.getElementById('player-still')).display }));
  check('送出後解凍：播放器顯示、定格畫面拿掉', !thawed.body && thawed.player === 'visible' && thawed.still === 'none', thawed);
  const files = readdirSync(join(dir, 'feedback'));
  const last = JSON.parse(readFileSync(join(dir, 'feedback', 'feedback.jsonl'), 'utf8').trim().split('\n').at(-1));
  const png = files.find((f) => f.endsWith('.png'));
  check('送出後截圖存進 feedback/、紀錄指到它', !!png && last.screenshot === `feedback/${png}` && readFileSync(join(dir, 'feedback', png)).subarray(1, 4).toString() === 'PNG', { files, last });
  await page.close();

  // 2. 外殼回錯誤：照樣打開，寫出原因
  page = await open('error');
  await page.click('#lsl-bar [data-click="fb-open"]');
  await page.waitForSelector('#fb[open]', { timeout: 5000 });
  check('截圖失敗照樣打開回饋、寫出原因', (await page.innerText('#fb-shot-status')).includes('WebKit 截圖失敗'), await page.innerText('#fb-shot-status'));
  await page.close();

  // 3. 外殼不回應：8 秒逾時後打開
  page = await open('hang');
  const t0 = Date.now();
  await page.click('#lsl-bar [data-click="fb-open"]');
  await page.waitForSelector('#fb[open]', { timeout: 12000 });
  const waited = Date.now() - t0;
  check('外殼不回應時 8 秒左右打開回饋、寫「截圖逾時」', waited < 11000 && (await page.innerText('#fb-shot-status')).includes('截圖逾時'), { waited, status: await page.innerText('#fb-shot-status') });
  check('逾時後工具列恢復', !(await page.evaluate(() => document.body.classList.contains('grabbing'))));
  await page.close();
} finally {
  await browser.close();
  server.kill();
  rmSync(dir, { recursive: true, force: true });
}
console.log(failed ? `${failed} 項失敗` : '全部通過');
process.exit(failed ? 1 : 0);
