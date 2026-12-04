"""本機 Studio 的素材上傳：編輯器打的 /api/akarion/media 改存進專案資料夾，回相對路徑。

官方前端的協定（mediaUpload 模組，2026-12-04 讀碼）：
  POST /api/akarion/media                  multipart：file（或 chunked=<上傳 id>）、folder_path → {url, public_url, id}
  POST /api/akarion/media/chunks           {name, type, size} → {id, chunkBytes}       50 MB 以上的影片才分段
  PUT  /api/akarion/media/chunks/<id>?offset=N   octet-stream → {received}
  POST /api/account/projects/<專案>/media/<素材>/replace   multipart：assetType、file → {url, version, replacedAt}
"""
import email.parser
import email.policy
import os
import re
import threading
import time
import uuid

UPLOAD_DIR = os.path.join('media', 'uploads')
MAX_FILE = 200 * 1024 * 1024
CHUNK = 24 * 1024 * 1024
_SAFE = re.compile(r'[^\w.\-()　-鿿＀-￯]+')


def parse_multipart(content_type, body):
    """回傳 {欄位名: (檔名或 None, 位元組)}。Python 3.13 拿掉了 cgi，用 email 解。"""
    msg = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(
        b'Content-Type: ' + content_type.encode() + b'\r\nMIME-Version: 1.0\r\n\r\n' + body)
    out = {}
    for part in msg.iter_parts():
        name = part.get_param('name', header='content-disposition')
        if name:
            out[name] = (part.get_filename(), part.get_payload(decode=True) or b'')
    return out


def safe_name(name):
    base = os.path.basename(name or '') or 'file'
    stem, ext = os.path.splitext(base)
    stem = _SAFE.sub('-', stem).strip('-.') or 'file'
    ext = re.sub(r'[^A-Za-z0-9.]', '', ext)[:10].lower()
    return stem[:80] + ext


def store(project_dir, name, data, sub=UPLOAD_DIR):
    """存進專案資料夾，同名不覆蓋（加 -2、-3）；回傳相對路徑。"""
    if len(data) > MAX_FILE:
        raise ValueError('檔案太大（上限 200 MB）')
    name = safe_name(name)
    stem, ext = os.path.splitext(name)
    d = os.path.join(project_dir, sub)
    os.makedirs(d, exist_ok=True)
    n, cand = 1, name
    while os.path.exists(os.path.join(d, cand)):
        n += 1
        cand = f'{stem}-{n}{ext}'
    with open(os.path.join(d, cand), 'wb') as f:
        f.write(data)
    return os.path.join(sub, cand).replace(os.sep, '/')


class Chunks:
    """大檔分段上傳：暫存在專案資料夾的 .studio-uploads/，組好後交給 store()。"""

    def __init__(self, project_dir):
        self.dir = os.path.join(project_dir, '.studio-uploads')
        self.meta = {}
        self.lock = threading.Lock()

    def start(self, body):
        size = int(body.get('size') or 0)
        if size <= 0 or size > MAX_FILE:
            raise ValueError('檔案大小不對')
        uid = uuid.uuid4().hex
        os.makedirs(self.dir, exist_ok=True)
        open(os.path.join(self.dir, uid), 'wb').close()
        self.meta[uid] = {'name': body.get('name') or 'file', 'size': size, 'at': time.time()}
        return {'id': uid, 'chunkBytes': CHUNK}

    def put(self, uid, offset, data):
        m = self.meta.get(uid)
        if not m:
            raise KeyError('找不到這次上傳')
        path = os.path.join(self.dir, uid)
        with self.lock:
            have = os.path.getsize(path)
            if offset != have:
                return {'received': have, 'code': 'CHUNK_OFFSET', 'error': '分段位置不對'}
            with open(path, 'ab') as f:
                f.write(data)
            return {'received': os.path.getsize(path)}

    def finish(self, uid, project_dir):
        m = self.meta.pop(uid, None)
        if not m:
            raise KeyError('找不到這次上傳')
        path = os.path.join(self.dir, uid)
        with open(path, 'rb') as f:
            data = f.read()
        os.remove(path)
        if len(data) != m['size']:
            raise ValueError('分段沒有傳完')
        return store(project_dir, m['name'], data)


def upload_response(rel):
    return {'id': 'local-' + uuid.uuid4().hex[:12], 'url': rel, 'public_url': rel, 'metadata': {}}


def replace(project_dir, project, media_id, fields):
    """換掉專案素材庫裡某個素材的檔案：新檔另存一份（舊檔不刪，舊卡片還可能用），回新網址。"""
    if 'file' not in fields:
        raise ValueError('沒有檔案')
    fname, data = fields['file']
    rel = store(project_dir, fname or media_id, data)
    old = next((m for m in project.get('media') or [] if m.get('id') == media_id), {})
    return {'url': rel, 'version': int(old.get('version') or 1) + 1,
            'replacedAt': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}
