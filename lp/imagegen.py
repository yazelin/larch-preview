"""本機 Studio 的 AI 生圖：編輯器打的 /api/akarion/ai/image/* 轉給 .11 的 codex-image-service。

編輯器那邊的協定（官方前端 AiJobProgress 模組，2026-12-04 讀碼）：
  POST /api/akarion/ai/image/jobs        {requestId, prompt, kind, quality, mode, style, references[], size, source…}
  GET  /api/akarion/ai/image/jobs/<id>   → {status: queued|running|completed|failed, image_url, error, credits_charged, model}
  GET  /api/akarion/ai/image/jobs?purpose=…  → {jobs: […]}   重新整理後把還在跑的工作接回來
  POST /api/akarion/ai/image/jobs/<id>/dismiss | cancel
  GET  /api/akarion/ai/image/status      → {configured, allowed, kinds, credits…}
另外兩支同步的：character-expression（換表情，回 {url}）、remove-background（去背，回 {url}）。

.11 那邊：POST /v1/images/jobs → {id}；GET /v1/images/jobs/<id> → {status: succeeded|failed…, images[0].url}。
送單前走 ~/.cache/cg_jobs 的排隊（跟 larch-taoyuan 的 cg_jobs.py 同一套檔案），
所以不管哪支程式在產圖，都照同一個間隔送，.11 的後台也看得到每一張。

產出一律轉 WebP 存進專案資料夾的 media/ai/，回給編輯器的是相對路徑，專案 JSON 裡留的也是相對路徑。
"""
import base64
try:
    import fcntl   # Windows 沒有；那裡生圖預設關閉，排隊鎖退回不上鎖
except ImportError:
    fcntl = None
import io
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
import uuid

from lp import config

KINDS = {
    'portrait': {'size': '1024x1536', 'label': '立繪'},
    'scene': {'size': '1536x1024', 'label': '背景'},
    'cover': {'size': '1536x1024', 'label': '封面'},
    'cg': {'size': '1536x1024', 'label': '劇情 CG'},
    'map': {'size': '1536x1024', 'label': 'RPG 地圖'},
    'prop': {'size': '1024x1024', 'label': '道具'},
    'asset': {'size': '1024x1024', 'label': '素材'},
    'emoji': {'size': '1024x1024', 'label': 'Emoji'},
    'general': {'size': '1024x1024', 'label': '圖片'},
}
CUTOUT_KINDS = {'portrait', 'prop', 'emoji'}   # 編輯器生完會再要求去背的種類：先叫模型畫在純綠底上
GREEN = '背景：純綠色 #00FF00 平塗，沒有陰影、沒有地面、沒有其他東西，方便去背。'
SIZES = {'1024x1024', '1536x1024', '1024x1536'}
OUT_DIR = os.path.join('media', 'ai')
QUEUE = os.path.expanduser('~/.cache/cg_jobs')
POLL = 10


def status():
    cfg = config.load()
    on = (cfg.get('image') or {}).get('provider') == 'dot11' and bool(config.image_key(cfg))
    return {'configured': on, 'allowed': on, 'muse_provider': 'dot11' if on else 'off', 'akarion_model': 'codex-image (.11)',
            'kinds': KINDS, 'credits': {'muse': 0, 'api': 0, 'apiHigh': 0, 'cutout': 0},
            'muse_unlimited': True, 'unmetered_non_video': True,
            **({} if on else {'error': '本機 AI 生圖沒有開：在 ~/.config/larch-preview/studio.json 設 image.provider 為 dot11'})}


# ── 排隊（與 cg_jobs.py 相同的檔案協定） ──

def _alive(pid):
    # Windows 沒有 /proc，os.kill(pid, 0) 在那裡是送 Ctrl+C，不能拿來探測：一律當作還在跑，靠 1200 秒逾時清掉
    return os.name == 'nt' or os.path.exists(f'/proc/{pid}')


