// 確認視窗（shell/confirm.js）：取代 confirm()／alert() 的 Larch 風格對話框。
// 驗：Esc＝取消、Enter 按焦點所在的鈕；會蓋掉資料的動作（danger）預設焦點在「取消」；改動清單太長可以捲；
// 開著時預覽頁的快捷鍵（F 開回饋）不會觸發；推送前的確認在雲端視窗上面、按取消不會送出推送。
// 執行：node tests/test_confirm.mjs
import { chromium } from 'playwright-core';
import { spawn } from 'node:child_process';
import { cpSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const dir = mkdtempSync(join(tmpdir(), 'larch-confirm-'));
cpSync('fixtures/demo', dir, { recursive: true });
const server = spawn('python3', ['serve.py', join(dir, 'project.json'), '--port', '0'], { stdio: ['ignore', 'pipe', 'inherit'] });
const BASE = await new Promise((ok, bad) => {
  server.stdout.on('data', (d) => { const m = d.toString().match(/預覽：(http:\/\/127\.0\.0\.1:\d+)/); if (m) ok(m[1]); });
  server.on('exit', (c) => bad(new Error(`serve.py 結束了（${c}）`)));
});

let failed = 0;
const check = (name, ok, detail) => { console.log(`${ok ? 'ok ' : 'NG '} ${name}${ok ? '' : '：' + JSON.stringify(detail)}`); if (!ok) failed++; };
const browser = await chromium.launch({ executablePath: process.env.CHROME || '/opt/google/chrome/chrome', headless: true });

try {
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  let nativeDialogs = 0;
  page.on('dialog', (d) => { nativeDialogs++; d.dismiss(); });
  await page.goto(BASE + '/shell/tools.html');
  await page.waitForFunction(() => !!window.LarchConfirm);

  const ask = (opts) => page.evaluate((o) => { window.__r = 'pending'; window.LarchConfirm(o).then((v) => { window.__r = v; }); }, opts);
  const result = () => page.evaluate(() => window.__r);
  const focused = () => page.evaluate(() => document.activeElement?.dataset?.act || document.activeElement?.tagName);

  await ask({ title: '把這些改動推上 Larch 雲端？', message: '雲端那份會被蓋掉。', detail: 'a\nb', okText: '推送', danger: true });
  check('會蓋掉資料的動作：預設焦點在「取消」', (await focused()) === 'cancel', await focused());
  check('按鈕是中文：取消／推送', (await page.innerText('.lu-confirm [data-act="cancel"]')) === '取消' && (await page.innerText('.lu-confirm [data-act="ok"]')) === '推送');
  await page.keyboard.press('Enter');
  await page.waitForFunction(() => window.__r !== 'pending');
  check('danger 時直接按 Enter＝取消（不會誤推）', (await result()) === false, await result());
  check('關掉後確認視窗從頁面拿掉', (await page.locator('.lu-confirm').count()) === 0);

  await ask({ title: '一般確認', message: '要繼續嗎？' });
  check('一般確認：預設焦點在「確定」', (await focused()) === 'ok', await focused());
  await page.keyboard.press('Enter');
  await page.waitForFunction(() => window.__r !== 'pending');
  check('一般確認按 Enter＝確定', (await result()) === true);

  await ask({ title: '一般確認', message: '要繼續嗎？' });
  await page.keyboard.press('Escape');
  await page.waitForFunction(() => window.__r !== 'pending');
  check('Esc＝取消', (await result()) === false);

  await ask({ title: '推送', detail: Array.from({ length: 200 }, (_, i) => `　改　主線／第 ${i + 1} 張卡（text）`).join('\n'), okText: '推送', danger: true });
  const box = await page.evaluate(() => { const d = document.querySelector('.lu-confirm-detail'); const dlg = document.querySelector('.lu-confirm').getBoundingClientRect();
    return { scroll: d.scrollHeight > d.clientHeight, overflow: getComputedStyle(d).overflowY, fits: dlg.bottom <= innerHeight && dlg.top >= 0,
      okVisible: document.querySelector('.lu-confirm [data-act="ok"]').getBoundingClientRect().bottom <= innerHeight }; });
  check('改動清單很長時在框裡捲動，視窗與按鈕都在畫面內', box.scroll && box.overflow === 'auto' && box.fits && box.okVisible, box);
  await page.click('.lu-confirm [data-act="ok"]');
  await page.waitForFunction(() => window.__r !== 'pending');
  check('按「推送」＝確定', (await result()) === true);
  check('全程沒有跳出瀏覽器原生的 confirm／alert', nativeDialogs === 0, nativeDialogs);

  // 預覽頁：雲端視窗上的推送確認
  const p2 = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  p2.on('dialog', (d) => { nativeDialogs++; d.dismiss(); });
  let pushes = 0;
  await p2.route('**/api/lp/sync/diff', (r) => r.fulfill({ json: { ok: true, title: '測試專案', etag: '"e1"', revision: 6, lines: ['改了 1 張卡'],
    diff: { same: false, boards: [{ name: '主線', changed: [{ label: '開場', fields: ['text'] }], added: [], removed: [] }] } } }));
  await p2.route('**/api/lp/sync/push', (r) => { pushes++; return r.fulfill({ json: { ok: true, revision: 7 } }); });
  await p2.route('**/api/lp/sync/info', (r) => r.fulfill({ json: { projectId: 'project-test', hasKey: true } }));
  await p2.goto(BASE + '/');
  await p2.waitForSelector('#sync-open');
  await p2.waitForTimeout(1500);
  await p2.click('#sync-open');
  await p2.waitForSelector('#sync-dialog[open]');
  await p2.click('#sync-push-btn');
  await p2.waitForSelector('.lu-confirm[open]');
  const detail = await p2.innerText('.lu-confirm-detail');
  check('推送前確認列出每張改了的卡', detail.includes('主線／開場（text）') && detail.includes('雲端版本 6'), detail);
  const top = await p2.evaluate(() => document.elementFromPoint(innerWidth / 2, innerHeight / 2)?.closest('dialog')?.className || '');
  check('確認視窗疊在雲端視窗上面', top.includes('lu-confirm'), top);
  await p2.keyboard.press('f');
  check('確認視窗開著時按 F 不會開回饋', !(await p2.evaluate(() => document.getElementById('fb').open)));
  await p2.keyboard.press('Escape');
  await p2.waitForSelector('.lu-confirm', { state: 'detached' });
  check('按取消（Esc）：沒有送出推送、雲端視窗還開著', pushes === 0 && await p2.evaluate(() => document.getElementById('sync-dialog').open), { pushes });
  await p2.click('#sync-push-btn');
  await p2.waitForSelector('.lu-confirm[open]');
  await p2.click('.lu-confirm [data-act="ok"]');
  await p2.waitForFunction(() => !document.getElementById('sync-dialog').open, null, { timeout: 5000 });
  check('按推送：送出一次推送', pushes === 1, { pushes });
  check('預覽頁也沒有跳出原生對話框', nativeDialogs === 0, nativeDialogs);
} finally {
  await browser.close();
  server.kill();
  rmSync(dir, { recursive: true, force: true });
}
console.log(failed ? `${failed} 項失敗` : '全部通過');
process.exit(failed ? 1 : 0);
