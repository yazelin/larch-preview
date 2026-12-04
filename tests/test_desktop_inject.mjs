// 桌面外殼注入到本機頁面的程式（desktop/src-tauri/src/inject.js）：
// 存檔 409 要出提示、GET 的 409 不出；拖進 .zip 交給外殼匯入，其他檔案照常給編輯器。
// 用 headless Chrome 跑，外殼的 __TAURI_INTERNALS__ 用假的記下呼叫。
// 執行：node tests/test_desktop_inject.mjs
import { readFileSync } from 'node:fs';
import { chromium } from 'playwright-core';

const INJECT = readFileSync(new URL('../desktop/src-tauri/src/inject.js', import.meta.url), 'utf8');
const ORIGIN = 'http://127.0.0.1:47999';
const MOCK = `window.__calls = [];
window.__TAURI_INTERNALS__ = { invoke: (cmd, args, opts) => { window.__calls.push({ cmd, args: args instanceof Uint8Array ? { bytes: args.length } : args, opts }); return Promise.resolve(); } };`;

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

await browser.close();
console.log(failed ? `${failed} 項失敗` : '全部通過');
process.exit(failed ? 1 : 0);
