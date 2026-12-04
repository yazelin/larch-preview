#!/usr/bin/env python3
"""把 larch.ink 的前端抓成本機快取 vendor/larch/。index 的 hash 沒變就不動。"""
import argparse
from collections import deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import os
import re
import shutil
import signal
import sys
import time
import urllib.error
import urllib.request

BASE = 'https://larch.ink'
ROOT = os.path.dirname(os.path.abspath(__file__))
VENDOR = os.path.join(os.environ.get('LARCH_VENDOR_DIR') or os.path.join(ROOT, 'vendor'), 'larch')   # LARCH_VENDOR_DIR：Windows 版放使用者資料夾
SFX = ['rain', 'thunder', 'wind', 'waves', 'fire', 'footsteps', 'knock', 'whoosh', 'sting', 'heartbeat', 'chime']
MAX_WORKERS = 8
PROGRESS_EVERY = 100   # 每抓幾個檔案印一行進度（桌面程式的同步視窗看得到在動）
RETRY_WAIT_SECONDS = 120
MAX_CRAWL_ROUNDS = 4
REF = re.compile(r'(?:/?assets/|\./)([A-Za-z0-9_\-]+(?:\.[A-Za-z0-9_\-]+)*'
                 r'\.(?:js|mjs|css|woff2?|ttf|otf|png|svg|webp|jpe?g|gif|wasm|json|mp3))')


# 網站根目錄的圖（logo、favicon），不在 assets/ 底下
ROOT_REF = re.compile(r'["\'(`]/([A-Za-z0-9_\-]+\.(?:png|svg|ico|webp)'
                      r'|plugins/(?:[A-Za-z0-9_\-]+/)*[A-Za-z0-9_\-]+(?:\.[A-Za-z0-9_\-]+)*'
                      r'\.(?:png|webp|svg|jpe?g|gif|woff2?|otf|ttf|m4a|mp3|ogg|json))')
# plugins/ 底下是內建插件（例如 RPG）的字型、圖、音樂，放在網站根目錄而不是 assets/


def extract_refs(text):
    return sorted(set(REF.findall(text)))


def extract_root_refs(text):
    return sorted(set(ROOT_REF.findall(text)))


def version(html):
    m = re.search(r'assets/(index-[A-Za-z0-9_\-]+\.js)', html)
    if not m:
        raise ValueError('larch.ink 首頁找不到 index-*.js，平台可能改了打包方式')
    return m.group(1)


# Vite 打包出來的檔名尾巴是 8 碼 hash；這種檔抓不到一定是真的缺，不是字串碰巧長得像檔名
HASHED = re.compile(r'-[A-Za-z0-9_\-]{8}\.(?:js|mjs|css|woff2?)$')


class CrawlError(RuntimeError):
    def __init__(self, files, retryable, hashed_404=()):
        super().__init__('這些檔案抓不到，快取不完整，不更新：' + '、'.join(files))
        self.retryable = retryable
        self.hashed_404 = frozenset(hashed_404)   # 帶雜湊、回 404 的檔名（不含括號說明）


def get(url):
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code != 429 and e.code < 500 or attempt == 2:
                raise
            time.sleep(5 * (attempt + 1))
        except OSError:
            if attempt == 2:
                raise
            time.sleep(3)


