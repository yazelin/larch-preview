import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { existsSync } from 'node:fs';
import { createInterface } from 'node:readline';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright-core';

const root = fileURLToPath(new URL('../', import.meta.url));
const staging = new URL('../vendor/larch.new', import.meta.url);
const gamePath = '/webgame/localwebgame00001/index.html';

assert(!existsSync(staging), '等 vendor/larch.new 同步完成後再跑測試');
const server = spawn('python3', ['serve.py', 'fixtures/webgame/project.json', '--port', '0'], {
  cwd: root,
  stdio: ['ignore', 'pipe', 'inherit'],
});
const exited = once(server, 'exit');
const lines = createInterface({ input: server.stdout });
let browser;
let page;
const trouble = [];

try {
  let base;
  for await (const line of lines) {
    base = line.match(/預覽：(http:\/\/127\.0\.0\.1:\d+)/)?.[1];
    if (base) break;
  }
  assert(base, 'serve.py 沒有輸出預覽網址');
  assert.notEqual(new URL(base).port, '9333');

  browser = await chromium.launch({
    executablePath: '/opt/google/chrome/chrome',
    headless: true,
    args: ['--mute-audio'],
  });
  const context = await browser.newContext({ viewport: { width: 1100, height: 720 } });
  await context.route('**/*', route => {
    return new URL(route.request().url()).origin === base ? route.continue() : route.abort();
  });
  page = await context.newPage();
  page.setDefaultTimeout(15000);
  page.on('pageerror', error => trouble.push(error.message));
  page.on('response', response => {
    if (response.status() >= 400 && !new URL(response.url()).pathname.startsWith('/api/')) {
      trouble.push(`${response.status()} ${response.url()}`);
    }
  });

  const player = page.frameLocator('#player');
  const game = player.frameLocator('iframe.wgl-frame');
  const dialogue = text => player.locator('.vn2-text').filter({ hasText: text });

  async function startGame(previous) {
    await dialogue('門後有兩條路。').locator('.typing-caret.done').waitFor({ state: 'attached' });
    await player.locator('.vn2-box').click();
    const iframe = player.locator('iframe.wgl-frame');
    await iframe.waitFor();
    assert.equal(await iframe.getAttribute('src'), gamePath + '?fill=1');
    assert.equal(await iframe.getAttribute('sandbox'), 'allow-scripts allow-pointer-lock allow-orientation-lock');
    await game.getByRole('heading', { name: '選一扇門' }).waitFor();
    await game.locator('#connection').filter({ hasText: /^已連線至 game$/ }).waitFor();
    await game.locator('#score').filter({ hasText: /^7$/ }).waitFor();
    await game.locator('#previous').filter({ hasText: previous }).waitFor();
    assert.equal(await player.locator('.preview-plugin, .vn2-plugin-full').count(), 0);
  }

  await page.goto(base);
  await startGame('首次遊玩');
  await game.getByRole('button', { name: '試用 AI 聊天' }).click();
  await game.locator('#ai').filter({ hasText: 'larch-preview: 網頁遊戲的 AI 聊天在本機無法使用' }).waitFor();
  await game.getByRole('button', { name: '出口 A' }).click();
  await dialogue('你走過了 A 門。').waitFor();
  console.log('ok  遊戲載入、hello/welcome、params、變數寫回、AI 失敗回覆與出口 A');

  await page.reload();
  await startGame('已遊玩');
  await game.getByRole('button', { name: '出口 B' }).click();
  await dialogue('你走過了 B 門。').waitFor();
  console.log('ok  整頁重載後仍有存檔、出口 B');
} catch (error) {
  if (trouble.length) console.error(trouble.join('\n'));
  throw error;
} finally {
  try {
    await browser?.close();
  } finally {
    server.kill();
    await exited;
  }
}
