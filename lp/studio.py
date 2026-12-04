"""本機 Studio：讓 Larch 官方編輯器（/studio）在本機跑，不用登入。

官方前端一行不改，只在伺服器這一層回應編輯器開專案時會打的 API。
專案本身的讀寫、共同編輯協定在 serve.py（send_project、collab_post、do_PUT）；
這裡放其餘「回固定資料就好」的端點，以及插件定義的本機快取。

固定資料一律是本機假資料，不含任何真實帳號、金流或回饋內容。
端點清單來自 2026-12-04 在 larch.ink 實錄：打開一個專案時編輯器打的全部 GET。
"""
import json
import os
import re
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_CACHE = os.path.join(os.environ.get('LARCH_VENDOR_DIR') or os.path.join(ROOT, 'vendor'), 'larch-plugins')
PLUGIN_ID = re.compile(r'^[a-z0-9][a-z0-9-]{0,63}$')
PLUGIN_MAX_AGE = 24 * 3600   # 一天內抓過就用快取；離線時不管多舊都用快取

LOCAL_USER = {
    'id': 'local', 'player_id': 'local', 'email': 'local@localhost', 'name': '本機', 'displayName': '本機',
    'avatar_url': '', 'provider': 'local', 'project_id': '', 'status': 'active', 'role': 'user',
    'ai_credits': 0, 'free_ai_credits': 0, 'unlimited_ai_credits': False,
    'first_login_at': '2026-01-01T00:00:00.000Z', 'last_active_at': '2026-01-01T00:00:00.000Z', 'exp': 0,
    'avatar_decorations_equipped': [], 'avatar_decoration_placements': {},
    'avatar_decoration': '', 'avatar_decoration_placement': {},
}

# 方案限制全部不設上限（-1）：白板數、卡片數這些在本機沒有意義。雲端功能（AI、私人發佈）一律關。
BILLING = {
    'configured': False, 'provider': 'local', 'plan': 'local', 'status': 'active',
    'currentPeriodStart': None, 'renewsAt': None, 'cancelAtPeriodEnd': False,
    'usage': {'ai': 0, 'media': 0, 'projects': 0},
    'credits': {'balance': 0, 'normal': 0, 'plus': 0, 'tipAllowance': 0, 'included': 0, 'allocatedAt': None,
                'topups': 0, 'spent': 0, 'lifetimeSpent': 0, 'recent': []},
    'revalidating': False,
    'entitlements': {'projects': -1, 'boardsPerProject': -1, 'cardsPerProject': -1, 'collaborators': 0,
                     'privatePublishing': False, 'unityLiveApi': False, 'commercialUse': True,
                     'customEmojiPacks': False, 'unlimitedAi': False, 'akarionAi': False,
                     'monthlyCredits': 0, 'includedCredits': 0},
    'trial': None, 'lifetimeLimit': 0, 'lifetimeRemaining': 0,
    'agentVoiceDaily': {'day': '', 'used': 0, 'limit': 0, 'remaining': 0},
}

# 產品功能旗標：照線上 2026-12-04 的公開值，只留開關。上線活動的時間、遊戲 id 拿掉。
PRODUCT_FEATURES = {
    'educationWorkspace': False, 'rpgLaunch': None, 'cardLaunch': None, 'l3dLaunch': None, 'sideScrollLaunch': None,
    'wikiPublic': True, 'creatorPayments': {'launched': True},
    'launches': {'liveQuiz': True, 'l3d': True, 'movingPortraits': True, 'decorShop': True,
                 'chibiAdventure': True, 'referrals': True},
    'beta': {'liveQuiz': False, 'l3d': False, 'movingPortraits': False},
}