def crawl(dest, html, tolerate=frozenset()):
    """tolerate：確認過是官網自己就缺的檔案，404 時只記下、不算失敗。"""
    os.makedirs(os.path.join(dest, 'assets'))
    os.makedirs(os.path.join(dest, 'sfx'))
    # Cloudflare 在官網 HTML 注入的 email-decode 腳本，本機不存在，留著會讓播放器顯示「資源載入失敗」整個起不來（2026-11-19）
    html = re.sub(r'<script[^>]*/cdn-cgi/[^>]*></script>', '', html)
    with open(os.path.join(dest, 'index.html'), 'w', encoding='utf-8') as f:
        f.write(html)
    queue = deque(extract_refs(html))
    seen, missing, roots = set(), [], set(extract_root_refs(html))
    fatal_404, fatal_other, hashed_404 = [], [], []
    futures = {}
    fetched = 0
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        while queue or futures:
            while queue and len(futures) < MAX_WORKERS:
                name = queue.popleft()
                if name in seen:
                    continue
                # 在排入執行緒池時標記，巢狀引用也不會重複下載。
                seen.add(name)
                future = executor.submit(get, f'{BASE}/assets/{name}')
                futures[future] = name
            if not futures:
                continue
            done, _ = wait(futures, return_when=FIRST_COMPLETED)
            for future in done:
                name = futures.pop(future)
                try:
                    data = future.result()
                except urllib.error.HTTPError as e:
                    if e.code == 404 and name in tolerate:
                        missing.append(f'{name}（官網本身也缺）')
                    elif e.code == 404 and HASHED.search(name):
                        fatal_404.append(f'{name}（{e.code}）')
                        hashed_404.append(name)
                    elif e.code != 404:
                        fatal_other.append(f'{name}（{e.code}）')
                    else:
                        missing.append(f'{name}（{e.code}）')
                    continue
                with open(os.path.join(dest, 'assets', name), 'wb') as f:
                    f.write(data)
                fetched += 1
                if fetched % PROGRESS_EVERY == 0:
                    print(f'已抓 {fetched} 個檔案…', flush=True)
                if name.endswith(('.js', '.mjs', '.css')):
                    text = data.decode('utf-8', 'replace')
                    queue.extend(extract_refs(text))
                    roots.update(extract_root_refs(text))
    os.makedirs(os.path.join(dest, 'root'))

    def fetch_root(name):
        try:
            return name, get(f'{BASE}/{name}'), None
        except urllib.error.HTTPError as e:
            return name, None, e

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        root_futures = [executor.submit(fetch_root, name) for name in sorted(roots)]
        for future in root_futures:
            name, data, error = future.result()
            if error:
                missing.append(f'/{name}（{error.code}）')
                continue
            os.makedirs(os.path.dirname(os.path.join(dest, 'root', name)), exist_ok=True)
            with open(os.path.join(dest, 'root', name), 'wb') as f:
                f.write(data)

    fatal = fatal_404 + fatal_other
    if fatal:
        raise CrawlError(fatal, retryable=bool(fatal_404) and not fatal_other, hashed_404=hashed_404)

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        sound_futures = [executor.submit(get, f'{BASE}/sfx/{s}.mp3') for s in SFX]
        sounds = [future.result() for future in sound_futures]
    for s, data in zip(SFX, sounds):
        with open(os.path.join(dest, 'sfx', s + '.mp3'), 'wb') as f:
            f.write(data)
    print(f'抓了 {len(seen) + len(roots) - len(missing)} 個檔案＋{len(SFX)} 個音效')
    if missing:
        print('抓不到（多半是字串裡碰巧長得像檔名）：' + '、'.join(missing))


def crawl_with_retries(dest, html):
    current_html = html
    current_version = version(current_html)
    tolerate, last_missing = frozenset(), None
    # 同一版本內最多 MAX_CRAWL_ROUNDS 輪；官網中途換版那輪丟棄、不算進去（2026-12-04 第 2 輪換版，
    # 4 輪上限來不及走完「記下缺檔→確認同一批→容許後重抓」）。總輪數另設上限，免得官網一直換版時停不下來。
    stable_rounds = 0
    for round_number in range(1, MAX_CRAWL_ROUNDS * 2 + 1):
        stable_rounds += 1
        shutil.rmtree(dest, ignore_errors=True)
        try:
            crawl(dest, current_html, tolerate)
            current_version = version(current_html)
            print(f'第 {round_number} 輪同步成功，版本：{current_version}')
            return current_version
        except CrawlError as e:
            if not e.retryable:
                print(f'第 {round_number} 輪遇到不可重試的下載錯誤。')
                raise
            if stable_rounds >= MAX_CRAWL_ROUNDS or round_number == MAX_CRAWL_ROUNDS * 2:
                print(f'第 {round_number} 輪仍有帶雜湊檔案 404，已達重試上限。')
                raise

            fresh_url = f'{BASE}/?sync={time.time_ns()}'
            fresh_html = get(fresh_url).decode('utf-8')
            fresh_version = version(fresh_html)
            if fresh_version != current_version:
                print(f'第 {round_number} 輪遇到帶雜湊檔案 404，首頁版本由 {current_version} 變為 {fresh_version}，丟棄本輪並重抓。')
                tolerate, last_missing = frozenset(), None
                stable_rounds = 0
            elif e.hashed_404 == last_missing and current_version not in e.hashed_404:
                # 隔了一輪、版本沒變，還是同一批檔案 404：官網自己就缺（2026-11-27 起第五屆活動頁的
                # FifthChallengePage-*.js/.css 在官網就是 404），容許它們缺、只警告，下一輪照常更新。
                # 入口 index-*.js 缺了一定是壞的，不在容許範圍。
                tolerate = e.hashed_404
                print(f'第 {round_number} 輪：同一批檔案連兩輪 404 且版本沒變，判定官網本身就缺，容許後重抓：'
                      + '、'.join(sorted(tolerate)))
            else:
                print(f'第 {round_number} 輪遇到帶雜湊檔案 404，首頁版本仍為 {current_version}，等待 {RETRY_WAIT_SECONDS} 秒後重抓。')
                last_missing = e.hashed_404
                time.sleep(RETRY_WAIT_SECONDS)
            current_html = fresh_html
            current_version = fresh_version
    raise AssertionError('爬取輪數超出設定')


