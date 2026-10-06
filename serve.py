#!/usr/bin/env python3
"""larch-preview：用 Larch 自己的播放器在本機預覽專案 JSON。

  python3 serve.py <project.json> [--port 8790]
  python3 serve.py --market <發佈id>
  python3 serve.py --project <專案id>     # 金鑰讀 ~/.config/larch/key，只做 GET
"""
import argparse
import base64
import datetime
import errno
import json
import mimetypes
import os
import re
import secrets
import shutil
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlparse, urlsplit

from lp import collab, cloud, feedback, rewrite

ROOT = os.path.dirname(os.path.abspath(__file__))
VENDOR = os.path.join(ROOT, 'vendor', 'larch')
SHELL = os.path.join(ROOT, 'shell')
MAX_BODY = 30 * 1024 * 1024
WEBGAME_ORIGIN = 'https://larch.ink'
WEBGAME_HEADERS = {
    'Access-Control-Allow-Origin': '*',
    'Access-Control-Expose-Headers': 'Content-Length, Content-Range, Content-Encoding, Accept-Ranges',
    'Content-Security-Policy': 'sandbox allow-scripts allow-pointer-lock allow-orientation-lock',
    'Cross-Origin-Resource-Policy': 'cross-origin',
    'X-Content-Type-Options': 'nosniff',
}
WEBGAME_TYPES = {
    '.wasm': 'application/wasm',
    '.data': 'application/octet-stream',
    '.unityweb': 'application/octet-stream',
    '.js': 'application/javascript',
    '.mjs': 'application/javascript',
}
DIALOGUE_BRIDGE = """<script data-larch-preview-dialogue-bridge>
addEventListener('larch:state', ({ detail }) => {
    const { speaker, text, runs } = detail || {};
    parent.parent.postMessage({
        type: 'larch-preview:custom-dialogue-line',
        speaker,
        text: typeof text === 'string' ? text : runs?.map(run => run?.text || '').join(''),
    }, '*');
});
</script>"""
mimetypes.add_type('application/javascript', '.js')
mimetypes.add_type('image/svg+xml', '.svg')
mimetypes.add_type('image/webp', '.webp')


def player_project(project):
    project = rewrite.localize_urls(project)
    interfaces = project['settings'].get('customInterfaces')
    dialogue = interfaces.get('dialogue') if isinstance(interfaces, dict) else None
    if isinstance(dialogue, dict) and dialogue.get('enabled'):
        html = dialogue.get('html')
        if isinstance(html, str) and html.strip() and 'data-larch-preview-dialogue-bridge' not in html:
            dialogue['html'] = DIALOGUE_BRIDGE + html
    return project


class Preview:
    def __init__(self, project_path):
        self.path = os.path.abspath(project_path)
        self.dir = os.path.dirname(self.path)
        self.card = None
        self.line = 0          # 從那張卡的第幾句開始（按 ← 回上一句用）
        self.notice = None
        self.lock = threading.Lock()
        self.collab = {'epoch': secrets.token_hex(8), 'version': 0, 'receipts': {}}   # /studio 共同編輯，單人本機版

    def load(self):
        with open(self.path, encoding='utf-8') as f:
            return rewrite.fill_defaults(rewrite.unwrap(json.load(f)))

    def market(self):
        project, board, reachable = self.load(), None, True
        if self.card and not any(n['id'] == self.card for _, n in rewrite.all_nodes(project)):
            # agent 把這張卡拆掉或改名了：退回從頭播，不要把畫面卡在錯誤訊息
            self.notice = f'原本那張卡（{self.card}）不見了，改成從頭播。'
            self.card, self.line = None, 0
        if self.card:
            project, board, reachable = rewrite.jump_to_card(project, self.card, self.line)
        return rewrite.wrap_market(player_project(project), board), reachable

    def board(self):
        """官方白板頁（/preview/<token>?view=board）跟伺服器要的 GET /api/preview/<token>。
        白板顯示專案本來的樣子，不套跳卡；最外層的 nodes/edges 要補，缺了白板一片空白（2026-09-30 實測）。"""
        snap = rewrite.wrap_market(player_project(self.load()))['project']
        return {'id': 'preview-local', 'projectId': snap['id'], 'permission': 'view', 'snapshot': snap,
                'updatedAt': datetime.datetime.fromtimestamp(os.stat(self.path).st_mtime, datetime.timezone.utc).isoformat(),
                'expiresAt': '2099-01-01T00:00:00+00:00', 'comments': []}

    def state(self):
        s = {'mtime': None, 'card': self.card, 'line': self.line, 'error': None, 'reachable': True, 'notice': None}
        try:
            s['mtime'] = os.stat(self.path).st_mtime
            _, s['reachable'] = self.market()
        except Exception as e:   # 專案壞成什麼樣子都要回得出一句話，不能讓連線斷掉
            s['error'] = describe(e)
        s['card'], s['line'], s['notice'] = self.card, self.line, self.notice
        return s

    def set_card(self, card, line=0):
        """設定下次從哪張卡（第幾句）開始；卡不存在就回錯誤訊息、不改。"""
        if card and not any(n['id'] == card for _, n in rewrite.all_nodes(self.load())):
            return f'找不到卡片 {card}'
        self.card, self.notice = card or None, None
        self.line = max(0, int(line or 0)) if card else 0
        return None


