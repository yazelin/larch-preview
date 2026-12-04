// 本機 Studio 檢查：用官方編輯器打開專案 → 改一句台詞 → 存檔 → 確認專案檔改了 → 重開還在 → 按播放能玩。
// 每次 sync.py 換了 Larch 前端之後跑一次，路由層哪支端點對不上會在這裡現形。
//
//   node tests/test_studio.mjs                          # 用 fixtures/minimal
//   node tests/test_studio.mjs path/to/project.json [卡片id]
//
// 專案會先複製到暫存資料夾，原檔不動。瀏覽器擋掉所有本機以外的網址，等於離線操作；
// 素材放在 R2、jsDelivr 的專案要看圖載入，加 ONLINE=1 放行外部網址（API 一樣只打本機）。
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { copyFileSync, existsSync, mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createInterface } from 'node:readline';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright-core';

const root = fileURLToPath(new URL('../', import.meta.url));
const source = process.argv[2] || join(root, 'fixtures/minimal/project.json');
const marker = `（本機改${Date.now() % 100000}）`;
const steps = [];
const step = (name, ok, note = '') => {
  steps.push({ name, ok, note });
  console.log(`${ok ? '通過' : '失敗'}　${name}${note ? '：' + note : ''}`);
};

assert(!existsSync(join(root, 'vendor/larch.new')), '等 vendor/larch.new 同步完成後再跑測試');
const dir = mkdtempSync(join(tmpdir(), 'lp-studio-'));
const file = join(dir, 'project.json');
copyFileSync(source, file);

const unwrap = doc => (doc.project && typeof doc.project === 'object' ? doc.project : doc);
const project = () => unwrap(JSON.parse(readFileSync(file, 'utf-8')));
const nodes = p => (p.boards || []).flatMap(b => b.nodes || []);
const target = process.argv[3]
  || nodes(project()).find(n => (n.data?.type || n.type) === 'dialogue' && typeof n.data?.text === 'string' && n.data.text)?.id;
assert(target, '專案裡找不到有台詞的對話卡，請在第二個參數指定卡片 id');
const before = nodes(project()).find(n => n.id === target).data.text;

const server = spawn('python3', ['serve.py', file, '--port', '0'], { cwd: root, stdio: ['ignore', 'pipe', 'inherit'] });
const exited = once(server, 'exit');
let browser;
let page;
const apiTrouble = [];
let blocked = 0;