FIXED = {
    '/api/public/analytics-config': {},   # 空的：本機不送 GA、Meta、PostHog
    '/api/product-features': PRODUCT_FEATURES,
    '/api/billing/status': BILLING,
    '/api/canvas-tips': {'enabled': False, 'items': []},
    '/api/account/asset-packs/new': {'packs': []},
    '/api/akarion/ai/image/history': {'total': 0, 'page': 1, 'pageSize': 24, 'pages': 1, 'counts': [], 'sources': [],
                                      'active': [], 'items': [], 'projects': []},
    '/api/aurora-lab/access': {'access': False, 'allowed': False},   # 成人內容生圖，本機不提供
    '/api/ai/voice/slots': {'slots': [], 'purchase': {'available': False, 'free': False}},
    '/api/notifications/collaboration-pro-popup': {'notification': None},
    '/api/feedback': {'tickets': [], 'unread': 0},
    # 卡片編輯器打開時才打的幾支
    '/api/emojis': {'emojis': []},
    '/api/ai/voice/designed': {'voices': []},
    '/api/ai/voice/community': {'voices': [], 'moderator': False},
}


def session():
    return {'authenticated': True, 'user': LOCAL_USER}


def fixed_get(path, project_id=None):
    """回 (狀態碼, 內容)；不認得的路徑回 None，交給原本的 404。"""
    if path == '/api/auth/session':
        return 200, session()
    if path in FIXED:
        return 200, FIXED[path]
    if path.startswith('/api/festivals/'):
        return 200, {'active': False, 'launched': False, 'endsAt': None}
    if path == '/api/l3d/ai/tripo/jobs':
        return 200, {'now': int(time.time() * 1000), 'jobs': []}
    if path == '/api/trpg/access':
        return 403, {'error': 'TRPG 在本機無法使用'}
    if re.fullmatch(r'/api/account/projects/[^/]+/sharing', path):
        return 200, {'owner': True, 'permission': 'owner', 'collaborators': [], 'links': []}
    if re.fullmatch(r'/api/account/projects/[^/]+/presence', path):
        return 200, {'peers': []}
    return None


def fixed_post(path):
    """編輯器會一直送的心跳類 POST：收下、不做事。"""
    if path == '/api/presence/beat' or re.fullmatch(r'/api/account/projects/[^/]+/presence', path):
        return 200, {'ok': True}
    return None


def fetch_plugin(pid, fetch=None, now=None):
    """插件定義：larch.ink 的公開端點 /api/plugins/<id> 免登入就讀得到，抓了存在 vendor/larch-plugins/。
    連不上時用舊快取；從來沒抓過又連不上就回 None（編輯器會當成沒裝這個插件）。"""
    if not PLUGIN_ID.match(pid):
        return None
    now = now or time.time()
    path = os.path.join(PLUGIN_CACHE, pid + '.json')
    fresh = os.path.exists(path) and now - os.stat(path).st_mtime < PLUGIN_MAX_AGE
    if not fresh:
        try:
            body = (fetch or _get)(f'https://larch.ink/api/plugins/{pid}')
            data = json.loads(body)
            if isinstance(data, dict) and data.get('id') == pid:
                os.makedirs(PLUGIN_CACHE, exist_ok=True)
                tmp = path + '.tmp'
                with open(tmp, 'wb') as f:
                    f.write(body)
                os.replace(tmp, path)
                return data
        except (OSError, ValueError, urllib.error.URLError):
            pass
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    return None