def describe(e):
    """給人看的錯誤訊息。JSONDecodeError 是 ValueError，訊息本身帶行號。"""
    if isinstance(e, KeyError) and e.args:
        return str(e.args[0])
    if isinstance(e, ValueError):
        return str(e)
    return f'專案格式不對（{type(e).__name__}: {e}）'


# /api/media/proxy 只替 Larch 自己的素材網址代抓（RPG 引擎的圖都走這支），其他網址一律拒絕
LOCAL_USER = {'id': 'local', 'email': 'local@localhost', 'name': '本機', 'displayName': '本機'}
MEDIA_HOSTS = re.compile(r'^(pub-[0-9a-f]+\.r2\.dev|larch\.ink|[a-z0-9-]+\.larch\.ink)$')
_media_cache = {}   # ponytail: 不設上限的記憶體快取，一次預覽一個專案、素材量有限；真的吃太多記憶體再改 LRU


def fetch_media(url):
    if url not in _media_cache:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=60) as r:
            _media_cache[url] = (r.read(), r.headers.get('Content-Type') or 'application/octet-stream')
    return _media_cache[url]


def safe_join(base, rel):
    base = os.path.realpath(base)
    full = os.path.realpath(os.path.join(base, rel))
    return full if os.path.commonpath([base, full]) == base and os.path.isfile(full) else None


def webgame_file_headers(path):
    stem, suffix = os.path.splitext(path)
    encoding = {'.gz': 'gzip', '.br': 'br'}.get(suffix.lower())
    if encoding:
        path = stem
    # Unity 的 .unityweb 由 loader 自行解壓縮。
    suffix = os.path.splitext(path)[1].lower()
    content_type = WEBGAME_TYPES.get(suffix) or mimetypes.guess_type(path)[0]
    headers = {'Content-Type': content_type or 'application/octet-stream'}
    if encoding:
        headers['Content-Encoding'] = encoding
    return headers


