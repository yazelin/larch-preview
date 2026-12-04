// 桌面外殼注入到本機頁面的程式（desktop/src-tauri/src/inject.js）：
// 存檔 409 要出提示、GET 的 409 不出；拖進 .zip 交給外殼匯入，其他檔案照常給編輯器。
// 用 headless Chrome 跑，外殼的 __TAURI_INTERNALS__ 用假的記下呼叫。
// 執行：node tests/test_desktop_inject.mjs
import { readFileSync } from 'node:fs';
import { chromium } from 'playwright-core';

const INJECT = readFileSync(new URL('../desktop/src-tauri/src/inject.js', import.meta.url), 'utf8');
const ORIGIN = 'http://127.0.0.1:47999';
const MOCK = `window.__calls = [];
window.__TAURI_INTERNALS__ = { invoke: (cmd, args, opts) => { window.__calls.push({ cmd, args: args instanceof Uint8Array ? { bytes: args.length } : args, opts });
  if (cmd === 'env_info') return Promise.resolve({ current: '/p/a/project.json', recent: [{ path: '/p/a/project.json', name: '測試專案甲', exists: true }, { path: '/p/b/project.json', name: '測試專案乙', exists: true }] });
  return Promise.resolve(); } };`;

const browser = await chromium.launch({ executablePath: process.env.CHROME || '/opt/google/chrome/chrome', headless: true });
const page = await browser.newPage();
await page.route(`${ORIGIN}/**`, (route) => {
  const req = route.request();
  if (req.url().includes('/api/account/projects/')) return route.fulfill({ status: 409, contentType: 'application/json', body: '{"error":"conflict"}' });
  return route.fulfill({ status: 200, contentType: 'text/html', body: '<!doctype html><title>t</title><body>studio</body>' });
});
await page.addInitScript(MOCK);
await page.addInitScript(INJECT);
await page.goto(`${ORIGIN}/studio`);

let failed = 0;
const check = (name, ok, detail) => { console.log(`${ok ? 'ok ' : 'NG '} ${name}${ok ? '' : '：' + JSON.stringify(detail)}`); if (!ok) failed++; };

// GET 的 409 不出提示
await page.evaluate(() => fetch('/api/account/projects/p1'));
check('GET 撞 409 不出提示', await page.locator('#lsl-banner').count() === 0);

// PUT 的 409 出提示並回報
await page.evaluate(() => fetch('/api/account/projects/p1', { method: 'PUT', body: '{}' }));
const banner = page.locator('#lsl-banner');
const text = (await banner.count()) ? await banner.innerText() : '';
check('PUT 撞 409 出提示', text.includes('被外部改過'), text);
const calls1 = await page.evaluate(() => window.__calls);
check('回報 conflict 給外殼', calls1.some((c) => c.cmd === 'page_report' && c.args.kind === 'conflict'), calls1);
check('提示有重新整理按鈕', await page.getByRole('button', { name: '重新整理' }).count() === 1);
await page.getByRole('button', { name: '關閉提示' }).click();
check('提示可以關掉', await page.locator('#lsl-banner').count() === 0);

// 拖進 zip：攔下來送原始位元組給外殼
async function drop(name, type, size) {
  return page.evaluate(({ name, type, size }) => {
    const dt = new DataTransfer();
    dt.items.add(new File([new Uint8Array(size)], name, { type }));
    const ev = new DragEvent('drop', { dataTransfer: dt, bubbles: true, cancelable: true });
    let reachedPage = false;
    const listener = () => { reachedPage = true; };
    document.body.addEventListener('drop', listener);
    document.body.dispatchEvent(ev);
    document.body.removeEventListener('drop', listener);
    return { prevented: ev.defaultPrevented, reachedPage };
  }, { name, type, size });
}
const z = await drop('香布纏.zip', 'application/zip', 1234);
await page.waitForTimeout(200);
const calls2 = await page.evaluate(() => window.__calls.filter((c) => c.cmd === 'import_zip_bytes'));
check('zip 被攔下、不交給編輯器', z.prevented && !z.reachedPage, z);
check('zip 內容與檔名送給外殼', calls2.length === 1 && calls2[0].args.bytes === 1234 &&
  decodeURIComponent(calls2[0].opts.headers['x-name']) === '香布纏.zip', calls2);

const png = await drop('bg.png', 'image/png', 10);
check('圖片照常交給編輯器', !png.prevented && png.reachedPage, png);

// 上方浮動選單（取代原生選單列）
const actions = () => page.evaluate(() => window.__calls.filter((c) => c.cmd === 'menu_action').map((c) => c.args.id));
await page.evaluate(() => { window.__calls = []; });
await page.waitForSelector('#lsl-bar');
check('浮動選單顯示目前專案名', (await page.locator('#lsl-bar .name').innerText()) === '測試專案甲');
check('目前在編輯，編輯按鈕是按下狀態', (await page.locator('#lsl-bar [data-view="studio"]').getAttribute('aria-pressed')) === 'true');
await page.locator('#lsl-bar [data-view="play"]').click();
await page.locator('#lsl-bar [data-view="board"]').click();
await page.locator('#lsl-bar .proj').click();
check('專案選單打得開', await page.locator('#lsl-menu').isVisible());
check('最近開啟列出兩個專案', (await page.locator('#lsl-menu [data-id^="recent_"]').count()) === 2);
await page.keyboard.press('ArrowDown');
check('方向鍵移到下一項', (await page.evaluate(() => document.activeElement.dataset.id)) === 'open_file');
await page.keyboard.press('Escape');
check('Esc 關掉選單', (await page.locator('#lsl-menu').count()) === 0);
for (const id of ['export_zip', 'push_larch', 'recent_1', 'launcher']) {
  await page.locator('#lsl-bar .proj').click();
  await page.locator(`#lsl-menu [data-id="${id}"]`).click();
}
await page.locator('#lsl-bar .proj').click();
await page.mouse.click(1200, 690);
check('點選單外面會關掉', (await page.locator('#lsl-menu').count()) === 0);
for (const k of ['Control+Shift+O', 'Control+O', 'Control+1', 'Control+2', 'Control+3', 'Control+R', 'F12', 'Control+Q']) await page.keyboard.press(k);
await page.waitForTimeout(100);
const got = await actions();
const want = ['view_play', 'view_board', 'export_zip', 'push_larch', 'recent_1', 'launcher',
  'launcher', 'open_file', 'view_studio', 'view_play', 'view_board', 'reload', 'devtools', 'quit'];
check('按鈕、選單項目、快捷鍵都送出對的動作', JSON.stringify(got) === JSON.stringify(want), got);

await browser.close();
console.log(failed ? `${failed} 項失敗` : '全部通過');
process.exit(failed ? 1 : 0);