try {
  let base;
  for await (const line of createInterface({ input: server.stdout })) {
    base = line.match(/預覽：(http:\/\/127\.0\.0\.1:\d+)/)?.[1];
    if (base) break;
  }
  assert(base, 'serve.py 沒有輸出預覽網址');
  assert.notEqual(new URL(base).port, '9333');

  browser = await chromium.launch({ executablePath: process.env.CHROME || '/opt/google/chrome/chrome', headless: true, args: ['--mute-audio'] });
  const context = await browser.newContext({ viewport: { width: 1400, height: 900 } });
  await context.route('**/*', route => {
    const u = new URL(route.request().url());
    if (u.origin === base) return route.continue();
    if (process.env.ONLINE && !u.pathname.startsWith('/api/')) return route.continue();
    blocked += 1;
    return route.abort();
  });
  page = await context.newPage();
  page.on('response', r => {
    const u = new URL(r.url());
    // /api/trpg/access 照線上回 403（沒開通 TRPG），是預期的
    if (u.pathname.startsWith('/api/') && r.status() >= 400 && u.pathname !== '/api/trpg/access') {
      apiTrouble.push(`${r.request().method()} ${u.pathname} ${r.status()}`);
    }
  });
  // 專案檔沒寫 id 時伺服器會補一個，以伺服器讀到的為準
  const pid = (await (await fetch(`${base}/api/lp/project`)).json()).id;
  const studio = `${base}/studio?project=${encodeURIComponent(pid)}`;

  const openCard = async () => {
    const node = page.locator(`.react-flow__node[data-id="${target}"]`);
    await node.waitFor({ state: 'attached', timeout: 30000 });
    await node.dblclick({ force: true });
    const box = page.locator('.rte-direct-preview').first();
    await box.waitFor({ state: 'attached', timeout: 10000 });
    return { text: () => box.evaluate(e => e.value ?? e.innerText) };
  };

  // 1. 打開
  await page.goto(studio, { waitUntil: 'domcontentloaded' });
  let ok = true;
  try { await page.locator(`.react-flow__node[data-id="${target}"]`).waitFor({ state: 'attached', timeout: 30000 }); } catch { ok = false; }
  const loginWall = await page.getByText('使用 Google 帳號繼續').count();
  step('打開編輯器、白板上看得到卡片', ok && !loginWall, loginWall ? '停在登入頁' : `卡片 ${target}`);
  assert(ok && !loginWall);

  // 2. 改一句台詞
  const box = await openCard();
  step('雙擊卡片打開卡片編輯器', (await box.text()).includes(before.slice(0, 4)), `原台詞「${before.slice(0, 20)}」`);
  const editor = page.getByText(before.slice(0, Math.min(before.length, 6)), { exact: false }).filter({ hasNot: page.locator('textarea') }).last();
  await editor.click();
  await page.keyboard.press('End');
  await page.keyboard.press('Control+End');
  await page.keyboard.type(marker);
  await page.getByRole('button', { name: '完成' }).click();
  step('在台詞後面打字、按完成', true, `加上「${marker}」`);

  // 3. 存檔：專案檔裡的台詞要改掉
  let saved = '';
  for (let i = 0; i < 40 && !saved.includes(marker); i++) {
    await page.waitForTimeout(250);
    try { saved = nodes(project()).find(n => n.id === target)?.data?.text || ''; } catch { /* 寫到一半，下一輪再讀 */ }
  }
  step('本機專案檔的台詞改了', saved.includes(marker), saved.slice(0, 60));
  assert(saved.includes(marker));
  const backups = existsSync(join(dir, '.studio-backups'));
  step('寫入前留了備份', backups, '.studio-backups/');

  // 4. 重開頁面，台詞還在
  await page.goto('about:blank');
  await page.goto(studio, { waitUntil: 'domcontentloaded' });
  const again = await openCard();
  const reread = await again.text();
  step('重開編輯器，台詞還在', reread.includes(marker), reread.slice(0, 60));
  assert(reread.includes(marker));
  await page.keyboard.press('Escape');

  // 5. 按播放：出現標題畫面 → 按「開始遊戲」→ 標題畫面收掉、進到第一張卡
  await page.goto(studio, { waitUntil: 'domcontentloaded' });
  await page.locator(`.react-flow__node[data-id="${target}"]`).waitFor({ state: 'attached', timeout: 30000 });
  await page.getByRole('button', { name: '播放' }).first().click();
  const start = page.getByText('開始遊戲', { exact: true }).first();
  let title = true;
  try { await start.waitFor({ state: 'visible', timeout: 15000 }); } catch { title = false; }
  step('按播放出現標題畫面', title);
  assert(title);
  await page.waitForTimeout(1500);   // 標題畫面淡入中按下去會被吃掉
  await start.click();
  let entered = false;
  for (let i = 0; i < 40 && !entered; i++) {
    await page.waitForTimeout(250);
    entered = !(await start.isVisible().catch(() => false));
  }
  await page.waitForTimeout(process.env.ONLINE ? 12000 : 2000);   // RPG 地圖要等圖載完
  await page.screenshot({ path: join(dir, 'play.png') });
  step('按開始遊戲進到第一張卡', entered, '截圖 play.png');
  assert(entered);

  step('編輯器打的 API 沒有失敗', apiTrouble.length === 0, apiTrouble.join('、') || `另擋掉 ${blocked} 個外部網址`);
  assert.equal(apiTrouble.length, 0);
  console.log(`全部通過。截圖：${join(dir, 'play.png')}`);
} catch (e) {
  console.error(e.message);
  await page?.screenshot({ path: join(dir, 'fail.png') }).catch(() => {});
  if (page) console.error('畫面上的字：' + (await page.innerText('body').catch(() => '')).slice(0, 300).replace(/\n+/g, ' | '));
  if (apiTrouble.length) console.error('失敗的 API：' + apiTrouble.join('、'));
  process.exitCode = 1;
} finally {
  await browser?.close();
  server.kill();
  await exited;
  if (!process.exitCode && !process.env.KEEP) rmSync(dir, { recursive: true, force: true });
  else console.log(`暫存資料夾留著：${dir}`);
}