def make_server(preview, port, vendor=VENDOR):
    class H(BaseHTTPRequestHandler):
        def send_webgame(self, status, stream, headers):
            self.send_response(status)
            for name, value in {**WEBGAME_HEADERS, 'Cache-Control': 'no-store', **headers}.items():
                self.send_header(name, value)
            self.end_headers()
            try:
                shutil.copyfileobj(stream, self.wfile)
            except (BrokenPipeError, ConnectionResetError):
                pass  # 玩家離開卡片時，瀏覽器可能取消還在下載的檔案

        def send(self, code, body, ctype='application/json; charset=utf-8'):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)

        def send_file(self, path):
            if not path:
                return self.send(404, {'error': 'not found'})
            with open(path, 'rb') as f:
                self.send(200, f.read(), mimetypes.guess_type(path)[0] or 'application/octet-stream')

        def body(self):
            n = int(self.headers.get('Content-Length') or 0)
            if n > MAX_BODY:
                raise ValueError('內容太大')
            return json.loads(self.rfile.read(n) or b'{}')

        def host_ok(self):
            port = self.server.server_address[1]
            return self.headers.get('Host') in (f'127.0.0.1:{port}', f'localhost:{port}')

        def origin_ok(self):
            """擋掉別的網站對本機 API 發的寫入（回饋檔是 agent 會照著做的指令來源）。"""
            origin = self.headers.get('Origin')
            port = self.server.server_address[1]
            return (self.headers.get('Content-Type') or '').startswith('application/json') and \
                origin in (None, f'http://127.0.0.1:{port}', f'http://localhost:{port}')

        def do_GET(self):
            if not self.host_ok():
                return self.send(403, {'error': 'host not allowed'})
            target = urlsplit(self.path)
            path = unquote(target.path)
            try:
                if path.startswith('/api/marketplace/local'):
                    return self.send(200, preview.market()[0])
                if path.startswith('/api/preview/'):
                    return self.send(200, preview.board())
                if path == '/api/lp/state':
                    return self.send(200, preview.state())
                if path == '/api/lp/project':
                    return self.send(200, preview.load())
                if path == '/api/lp/feedback':
                    return self.send(200, feedback.read_all(os.path.join(preview.dir, 'feedback')))
                # ponytail: 探路版。讓 /studio 編輯器讀寫本機專案檔，只接它開白板要的幾支
                if path == '/api/auth/session':
                    return self.send(200, {'user': LOCAL_USER})
                if path == '/api/public/analytics-config':
                    return self.send(200, {})
                if re.fullmatch(r'/api/account/projects/[^/]+', path):
                    return self.send_project()
                if re.fullmatch(r'/api/account/projects/[^/]+/collaboration', path):
                    q = parse_qs(urlparse(self.path).query)
                    snap = self.snapshot(q.get('clientId', [''])[0])
                    return self.send(200, snap) if q.get('snapshot') else self.stream_snapshot(snap)
                if path == '/api/lp/sync/info':
                    proj = preview.load()
                    return self.send(200, {
                        'projectId': proj.get('id'),
                        'title': proj.get('name'),
                        'hasKey': bool(cloud.get_api_key()),
                        'mtime': os.stat(preview.path).st_mtime
                    })
            except Exception as e:
                return self.send(500, {'error': describe(e)})
            if path == '/api/media/proxy':
                return self.media_proxy(parse_qs(urlparse(self.path).query).get('url', [''])[0])
            if path.startswith('/webgame/'):
                return self.webgame(path, target.query)
            if path.startswith('/api/'):
                # 不認得的 API 回 404，跟播放器在未登入、離線時看到的一樣；回 {} 會被當成已登入、有存檔
                return self.send(404, {'error': 'not available offline'})
            if path.startswith('/files/'):
                return self.send_file(safe_join(preview.dir, path[len('/files/'):]))
            if path.startswith('/shell/'):
                return self.send_file(safe_join(SHELL, path[len('/shell/'):]))
            if path == '/':
                return self.send_file(os.path.join(SHELL, 'index.html'))
            if path.startswith(('/assets/', '/sfx/')):
                return self.send_file(safe_join(vendor, path.lstrip('/')))
            if '.' in os.path.basename(path):   # 根目錄的 logo、favicon
                return self.send_file(safe_join(os.path.join(vendor, 'root'), path.lstrip('/')))
            return self.send_file(os.path.join(vendor, 'index.html'))   # SPA 萬用路由

        def webgame(self, path, query):
            game, _, rel = path[len('/webgame/'):].partition('/')
            if (not rewrite.WEBGAME_ID.fullmatch(game) or any(part in ('', '.', '..') for part in rel.split('/'))
                    or '\\' in rel or any(ord(char) < 32 or ord(char) == 127 for char in rel)):
                return self.send(400, {'error': 'invalid web game path'})

            root = os.path.realpath(preview.dir)
            game_dir = os.path.join(root, 'webgame', game)
            if os.path.realpath(game_dir) != game_dir:
                return self.send(403, {'error': 'web game directory cannot be a symbolic link'})
            if os.path.isdir(game_dir):
                local = safe_join(game_dir, rel)
                if not local:
                    return self.send(404, {'error': 'web game file not found'})
                with open(local, 'rb') as stream:
                    headers = webgame_file_headers(rel)
                    headers['Content-Length'] = str(os.fstat(stream.fileno()).st_size)
                    return self.send_webgame(200, stream, headers)

            url = f'{WEBGAME_ORIGIN}{quote(path)}'
            if query:
                url += '?' + query
            headers = {'User-Agent': 'Mozilla/5.0'}
            for name in ('Accept-Encoding', 'Range', 'Sec-Fetch-Dest', 'Sec-Fetch-Mode'):
                if self.headers.get(name):
                    headers[name] = self.headers[name]
            request = urllib.request.Request(url, headers=headers, method='GET')
            try:
                upstream = urllib.request.urlopen(request, timeout=60)
            except urllib.error.HTTPError as error:
                upstream = error
            except (OSError, ValueError):
                return self.send(502, {'error': 'Larch web game is unavailable'})
            with upstream:
                headers = {name: upstream.headers[name] for name in (
                    'Content-Type', 'Content-Encoding', 'Content-Length', 'Content-Range', 'Accept-Ranges',
                ) if name in upstream.headers}
                return self.send_webgame(upstream.code, upstream, headers)

        def media_proxy(self, url):
            if url.startswith('/files/'):
                return self.send_file(safe_join(preview.dir, url[len('/files/'):]))
            u = urlparse(url)
            if u.scheme != 'https' or not MEDIA_HOSTS.match(u.hostname or ''):
                return self.send(403, {'error': 'only Larch media URLs'})
            try:
                data, ctype = fetch_media(url)
            except urllib.error.HTTPError as e:
                return self.send(e.code, {'error': str(e)})
            except OSError as e:
                return self.send(502, {'error': str(e)})
            return self.send(200, data, ctype)

        def revision(self):
            return os.stat(preview.path).st_mtime_ns // 1_000_000

        def send_project(self, code=200):
            body = json.dumps(preview.load(), ensure_ascii=False).encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('X-Larch-Revision', str(self.revision()))
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def snapshot(self, client_id):
            c = preview.collab
            return {'project': preview.load(), 'revision': self.revision(), 'epoch': c['epoch'], 'version': c['version'],
                    'editable': True, 'clientId': client_id, 'receipts': dict(c['receipts'])}

        def stream_snapshot(self, snap):
            # EventSource：先送一次快照，之後只送心跳讓連線開著（單人，不需要轉發別人的改動）
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            try:
                self.wfile.write(b'event: snapshot\ndata: ' + json.dumps(snap, ensure_ascii=False).encode('utf-8') + b'\n\n')
                self.wfile.flush()
                while True:
                    time.sleep(15)
                    self.wfile.write(b': ping\n\n')
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass

        def collab_post(self):
            batch = self.body()
            with preview.lock:
                project = collab.apply_edits(preview.load(), batch.get('edits') or [])
                board = next((b for b in project.get('boards') or [] if b.get('id') == project.get('activeBoardId')), None) \
                    or (project.get('boards') or [None])[0]
                if board:   # 頂層 nodes／edges 跟著作用中的白板，舊格式的讀者才不會看到過期內容
                    project['nodes'], project['edges'] = board.get('nodes') or [], board.get('edges') or []
                tmp = preview.path + '.tmp'
                with open(tmp, 'w', encoding='utf-8') as f:
                    json.dump(project, f, ensure_ascii=False, indent=1)
                os.replace(tmp, preview.path)
                c = preview.collab
                c['version'] += 1
                if batch.get('clientId'):
                    c['receipts'][batch['clientId']] = max(c['receipts'].get(batch['clientId'], 0), int(batch.get('sequence') or 0))
                return self.send(200, {'ok': True, 'revision': self.revision(), 'version': c['version'], 'receipts': dict(c['receipts'])})

        def do_PUT(self):
            path = urlparse(self.path).path
            if not self.host_ok() or not self.origin_ok() or not re.fullmatch(r'/api/account/projects/[^/]+', path):
                return self.send(403, {'error': 'forbidden'})
            with preview.lock:
                if self.headers.get('If-Match') != str(self.revision()):
                    return self.send(409, {'error': '本機專案檔在編輯器載入後被改過（例如 VS Code），請重新整理再改'})
                project = self.body()
                tmp = preview.path + '.tmp'
                with open(tmp, 'w', encoding='utf-8') as f:
                    json.dump(project, f, ensure_ascii=False, indent=1)
                os.replace(tmp, preview.path)
                return self.send_project()

        def do_POST(self):
            path = urlparse(self.path).path
            if not self.host_ok() or (path.startswith(('/api/lp/', '/api/account/')) and not self.origin_ok()):
                return self.send(403, {'error': 'forbidden'})
            if path.startswith('/webgame/'):
                return self.send(405, {'error': 'web game files are read-only'})
            if path == '/api/runtime/web-game-chat':
                return self.send(503, {'error': 'larch-preview: 網頁遊戲的 AI 聊天在本機無法使用'})
            if re.fullmatch(r'/api/account/projects/[^/]+/collaboration', path):
                return self.collab_post()
            try:
                if path == '/api/lp/card':
                    with preview.lock:
                        b = self.body()
                        err = preview.set_card(b.get('card'), b.get('line', 0))
                    return self.send(200, {**preview.state(), **({'error': err} if err else {})})
                if path == '/api/lp/feedback':
                    b = self.body()
                    if not isinstance(b.get('entry'), dict):
                        raise ValueError('entry 要是物件')
                    shot = b.get('screenshot') or ''
                    png = base64.b64decode(shot.split(',', 1)[1]) if shot.startswith('data:image/png;base64,') else None
                    return self.send(200, feedback.append(os.path.join(preview.dir, 'feedback'), b['entry'], png))
                if path == '/api/lp/sync/pull':
                    b = self.body()
                    pid = b.get('projectId') or preview.load().get('id')
                    custom_key = b.get('apiKey')
                    res = cloud.pull(preview.path, pid, custom_key)
                    return self.send(200, res)
                if path == '/api/lp/sync/push':
                    b = self.body()
                    pid = b.get('projectId') or preview.load().get('id')
                    custom_key = b.get('apiKey')
                    summary = b.get('summary') or '從本地 larch-preview 同步'
                    res = cloud.push(preview.path, pid, custom_key, summary=summary)
                    return self.send(200, res)
            except (ValueError, KeyError, FileNotFoundError, RuntimeError) as e:
                return self.send(400, {'error': str(e)})
            return self.send(200, {})

        def log_message(self, fmt, *args):
            pass

    return ThreadingHTTPServer(('127.0.0.1', port), H)


