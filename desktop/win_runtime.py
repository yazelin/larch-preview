#!/usr/bin/env python3
"""組 Windows 版安裝檔要帶的執行環境：desktop/win-runtime/{python,app}/。

Windows 的朋友不會有 python，也不會 clone 這個 repo，所以安裝檔自己帶：
- python/：python.org 的「嵌入版」Python（免安裝、約 11 MB）＋ Pillow（上傳圖片轉 WebP、縮圖用）
- app/：serve.py、sync.py、lp/、shell/、desktop/helper.py

官方前端不放進來（那是 Larch 的程式碼），第一次開程式時下載到使用者資料夾。
在 Linux 也能跑（Pillow 用 pip 的 --platform 抓 Windows 版的 wheel），CI 在 Windows runner 上跑。

用法：python3 desktop/win_runtime.py [--out desktop/win-runtime]
"""
import argparse
import io
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY_VERSION = '3.12.10'          # 3.12 最後一個有出 Windows 安裝檔的版本
PY_TAG = 'python312'
EMBED_URL = f'https://www.python.org/ftp/python/{PY_VERSION}/python-{PY_VERSION}-embed-amd64.zip'
WHEELS = ['pillow']

APP_FILES = ['serve.py', 'sync.py', 'LICENSE', 'desktop/helper.py']
APP_DIRS = ['lp', 'shell']


def skip(name):
    return name == '__pycache__' or name.endswith(('.pyc', '.test.mjs'))


def build_python(dest):
    print(f'下載嵌入版 Python {PY_VERSION}…', flush=True)
    with urllib.request.urlopen(EMBED_URL, timeout=120) as r:
        zipfile.ZipFile(io.BytesIO(r.read())).extractall(dest)
    site = os.path.join(dest, 'Lib', 'site-packages')
    os.makedirs(site, exist_ok=True)
    print('裝 Windows 版 Pillow…', flush=True)
    subprocess.run([sys.executable, '-m', 'pip', 'install', '--quiet', '--no-compile', '--target', site,
                    '--only-binary=:all:', '--platform', 'win_amd64', '--python-version', PY_VERSION[:4].replace('.', ''),
                    '--implementation', 'cp', *WHEELS], check=True)
    # 嵌入版靠 ._pth 決定 sys.path（有這個檔就不看 PYTHONPATH、也不自動加腳本所在資料夾）：
    # 標準函式庫、自己的資料夾、site-packages、app（serve.py 用 from lp import …）
    with open(os.path.join(dest, PY_TAG + '._pth'), 'w', newline='\r\n') as f:
        f.write(f'{PY_TAG}.zip\n.\nLib\\site-packages\n..\\app\n')


def build_app(dest):
    for rel in APP_FILES:
        out = os.path.join(dest, rel)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        shutil.copy2(os.path.join(ROOT, rel), out)
    for d in APP_DIRS:
        shutil.copytree(os.path.join(ROOT, d), os.path.join(dest, d),
                        ignore=lambda _dir, names: [n for n in names if skip(n)])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=os.path.join(ROOT, 'desktop', 'win-runtime'))
    ap.add_argument('--app-only', action='store_true', help='只更新 app/（python/ 已經有了）')
    a = ap.parse_args()
    app = os.path.join(a.out, 'app')
    shutil.rmtree(app, ignore_errors=True)
    build_app(app)
    py = os.path.join(a.out, 'python')
    if not a.app_only or not os.path.isdir(py):
        shutil.rmtree(py, ignore_errors=True)
        build_python(py)
    n = sum(len(f) for _, _, f in os.walk(a.out))
    print(f'完成：{a.out}（{n} 個檔案）')


if __name__ == '__main__':
    main()
