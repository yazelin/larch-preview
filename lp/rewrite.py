"""把作者手上的專案 JSON 轉成 Larch 播放器吃的形狀。全部是純函式，不碰檔案。"""
import copy
import hashlib
import os
import re
import sys
from collections import deque

_MEDIA = r'(?:png|jpe?g|webp|gif|svg|avif|mp3|wav|ogg|m4a|mp4|webm)'
# 沒有 scheme、不以 / 開頭、沒有空白與 ?#，副檔名是媒體 → 視為專案資料夾裡的本機素材
_LOCAL = re.compile(r'^(?![a-zA-Z][\w+.-]*:)(?!/)[^\s?#]+\.' + _MEDIA + r'$', re.I)
WEBGAME_PLUGIN = 'larch-web-game'
WEBGAME_ID = re.compile(r'[a-z0-9]{16,40}')


def unwrap(doc):
    """吃裸專案、agent API 的 {"project": …}、市集回應三種形狀。"""
    return doc['project'] if isinstance(doc.get('project'), dict) else doc


def is_webgame_card(data):
    return (isinstance(data, dict) and data.get('type') == 'plugin'
            and data.get('pluginId') == WEBGAME_PLUGIN and data.get('pluginCardId') == 'game')


def localize_urls(value):
    """相對路徑的媒體改寫成 /files/<路徑>；含 .. 的一律不動（伺服器那邊也會擋）。"""
    if isinstance(value, dict):
        if is_webgame_card(value) and isinstance(value.get('pluginValues'), dict):
            settings = dict(value['pluginValues'])
            if 'cover' in settings:
                settings['cover'] = localize_urls(settings['cover'])
            return {k: settings if k == 'pluginValues' else localize_urls(v) for k, v in value.items()}
        return {k: localize_urls(v) for k, v in value.items()}
    if isinstance(value, list):
        return [localize_urls(v) for v in value]
    if isinstance(value, str) and _LOCAL.match(value) and '..' not in value.split('/'):
        return '/files/' + value.removeprefix('./')
    return value


def local_id(path):
    """沒有 id 的專案用檔案的絕對路徑算一個：同一個檔案每次都一樣，不同專案不會撞。
    以前全叫 local-project，編輯器存在瀏覽器（IndexedDB）的草稿會在兩個專案之間互相蓋掉。"""
    real = os.path.realpath(path)
    return 'local-' + hashlib.sha1(real.encode('utf-8')).hexdigest()[:12]


def fill_defaults(project, path=None):
    """補上 Larch 平台建專案時本來就會有的欄位。agent 從零手寫的 JSON 常常只有 boards，
    播放器缺這些會直接壞掉（實測：沒有 settings 讀不到 projectThumbnail、卡片沒有 position 讀不到 x）。
    path 給了就用它算沒有 id 時的專案 id（local_id），沒給才退回 local-project。"""
    p = copy.deepcopy(project)
    if not p.get('id'):
        p['id'] = local_id(path) if path else 'local-project'

    p.setdefault('name', '未命名專案')
    p.setdefault('description', '')
    p.setdefault('schemaVersion', 1)
    p.setdefault('locale', 'zh-Hant')
    p.setdefault('languages', [{'code': 'zh-Hant', 'label': '繁體中文', 'voiceMode': 'shared'}])
    for k in ('characters', 'media', 'variables'):
        p.setdefault(k, [])
    if p.get('settings') is None:
        p['settings'] = {}
    for b in p.get('boards') or []:
        b.setdefault('name', b.get('id', ''))
        b.setdefault('mode', 'story')
        for i, n in enumerate(b.setdefault('nodes', [])):
            n.setdefault('type', 'story')
            n.setdefault('position', {'x': 300 * i, 'y': 0})
            data = n.setdefault('data', {})
            if is_webgame_card(data):
                settings = p['settings']
                if settings.get('plugins') is None:
                    settings['plugins'] = {}
                if WEBGAME_PLUGIN not in settings['plugins']:
                    # Larch 編輯器新增網頁遊戲卡時會順手把插件設成啟用（store-*.js），手寫的專案補上同樣的值
                    settings['plugins'][WEBGAME_PLUGIN] = {'enabled': True}
                    print(f'提醒：專案設定沒有啟用 {WEBGAME_PLUGIN}，預覽先補上；推上 Larch 前請在 settings.plugins 寫明，否則線上不會載入遊戲', file=sys.stderr)
                if data.get('pluginPresentation') != 'fullscreen':
                    # 不替它補：播放器沒看到 fullscreen 會在遊戲上蓋一般插件框，線上 larch.ink 是同一份程式，一樣會擋住遊戲。
                    # 預覽照實呈現，只提醒（2026-11-27 曾自動補上，會變成本機正常、線上壞掉）。
                    print(f'提醒：網頁遊戲卡 {n.get("id")} 沒有設 pluginPresentation: "fullscreen"，播放器會在遊戲上蓋一般插件框擋住點擊（線上也一樣）', file=sys.stderr)
        for i, e in enumerate(b.setdefault('edges', [])):
            e.setdefault('id', f'edge-{i}')
    return p


def all_nodes(project):
    for b in project.get('boards') or []:
        for n in b.get('nodes') or []:
            yield b['id'], n


def find_start(project):
    boards = project.get('boards') or []
    if not boards:
        raise ValueError('專案沒有任何版子')
    active = project.get('activeBoardId')
    starts = [(b, n['id']) for b, n in all_nodes(project) if (n.get('data') or {}).get('start')]
    for s in starts:
        if s[0] == active:
            return s
    if starts:
        return starts[0]
    for b in boards:
        if b.get('nodes'):
            return b['id'], b['nodes'][0]['id']
    raise ValueError('專案沒有任何卡片')