def bind(preview, port, tries=20):
    """port 被別條工作線佔著就往後找空的，回傳 (server, 實際的 port)。"""
    for p in range(port, port + tries):
        try:
            srv = make_server(preview, p)
            return srv, srv.server_address[1]
        except OSError as e:
            if e.errno != errno.EADDRINUSE:
                raise
    sys.exit(f'{port}–{port + tries - 1} 都被佔用了，用 --port 指定別的')


def fetch(url, key=None):
    headers = {'User-Agent': 'Mozilla/5.0'}
    if key:
        headers['Authorization'] = 'Bearer ' + key
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=180) as r:
        return json.load(r)


def download(kind, ident):
    if kind == 'market':
        doc = fetch(f'https://larch.ink/api/marketplace/{ident}?play=1')
    else:
        with open(os.path.expanduser('~/.config/larch/key')) as f:
            doc = fetch(f'https://larch.ink/api/agent/projects/{ident}', f.read().strip())
    out = os.path.join(os.getcwd(), f'larch-{ident}', 'project.json')
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(rewrite.unwrap(doc), f, ensure_ascii=False, indent=1)
    print(f'已存到 {out}')
    return out


def main():
    ap = argparse.ArgumentParser(description='用 Larch 自己的播放器在本機預覽專案 JSON')
    ap.add_argument('project', nargs='?')
    ap.add_argument('--market')
    ap.add_argument('--project', dest='project_id')
    ap.add_argument('--port', type=int, default=8790)
    a = ap.parse_args()
    if not os.path.exists(os.path.join(VENDOR, 'index.html')):
        sys.exit('找不到 Larch 前端快取，先跑：python3 sync.py')
    path = a.project or (a.market and download('market', a.market)) or (a.project_id and download('project', a.project_id))
    if not path:
        ap.error('要給專案 JSON 路徑、--market 或 --project 其中一個')
    srv, port = bind(Preview(path), a.port)
    if a.port and port != a.port:
        print(f'{a.port} 已被佔用，改用 {port}', flush=True)
    print(f'預覽：http://127.0.0.1:{port}/　回饋：{os.path.join(os.path.dirname(os.path.abspath(path)), "feedback")}', flush=True)
    srv.serve_forever()


if __name__ == '__main__':
    main()