def output(changed):
    if os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a') as f:
            f.write(f'changed={"true" if changed else "false"}\n')


def swap(new):
    """新抓好的換上去：舊的先改名成 .old、新的改名進來、再刪舊的。
    以前是先刪舊的再改名，中途被打斷（取消、關機）就兩份都沒有。換版途中收到 SIGTERM 會做完才結束。"""
    global _swapping
    old = VENDOR + '.old'
    _swapping = True
    try:
        shutil.rmtree(old, ignore_errors=True)
        if os.path.exists(VENDOR):
            os.rename(VENDOR, old)
        os.rename(new, VENDOR)
    finally:
        _swapping = False
    shutil.rmtree(old, ignore_errors=True)
    if _pending_stop:
        sys.exit(130)


def recover():
    """上次換版做到一半（vendor/larch 不見、.old 還在）就把舊的放回去；下載到一半的 .new 刪掉。"""
    old = VENDOR + '.old'
    if not os.path.exists(VENDOR) and os.path.exists(old):
        os.rename(old, VENDOR)
        print('上次更新被打斷，已還原原本的官方前端。')


_swapping = False
_pending_stop = False


def on_sigterm(signum, frame):
    """桌面程式按「取消」送 SIGTERM：下載中就結束（main 會刪掉 .new），換版中先做完。"""
    global _pending_stop
    if _swapping:
        _pending_stop = True
        return
    raise Cancelled()


class Cancelled(BaseException):
    pass


def main():
    signal.signal(signal.SIGTERM, on_sigterm)
    recover()
    ap = argparse.ArgumentParser()
    ap.add_argument('--force', action='store_true')
    a = ap.parse_args()
    try:
        html = get(BASE + '/').decode('utf-8')
    except OSError as e:   # 沒網路、DNS 失敗、larch.ink 掛了：講清楚，不丟一長串 traceback
        print(f'連不上 larch.ink，沒辦法下載官方前端（{getattr(e, "reason", e)}）。確認網路連線後再試一次；原本的官方前端沒有動。', flush=True)
        return 3
    ver = version(html)
    vfile = os.path.join(VENDOR, 'VERSION')
    if os.path.exists(vfile):
        with open(vfile) as f:
            old = f.read().strip()
    else:
        old = None
    if ver == old and not a.force:
        print(f'已是最新：{ver}')
        return output(False)
    tmp = VENDOR + '.new'
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        ver = crawl_with_retries(tmp, html)
    except Cancelled:
        shutil.rmtree(tmp, ignore_errors=True)
        print('已取消，原本的官方前端沒有動。', flush=True)
        return 130
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    if ver == old and not a.force:
        shutil.rmtree(tmp, ignore_errors=True)
        print(f'已是最新：{ver}')
        return output(False)
    with open(os.path.join(tmp, 'VERSION'), 'w') as f:
        f.write(ver + '\n')
    swap(tmp)
    print(f'已更新：{old} → {ver}')
    output(True)


if __name__ == '__main__':
    sys.exit(main())