def _inflight(q=QUEUE):
    try:
        with open(os.path.join(q, 'inflight.json')) as f:
            live = json.load(f)
    except (OSError, ValueError):
        live = {}
    return {k: t for k, t in live.items() if _alive(k.split('-')[0]) and time.time() - t < 1200}


def _read_num(name, default, kind=float, q=QUEUE):
    try:
        with open(os.path.join(q, name)) as f:
            return kind(f.read())
    except (OSError, ValueError):
        return default


def queue_enter(cancelled=lambda: False, q=QUEUE):
    os.makedirs(q, exist_ok=True)
    tag = f'{os.getpid()}-{uuid.uuid4().hex}'
    while not cancelled():
        with open(os.path.join(q, 'lock'), 'w') as lk:
            fcntl and fcntl.flock(lk, fcntl.LOCK_EX)
            live = _inflight(q)
            if len(live) < _read_num('max_inflight', 999, int, q):
                gap, last = _read_num('interval', 30, q=q), _read_num('last', 0, q=q)
                if last + gap > time.time():
                    time.sleep(last + gap - time.time())
                with open(os.path.join(q, 'last'), 'w') as f:
                    f.write(str(time.time()))
                live[tag] = time.time()
                with open(os.path.join(q, 'inflight.json'), 'w') as f:
                    json.dump(live, f)
                return tag
        time.sleep(5)
    return None


def queue_leave(tag, q=QUEUE):
    if not tag:
        return
    with open(os.path.join(q, 'lock'), 'w') as lk:
        fcntl and fcntl.flock(lk, fcntl.LOCK_EX)
        live = _inflight(q)
        live.pop(tag, None)
        with open(os.path.join(q, 'inflight.json'), 'w') as f:
            json.dump(live, f)


# ── .11 呼叫 ──

def _call(method, path, body=None, cfg=None):
    cfg = cfg or config.load()
    base = (cfg.get('image') or {}).get('base', '').rstrip('/')
    req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={'Authorization': 'Bearer ' + config.image_key(cfg), 'Content-Type': 'application/json',
                                          'User-Agent': 'larch-preview'})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read())


def ref_b64(data):
    """參考圖一律縮成長邊 1024 的 JPEG；透明圖先鋪灰底（直接轉 RGB 會把透明區底下的殘色送出去）。"""
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    if im.mode in ('RGBA', 'LA', 'P'):
        im = im.convert('RGBA')
        bg = Image.new('RGBA', im.size, (200, 200, 200, 255))
        bg.alpha_composite(im)
        im = bg
    im = im.convert('RGB')
    im.thumbnail((1024, 1024))
    b = io.BytesIO()
    im.save(b, 'JPEG', quality=90)
    return base64.b64encode(b.getvalue()).decode()


def generate(prompt, size, references=(), cancelled=lambda: False, on_state=lambda s: None, cfg=None):
    """送一張到 .11、等它畫完，回傳圖檔位元組。排隊時 on_state('queued')、送出後 on_state('running')。"""
    cfg = cfg or config.load()
    body = {'prompt': prompt, 'size': size if size in SIZES else '1024x1024',
            'quality': (cfg.get('image') or {}).get('quality') or 'high', 'count': 1,
            'reference_images_base64': [ref_b64(r) for r in references]}
    img = cfg.get('image') or {}
    q = os.path.expanduser(img.get('queueDir') or QUEUE)   # 預設跟 cg_jobs.py 共用，測試可改到暫存資料夾
    poll = float(img.get('poll') or POLL)
    on_state('queued')
    tag = queue_enter(cancelled, q)
    if not tag:
        raise InterruptedError('已取消')
    try:
        job = _call('POST', '/v1/images/jobs', body, cfg)['id']
        on_state('running')
        while True:
            if cancelled():
                raise InterruptedError('已取消')
            time.sleep(poll)
            st = _call('GET', f'/v1/images/jobs/{job}', cfg=cfg)
            if st.get('status') == 'succeeded' and st.get('images'):
                url = st['images'][0]['url']
                if url.startswith('/'):
                    url = (cfg.get('image') or {}).get('base', '').rstrip('/') + url
                with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'larch-preview'}), timeout=120) as r:
                    return r.read()
            if st.get('status') in ('failed', 'error', 'expired'):
                raise RuntimeError(st.get('error') or f'.11 回報失敗（{st.get("status")}）')
    finally:
        queue_leave(tag, q)