def wrap_market(project, board_id=None):
    """包成 GET /api/marketplace/<id>?play=1 的回應形狀。"""
    p = copy.deepcopy(project)
    board_id = board_id or find_start(p)[0]
    board = next(b for b in p['boards'] if b['id'] == board_id)
    p['activeBoardId'] = board_id
    p['nodes'] = board.get('nodes') or []
    p['edges'] = board.get('edges') or []
    return {
        'id': 'local',
        'title': p.get('name') or 'local',
        'description': p.get('description') or '',
        'startBoardId': board_id,
        'publishedBoardIds': [b['id'] for b in p['boards']],
        'chapterMode': False,
        'project': p,
    }


_BGM = ('bgm', 'bgmVolume', 'bgmLoop')


def _board_entry(project, board_id):
    nodes = next((b.get('nodes') or [] for b in project['boards'] if b['id'] == board_id), [])
    start = next((n['id'] for n in nodes if (n.get('data') or {}).get('start')), None)
    return start or (nodes[0]['id'] if nodes else None)


def path_to(project, node_id):
    """起點沿邊 BFS 到目標卡的最短路徑；boardJump 卡視為接到目標版子。走不到回 None。"""
    index = {(b, n['id']): n for b, n in all_nodes(project)}
    out = {}
    for b in project['boards']:
        for e in b.get('edges') or []:
            out.setdefault((b['id'], e['source']), []).append((b['id'], e['target']))
    for key, n in index.items():
        d = n.get('data') or {}
        if d.get('type') == 'boardJump' and d.get('jumpBoardId'):
            out.setdefault(key, []).append(
                (d['jumpBoardId'], d.get('jumpNodeId') or _board_entry(project, d['jumpBoardId'])))
    start = find_start(project)
    prev = {start: None}
    queue = deque([start])
    while queue:
        cur = queue.popleft()
        if cur[1] == node_id:
            path = []
            while cur:
                path.append((cur[0], index[cur]))
                cur = prev[cur]
            return path[::-1]
        for nxt in out.get(cur, []):
            if nxt in index and nxt not in prev:
                prev[nxt] = cur
                queue.append(nxt)
    return None


_STAGE = ('stage', 'characterLayers', 'character', 'characterPosition')


def _owns_stage(layer):
    """播放器判斷「這張卡／這一句自己有舞台」的條件：有 stage、有 characterLayers、或有舊欄位 character。"""
    return 'stage' in layer or bool(layer.get('characterLayers')) or bool(layer.get('character'))


def carried_state(nodes):
    """照播放器的延續規則，累積走過這些卡之後還留在畫面上的背景、BGM、舞台。"""
    state = {}
    for n in nodes:
        d = n.get('data') or {}
        for layer in [d] + list(d.get('dialogueLines') or []):
            if layer.get('background'):
                state['background'] = layer['background']
            if layer.get('bgm'):
                state['bgm'] = {k: layer[k] for k in _BGM if k in layer}
            if layer.get('bgmAction') in ('stop', 'fadeOut'):
                state.pop('bgm', None)
            if _owns_stage(layer):
                state['stage'] = {k: layer[k] for k in _STAGE if k in layer}
    return state


def start_at_line(data, line):
    """把對話卡切成從第 line 句開始，前面幾句留下的背景、BGM、舞台補到新的第一句上。
    播放器沒有「回上一句」，按 ← 就是靠這個重新從那一句播。"""
    lines = data.get('dialogueLines') or []
    if line <= 0 or line >= len(lines):
        return
    state = carried_state([{'data': {'dialogueLines': lines[:line]}}])
    first = dict(lines[line])
    if state.get('background') and not first.get('background'):
        first['background'] = state['background']
    if state.get('bgm') and not first.get('bgm'):
        first.update(state['bgm'])
    if state.get('stage') and not _owns_stage(first):
        first.update(state['stage'])
    data['dialogueLines'] = [first] + lines[line + 1:]
    data['text'], data['speaker'] = first.get('text', ''), first.get('speaker', '')
    # 播放器進卡時先用卡片層的背景與 BGM，第一句自己的會被略過，所以卡片層也要同步
    if first.get('background'):
        data['background'] = first['background']
    for k in _BGM:
        if k in first: data[k] = first[k]


def jump_to_card(project, node_id, line=0):
    """讓播放器直接從 node_id（的第 line 句）開始：設 start、關標題畫面、補上延續下來的狀態。"""
    p = copy.deepcopy(project)
    hit = next(((b, n) for b, n in all_nodes(p) if n['id'] == node_id), None)
    if not hit:
        raise KeyError(f'找不到卡片 {node_id}')
    board_id, target = hit
    path = path_to(p, node_id)
    d = target.setdefault('data', {})
    if path:
        state = carried_state([n for _, n in path[:-1]])
        if state.get('background') and not d.get('background'):
            d['background'] = state['background']
        if state.get('bgm') and not d.get('bgm'):
            d.update(state['bgm'])
        lines = d.get('dialogueLines') or []
        owns = _owns_stage(d) or (bool(lines) and _owns_stage(lines[0]))
        if d.get('type') == 'dialogue' and state.get('stage') and not owns:
            d.update(state['stage'])
    start_at_line(d, line)
    for _, n in all_nodes(p):
        (n.get('data') or {}).pop('start', None)
    d['start'] = True
    p.setdefault('settings', {})['titleScreenEnabled'] = False
    p['activeBoardId'] = board_id
    return p, board_id, path is not None
