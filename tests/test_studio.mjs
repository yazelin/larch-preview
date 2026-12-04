// 本機 Studio 檢查：用官方編輯器打開專案 → 改一句台詞 → 存檔 → 確認專案檔改了 → 重開還在 → 按播放能玩
// → 上傳素材 → AI 生圖（假的 .11，不花額度）→ 記下版本、還原 → 本機工具面板。
// 每次 sync.py 換了 Larch 前端之後跑一次，路由層哪支端點對不上會在這裡現形。
//
//   node tests/test_studio.mjs                          # 用 fixtures/minimal
//   node tests/test_studio.mjs path/to/project.json [卡片id]
//
// TRACE=1 會印出編輯器打的每支 API。
// 專案所在的整個資料夾（素材一起，.studio-backups 除外）會先複製到暫存資料夾，原檔不動。
// 生圖打的是測試自己開的假 .11 伺服器，設定檔用 LARCH_PREVIEW_CONFIG 指到暫存資料夾，排隊資料夾也在暫存資料夾裡。瀏覽器擋掉所有本機以外的網址，等於離線操作；
// 素材放在 R2、jsDelivr 的專案要看圖載入，加 ONLINE=1 放行外部網址（API 一樣只打本機）。
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { cpSync, existsSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { crc32, deflateSync } from 'node:zlib';
import { tmpdir } from 'node:os';
import { basename, dirname, join } from 'node:path';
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
cpSync(dirname(source), dir, { recursive: true, filter: f => !f.includes('.studio-backups') && !f.includes('node_modules') });
const file = join(dir, basename(source));

// 測試用的小圖：綠底中間一塊紅（生圖、上傳都用它）
const png = () => {
  const w = 64, h = 64, rows = [];
  for (let y = 0; y < h; y++) {
    const row = Buffer.alloc(1 + w * 3);
    for (let x = 0; x < w; x++) {
      const red = x >= 20 && x < 44 && y >= 20 && y < 44;
      row.set(red ? [255, 0, 0] : [0, 255, 0], 1 + x * 3);
    }
    rows.push(row);
  }
  const chunk = (type, data) => {
    const len = Buffer.alloc(4); len.writeUInt32BE(data.length);
    const crc = Buffer.alloc(4); crc.writeUInt32BE(crc32(Buffer.concat([Buffer.from(type), data])));
    return Buffer.concat([len, Buffer.from(type), data, crc]);
  };
  const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr.set([8, 2, 0, 0, 0], 8);
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk('IHDR', ihdr), chunk('IDAT', deflateSync(Buffer.concat(rows))), chunk('IEND', Buffer.alloc(0))]);
};
const uploadPng = join(dir, 'lp-test-upload.png');
writeFileSync(uploadPng, png());

// 假的 .11 codex-image：收一張工作、下一次查詢就說畫好了
const stubCalls = [];
const stub = createServer((req, res) => {
  stubCalls.push(`${req.method} ${req.url} ${req.headers.authorization === 'Bearer test-key' ? 'key' : 'nokey'}`);
  req.resume();
  if (req.method === 'POST' && req.url === '/v1/images/jobs') return res.end(JSON.stringify({ id: 'stub-1' }));
  if (req.url === '/v1/images/jobs/stub-1') return res.end(JSON.stringify({ status: 'succeeded', images: [{ url: '/files/stub-1.png' }] }));
  if (req.url === '/files/stub-1.png') { res.setHeader('Content-Type', 'image/png'); return res.end(png()); }
  res.statusCode = 404; res.end('{}');
});
await new Promise(r => stub.listen(0, '127.0.0.1', r));
const cfgPath = join(dir, 'studio-test-config.json');
writeFileSync(cfgPath, JSON.stringify({ image: { provider: 'dot11', base: `http://127.0.0.1:${stub.address().port}`, key: 'test-key',
  queueDir: join(dir, '.queue'), poll: 0.2 }, github: { repo: '' } }));

const unwrap = doc => (doc.project && typeof doc.project === 'object' ? doc.project : doc);
const project = () => unwrap(JSON.parse(readFileSync(file, 'utf-8')));
const nodes = p => (p.boards || []).flatMap(b => b.nodes || []);
const target = process.argv[3]
  || nodes(project()).find(n => (n.data?.type || n.type) === 'dialogue' && typeof n.data?.text === 'string' && n.data.text)?.id;
assert(target, '專案裡找不到有台詞的對話卡，請在第二個參數指定卡片 id');
const before = nodes(project()).find(n => n.id === target).data.text;