def _get(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'larch-preview'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def plugins(project, fetch=None):
    """/api/account/plugins：「已安裝」＝專案設定裡啟用的插件。"""
    enabled = [k for k, v in ((project.get('settings') or {}).get('plugins') or {}).items()
               if isinstance(v, dict) and v.get('enabled')]
    found = [p for p in (fetch_plugin(pid, fetch) for pid in enabled) if p]
    return {'installed': [p['id'] for p in found], 'plugins': found}


BACKUP_DIR = '.studio-backups'
BACKUP_EVERY = 10 * 60   # 編輯器每改一下就存一次，備份不用每次都做：十分鐘最多一份
BACKUP_KEEP = 30


def backup(path, now=None):
    """寫入前把目前的專案檔留一份在同資料夾的 .studio-backups/，回傳備份路徑（這次不用備份就回 None）。"""
    if not os.path.isfile(path):
        return None
    now = now or time.time()
    d = os.path.join(os.path.dirname(os.path.abspath(path)), BACKUP_DIR)
    os.makedirs(d, exist_ok=True)
    base = os.path.basename(path)
    auto = re.compile(re.escape(base) + r'\.\d{8}-\d{6}$')   # 只算自動備份；手動建立的版本、抓素材前的備份不輪替掉
    old = sorted(f for f in os.listdir(d) if auto.match(f))
    if old and now - os.stat(os.path.join(d, old[-1])).st_mtime < BACKUP_EVERY:
        return None
    dest = os.path.join(d, f'{base}.{time.strftime("%Y%m%d-%H%M%S", time.localtime(now))}')
    with open(path, 'rb') as src, open(dest, 'wb') as out:
        out.write(src.read())
    os.utime(dest, (now, now))   # 下一次比的是這份備份的時間
    for f in old[:max(0, len(old) + 1 - BACKUP_KEEP)]:
        os.remove(os.path.join(d, f))
    return dest


def save_project(path, project):
    """編輯器送來的是裸專案；原檔若是 {"project": …} 包裝（agent API 的格式），寫回時保留包裝。
    送給編輯器時本機素材改成了 /files/<路徑>（見 assets.to_served），寫回磁碟前改回相對路徑。"""
    from lp import assets
    project = assets.from_served(project)
    backup(path)
    with open(path, encoding='utf-8') as f:
        doc = json.load(f)
    if isinstance(doc, dict) and isinstance(doc.get('project'), dict):
        doc['project'] = project
    else:
        doc = project
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


VERSION_LABELS = {'': '自動備份', 'manual': '手動建立', 'before-restore': '還原前自動保留', 'recovery': '還原前編輯器手上那份',
                  'before-pull-assets': '素材抓回本機前', 'before-publish-assets': '素材推上 GitHub 前'}


def _version_files(path):
    d = os.path.join(os.path.dirname(os.path.abspath(path)), BACKUP_DIR)
    base = os.path.basename(path)
    pat = re.compile(re.escape(base) + r'\.(\d{8}-\d{6})(?:\.([\w-]+))?$')
    out = []
    if os.path.isdir(d):
        for f in os.listdir(d):
            m = pat.match(f)
            if m:
                out.append((f, m.group(1), m.group(2) or ''))
    return d, sorted(out, key=lambda x: (x[1], x[0]), reverse=True)


def _labels(d):
    try:
        with open(os.path.join(d, 'labels.json'), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def versions(path, project_id):
    """編輯器的「版本紀錄」：列出 .studio-backups/ 裡這份專案的備份，新的在前。"""
    d, files = _version_files(path)
    labels = _labels(d)
    out = []
    for f, stamp, kind in files:
        t = time.mktime(time.strptime(stamp, '%Y%m%d-%H%M%S'))
        out.append({'id': f, 'projectId': project_id, 'revision': int(os.stat(os.path.join(d, f)).st_mtime * 1000),
                    'author': 'local', 'label': labels.get(f) or VERSION_LABELS.get(kind, kind),
                    'recovery': kind.startswith('before-'), 'auto': kind == '',
                    'createdAt': time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime(t))})
    return {'versions': out, 'nextCursor': None}


def create_version(path, project_id, label=''):
    d = os.path.join(os.path.dirname(os.path.abspath(path)), BACKUP_DIR)
    os.makedirs(d, exist_ok=True)
    name = f'{os.path.basename(path)}.{time.strftime("%Y%m%d-%H%M%S")}.manual'
    with open(path, 'rb') as src, open(os.path.join(d, name), 'wb') as out:
        out.write(src.read())
    if label:
        labels = _labels(d)
        labels[name] = str(label)[:80]
        with open(os.path.join(d, 'labels.json'), 'w', encoding='utf-8') as f:
            json.dump(labels, f, ensure_ascii=False, indent=1)
    return next(v for v in versions(path, project_id)['versions'] if v['id'] == name)


RECOVERY_KEEP = 10


def save_recovery(path, project):
    """編輯器還原版本前，先把它手上那份（可能有還沒存的改動）送來保留；存成一份「還原前自動保留」。"""
    d = os.path.join(os.path.dirname(os.path.abspath(path)), BACKUP_DIR)
    os.makedirs(d, exist_ok=True)
    from lp import assets
    name = f'{os.path.basename(path)}.{time.strftime("%Y%m%d-%H%M%S")}.recovery'
    with open(os.path.join(d, name), 'w', encoding='utf-8') as f:
        json.dump(assets.from_served(project), f, ensure_ascii=False, indent=1)
    old = sorted(f for f in os.listdir(d) if f.endswith('.recovery'))
    for f in old[:-RECOVERY_KEEP]:   # 只留最近幾份，不然大專案每份好幾 MB
        os.remove(os.path.join(d, f))
    return {'id': name}


def read_version(path, version_id):
    d, files = _version_files(path)
    if version_id not in {f for f, _, _ in files}:
        return None
    with open(os.path.join(d, version_id), 'rb') as f:
        return f.read()


def restore_version(path, version_id):
    """還原前先把現在這份留成「還原前自動保留」，再把那份備份蓋回專案檔。"""
    d, files = _version_files(path)
    if version_id not in {f for f, _, _ in files}:
        raise KeyError('找不到這個版本')
    with open(os.path.join(d, version_id), 'rb') as src:
        data = src.read()
    json.loads(data)   # 壞掉的備份不要蓋回去
    keep = os.path.join(d, f'{os.path.basename(path)}.{time.strftime("%Y%m%d-%H%M%S")}.before-restore')
    with open(path, 'rb') as src, open(keep, 'wb') as out:
        out.write(src.read())
    tmp = path + '.tmp'
    with open(tmp, 'wb') as f:
        f.write(data)
    os.replace(tmp, path)


class PlayerStore:
    """編輯器裡按「播放」試玩時的存檔、進度、CG 解鎖。線上存在帳號裡；本機只放記憶體，關掉伺服器就清空，
    不會混進專案檔。"""

    def __init__(self):
        self.saves = {}      # (專案, 欄位) → save
        self.progress = {}   # 專案 → record

    def get(self, path, query):
        m = re.fullmatch(r'/api/player-saves/([^/]+)', path)
        if m:
            pid = m.group(1)
            if query.get('latest'):
                mine = [v for (p, _), v in self.saves.items() if p == pid]
                latest = max(mine, key=lambda s: str((s or {}).get('savedAt') or (s or {}).get('updatedAt') or ''), default=None)
                return 200, {'latest': latest}
            slots = [s for s in (query.get('slots', [''])[0]).split(',') if s]
            return 200, {'slots': {s: self.saves[(pid, s)] for s in slots if (pid, s) in self.saves}}
        m = re.fullmatch(r'/api/player-progress/([^/]+)', path)
        if m:
            return 200, {'record': self.progress.get(m.group(1))}
        if path == '/api/player-cg-unlocks':
            return 200, {'userId': LOCAL_USER['id'], 'games': []}
        return None

    def put(self, path, body):
        m = re.fullmatch(r'/api/player-saves/([^/]+)/([^/]+)', path)
        if m:
            self.saves[(m.group(1), m.group(2))] = body.get('save')
            return 200, {'save': body.get('save')}
        m = re.fullmatch(r'/api/player-progress/([^/]+)', path)
        if m:
            self.progress[m.group(1)] = body.get('record')
            return 200, {'record': body.get('record')}
        return None

    def post(self, path):
        if path == '/api/player-cg-unlocks':
            return 200, {'ok': True}
        return None