# ── 圖檔處理 ──

def save_webp(project_dir, data, name, cutout=False):
    """存成 WebP，回傳相對路徑。cutout=True 時把純色背景去掉（模型有時直接回透明圖，那就照用）。"""
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    if cutout:
        im = key_out(im)
    elif im.mode not in ('RGB', 'RGBA'):
        im = im.convert('RGBA' if 'A' in im.getbands() else 'RGB')
    rel = os.path.join(OUT_DIR, f'{name}.webp').replace(os.sep, '/')
    full = os.path.join(project_dir, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    im.save(full, 'WEBP', quality=90, method=6)
    return rel


def key_out(im):
    """去背：圖已經有透明就只把 254 左右的 alpha 拉滿；不透明就取四邊的顏色當背景色，
    與背景色接近的像素變透明，邊緣留一段漸層，再把殘留的背景色從邊緣像素扣掉（去綠邊）。"""
    import numpy as np
    from PIL import Image
    im = im.convert('RGBA')
    a = np.asarray(im).astype(np.float32)
    alpha = a[..., 3]
    if alpha.min() < 250:   # 已經是透明圖
        alpha[alpha >= 240] = 255
        a[..., 3] = alpha
        return Image.fromarray(a.clip(0, 255).astype(np.uint8), 'RGBA')
    rgb = a[..., :3]
    border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    bg = np.median(border, axis=0)
    if np.mean(np.linalg.norm(border - bg, axis=1)) > 40:   # 四邊不是同一個顏色：不是純色底，不去背
        return im
    dist = np.linalg.norm(rgb - bg, axis=2)
    lo, hi = 40.0, 110.0
    alpha = np.clip((dist - lo) / (hi - lo), 0, 1)
    # 去色溢：半透明像素把背景色的成分扣回去
    keep = alpha[..., None]
    fg = np.where(keep > 0, (rgb - (1 - keep) * bg) / np.maximum(keep, 1e-3), rgb).clip(0, 255)
    # 綠邊：背景是飽和的單色（綠幕、藍幕）時，邊緣 3 像素內把那個顏色壓到不超過另外兩色
    c = int(np.argmax(bg))
    others = [i for i in range(3) if i != c]
    if bg[c] - max(bg[others]) > 80:
        edge = alpha < 0.999
        for _ in range(3):
            edge = edge | np.roll(edge, 1, 0) | np.roll(edge, -1, 0) | np.roll(edge, 1, 1) | np.roll(edge, -1, 1)
        cap = fg[..., others].max(axis=2)
        fg[..., c] = np.where(edge & (fg[..., c] > cap), cap, fg[..., c])
    out = np.dstack([fg, alpha * 255])
    return Image.fromarray(out.astype(np.uint8), 'RGBA')


def decode_ref(ref, read_local):
    """編輯器送來的參考圖：data URL、本機相對路徑、或網址。"""
    if not isinstance(ref, str) or not ref:
        return None
    if ref.startswith('data:'):
        return base64.b64decode(ref.split(',', 1)[1])
    return read_local(ref)


# ── 工作表 ──

class Jobs:
    """編輯器的生圖工作。只放記憶體：伺服器重開後還沒畫完的工作會回 missing，編輯器會請使用者重新生成。"""

    def __init__(self, project_dir, read_local, runner=None):
        self.dir = project_dir
        self.read_local = read_local   # (url) → bytes，讀本機相對路徑或代抓遠端
        self.jobs = {}
        self.lock = threading.Lock()
        self.runner = runner or generate

    def public(self, j):
        return {k: j.get(k) for k in ('id', 'status', 'image_url', 'error', 'kind', 'scope', 'purpose', 'created_at',
                                       'prompt', 'model', 'credits_charged', 'error_status')}

    def submit(self, body):
        rid = str(body.get('requestId') or uuid.uuid4())
        if not re.fullmatch(r'[A-Za-z0-9-]{1,80}', rid):
            raise ValueError('requestId 格式不對')
        if not status()['configured']:
            raise PermissionError(status()['error'])
        kind = body.get('kind') if body.get('kind') in KINDS else 'general'
        prompt = str(body.get('prompt') or '').strip()
        if not prompt:
            raise ValueError('沒有描述')
        if kind in CUTOUT_KINDS:
            prompt += '\n' + GREEN
        style = str(body.get('style') or '').strip()
        if style and style not in ('none', 'auto'):
            prompt += f'\n畫風：{style}'
        size = body.get('size') or KINDS[kind]['size']
        refs = [d for d in (decode_ref(r, self.read_local) for r in (body.get('references') or [])) if d]
        src = body.get('source') or {}
        j = {'id': rid, 'status': 'queued', 'kind': kind, 'scope': src.get('scope') or body.get('scope'),
             'purpose': src.get('purpose') or body.get('purpose') or 'in-place', 'prompt': body.get('prompt'),
             'created_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'model': 'codex-image (.11)',
             'credits_charged': 0, 'cancel': False}
        with self.lock:
            if rid in self.jobs:
                return self.public(self.jobs[rid])
            self.jobs[rid] = j
        threading.Thread(target=self._run, args=(j, prompt, size, refs, kind in CUTOUT_KINDS), daemon=True).start()
        return self.public(j)

    def _run(self, j, prompt, size, refs, cutout):
        def state(s):
            j['status'] = s
        try:
            data = self.runner(prompt, size, refs, cancelled=lambda: j['cancel'], on_state=state)
            j['image_url'] = save_webp(self.dir, data, f"{j['kind']}-{time.strftime('%Y%m%d-%H%M%S')}-{j['id'][:8]}", cutout)
            j['status'] = 'completed'
        except InterruptedError:
            j['status'], j['error'] = 'failed', '已取消'
        except Exception as e:   # .11 連不上、額度用完：編輯器顯示這句話
            j['status'], j['error'] = 'failed', f'.11 生圖失敗：{e}'
            j['error_status'] = 502

    def get(self, rid):
        j = self.jobs.get(rid)
        return self.public(j) if j else None

    def list(self, purpose=None):
        return [self.public(j) for j in self.jobs.values() if not purpose or j.get('purpose') == purpose]

    def cancel(self, rid):
        j = self.jobs.get(rid)
        if not j:
            return None
        if j['status'] in ('queued', 'running'):
            j['cancel'] = True
        return self.public(j)

    def dismiss(self, rid):
        return self.jobs.pop(rid, None) is not None

    def sync_edit(self, image_url, prompt, kind='portrait', cutout=True):
        """同步版：換表情這類「拿一張圖改一下」的請求，等畫完才回。"""
        if not status()['configured']:
            raise PermissionError(status()['error'])
        data = self.read_local(image_url)
        if not data:
            raise ValueError('讀不到原圖')
        full = ('這是精修編輯。Image 1 是要編輯的角色立繪，角色的臉、髮型、服裝、畫風與構圖都保持不變，只照下面的說明修改。\n'
                + prompt + ('\n' + GREEN if cutout else ''))
        out = self.runner(full, KINDS.get(kind, KINDS['portrait'])['size'], [data])
        return save_webp(self.dir, out, f'{kind}-{time.strftime("%Y%m%d-%H%M%S")}-{uuid.uuid4().hex[:8]}', cutout)

    def cutout(self, image_url):
        data = self.read_local(image_url)
        if not data:
            raise ValueError('讀不到要去背的圖')
        return save_webp(self.dir, data, f'cutout-{time.strftime("%Y%m%d-%H%M%S")}-{uuid.uuid4().hex[:8]}', True)