const server = spawn('python3', ['serve.py', file, '--port', '0'], { cwd: root, stdio: ['ignore', 'pipe', 'inherit'], env: { ...process.env, LARCH_PREVIEW_CONFIG: cfgPath } });
const exited = once(server, 'exit');
let browser;
let page;
const apiTrouble = [];
const assetTrouble = [];
let assetOk = 0;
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
  // 換一個新分頁：同一分頁重新整理時，編輯器會把剛才的試玩畫面開回來
  const freshPage = async () => {
    await page?.close();
    page = await context.newPage();
    page.on('response', r => {
      const u = new URL(r.url());
      if (process.env.TRACE && u.pathname.startsWith('/api/')) console.log(`  ${r.request().method()} ${u.pathname} ${r.status()}`);
      // /api/trpg/access 照線上回 403（沒開通 TRPG），是預期的
      if (u.pathname.startsWith('/api/') && r.status() >= 400 && u.pathname !== '/api/trpg/access') {
        apiTrouble.push(`${r.request().method()} ${u.pathname} ${r.status()}`);
      }
      // 專案資料夾裡的素材（相對路徑，伺服器送成 /files/…）
      const rel = decodeURIComponent(u.pathname).replace(/^\/(files|studio)\//, '/').slice(1);
      if (u.origin === base && rel && !rel.startsWith('api/') && existsSync(join(dir, rel)) && rel !== basename(file)) {
        if (r.status() >= 400) assetTrouble.push(`${u.pathname} ${r.status()}`); else assetOk += 1;
      }
    });
  };
  await freshPage();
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
  const toolsHidden = !(await page.locator('#lp-tools-button').isVisible());
  step('試玩時「本機工具」按鈕收起來', toolsHidden);
  assert(toolsHidden);

  const media = () => project().media || [];
  const waitFor = async (cond, ms) => {
    for (let t = 0; t < ms; t += 250) { if (cond()) return true; await page.waitForTimeout(250); }
    return cond();
  };

  // 6. 上傳素材：存進專案資料夾 media/uploads/，專案裡記相對路徑
  await freshPage();
  await page.goto(studio, { waitUntil: 'domcontentloaded' });
  await page.locator(`.react-flow__node[data-id="${target}"]`).waitFor({ state: 'attached', timeout: 30000 });
  await page.locator('button[title="專案素材"]').click();
  await page.locator('input[type=file]').first().setInputFiles(uploadPng);
  await page.getByText(/^上傳 1 個素材$/).click({ timeout: 3000 }).catch(() => {});   // 有的版本選了檔案就直接上傳
  const uploaded = await waitFor(() => media().some(m => /^media\/uploads\/.+/.test(m.url) && existsSync(join(dir, m.url))), 15000);
  step('上傳素材存進專案資料夾', uploaded, media().map(m => m.url).filter(u => u.startsWith('media/uploads/')).join('、'));
  assert(uploaded);

  // 7. AI 生圖：送到假 .11 → 存成 media/ai/*.webp → 按「使用這張」加進專案素材
  await page.getByText('AI 生成', { exact: true }).first().click();
  await page.locator('textarea').first().fill('測試用的背景');
  await page.getByText('開始生成', { exact: true }).first().click();
  let generated = true;
  try { await page.getByText('使用這張', { exact: true }).first().waitFor({ state: 'visible', timeout: 30000 }); } catch { generated = false; }
  step('AI 生圖送到 .11 並顯示結果', generated, stubCalls.slice(0, 3).join('、'));
  assert(generated);
  assert(stubCalls.filter(c => c.includes(' /v1/')).every(c => c.endsWith(' key')), '呼叫 .11 API 要帶金鑰');
  await page.getByText('使用這張', { exact: true }).first().click();
  const used = await waitFor(() => media().some(m => /^media\/ai\/.+\.webp$/.test(m.url) && existsSync(join(dir, m.url))), 15000);
  step('按「使用這張」，圖存進 media/ai/ 並加進專案素材', used, media().map(m => m.url).filter(u => u.startsWith('media/ai/')).join('、'));
  assert(used);
  await page.keyboard.press('Escape');

  // 8. 版本紀錄：記下一版、列得出來、還原到最舊那份
  await freshPage();
  await page.goto(studio, { waitUntil: 'domcontentloaded' });
  await page.locator(`.react-flow__node[data-id="${target}"]`).waitFor({ state: 'attached', timeout: 30000 });
  await page.getByRole('button', { name: '版本紀錄' }).click();
  await page.getByText('記下這個版本', { exact: true }).first().click();
  const backupsDir = join(dir, '.studio-backups');
  // 編輯器只有在「手上那份跟伺服器那份對不起來」時才會送復原紀錄；上傳、生圖之後不該出現
  const stray = readdirSync(backupsDir).filter(f => f.endsWith('.recovery'));
  step('上傳、生圖之後編輯器沒有判成衝突', stray.length === 0, stray.join('、'));
  assert.equal(stray.length, 0);
  const manual = await waitFor(() => readdirSync(backupsDir).some(f => f.endsWith('.manual')), 10000);
  step('「記下這個版本」存進 .studio-backups', manual, readdirSync(backupsDir).join('、'));
  assert(manual);
  await page.locator('button:has-text("還原")').last().click();
  await page.getByText('確定還原', { exact: true }).click();
  const restored = await waitFor(() => readdirSync(backupsDir).some(f => f.endsWith('.before-restore')), 10000);
  step('還原版本，還原前那份有留下來', restored);
  assert(restored);

  // 9. 本機工具面板：打得開、生圖狀態讀到設定
  await freshPage();
  await page.goto(studio, { waitUntil: 'domcontentloaded' });
  await page.locator('#lp-tools-button').click({ timeout: 30000 });
  const panel = page.frameLocator('#lp-tools-layer iframe');
  let status = '';
  for (let i = 0; i < 20 && !status; i++) { await page.waitForTimeout(250); status = await panel.locator('#image-status').innerText().catch(() => ''); }
  step('本機工具面板打得開、讀到生圖設定', status.includes('.11'), status);
  assert(status.includes('.11'));
  await page.keyboard.press('Escape');

  step('專案資料夾裡的素材都載得到', assetTrouble.length === 0 && assetOk > 0, assetTrouble.join('、') || `${assetOk} 個`);
  assert.equal(assetTrouble.length, 0);
  assert(assetOk > 0);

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
  stub.close();
  server.kill();
  await exited;
  if (!process.exitCode && !process.env.KEEP) rmSync(dir, { recursive: true, force: true });
  else console.log(`暫存資料夾留著：${dir}`);
}
