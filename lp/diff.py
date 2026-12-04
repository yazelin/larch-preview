"""推回 Larch 前的比對：雲端那份跟本機這份差在哪幾張卡。

編輯器存檔時會順手整理專案（補卡片量好的尺寸 measured、補 type: story、設定裡加 liveApiKey、
把插件設定的 JSON 字串改成另一種排版），內容沒變，但直接 diff 會冒出一大堆。比對前先把這些抹平。
"""
import copy
import json

NOISE_NODE = {'measured', 'selected', 'dragging', 'resizing', 'width', 'height', 'positionAbsolute', 'zIndex'}
NOISE_SETTINGS = {'liveApiKey'}


def strip_for_push(project):
    """推上雲端前一定要拿掉的欄位：liveApiKey 是本機編輯器自己產的金鑰，雲端版原本沒有。"""
    p = copy.deepcopy(project)
    s = p.get('settings')
    if isinstance(s, dict):
        for k in NOISE_SETTINGS:
            s.pop(k, None)
    return p


def _canon(v):
    """JSON 字串（插件設定常見）解開再比，排版不同不算改動。"""
    if isinstance(v, dict):
        return {k: _canon(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_canon(x) for x in v]
    if isinstance(v, str) and v[:1] in '{[':
        try:
            return _canon(json.loads(v))
        except ValueError:
            return v
    return v


def _node(n):
    n = {k: v for k, v in (n or {}).items() if k not in NOISE_NODE}
    if n.get('type') == 'story':   # 編輯器補上的預設型別
        n.pop('type')
    return _canon(n)


def _label(n):
    d = (n or {}).get('data') or {}
    return d.get('title') or d.get('label') or (d.get('text') or '')[:20] or n.get('id')


def _changed_keys(a, b):
    keys = set(a) | set(b)
    return sorted(k for k in keys if a.get(k) != b.get(k))


def _by_id(items):
    return {x.get('id'): x for x in items or [] if isinstance(x, dict) and x.get('id')}


def compare(cloud, local):
    """回傳 {boards:[{id,name,added,removed,changed}], sections:{characters:…, media:…, variables:…}, settings:[鍵], other:[鍵], same}"""
    out = {'boards': [], 'sections': {}, 'settings': [], 'other': []}
    cb, lb = _by_id(cloud.get('boards')), _by_id(local.get('boards'))
    for bid in list(lb) + [b for b in cb if b not in lb]:
        c, l = cb.get(bid), lb.get(bid)
        entry = {'id': bid, 'name': (l or c).get('name') or bid, 'status': 'added' if not c else 'removed' if not l else 'same',
                 'added': [], 'removed': [], 'changed': [], 'edges': 0}
        cn, ln = _by_id((c or {}).get('nodes')), _by_id((l or {}).get('nodes'))
        for nid, n in ln.items():
            if nid not in cn:
                entry['added'].append({'id': nid, 'label': _label(n)})
            elif _node(n) != _node(cn[nid]):
                a, b = _node(cn[nid]), _node(n)
                fields = _changed_keys(a.get('data') or {}, b.get('data') or {})
                if a.get('position') != b.get('position'):
                    fields.append('位置')
                fields += [k for k in _changed_keys({k: v for k, v in a.items() if k not in ('data', 'position')},
                                                    {k: v for k, v in b.items() if k not in ('data', 'position')})]
                entry['changed'].append({'id': nid, 'label': _label(n), 'fields': fields})
        for nid, n in cn.items():
            if nid not in ln:
                entry['removed'].append({'id': nid, 'label': _label(n)})
        ce = {json.dumps(_canon(e), sort_keys=True) for e in (c or {}).get('edges') or []}
        le = {json.dumps(_canon(e), sort_keys=True) for e in (l or {}).get('edges') or []}
        entry['edges'] = len(ce ^ le)
        if entry['status'] == 'same' and (entry['added'] or entry['removed'] or entry['changed'] or entry['edges']):
            entry['status'] = 'changed'
        if entry['status'] != 'same':
            out['boards'].append(entry)
    for sec in ('characters', 'media', 'variables'):
        cs, ls = _by_id(cloud.get(sec)), _by_id(local.get(sec))
        d = {'added': [k for k in ls if k not in cs], 'removed': [k for k in cs if k not in ls],
             'changed': [k for k in ls if k in cs and _canon(ls[k]) != _canon(cs[k])]}
        if any(d.values()):
            out['sections'][sec] = d
    cs = {k: v for k, v in (cloud.get('settings') or {}).items() if k not in NOISE_SETTINGS}
    ls = {k: v for k, v in (local.get('settings') or {}).items() if k not in NOISE_SETTINGS}
    out['settings'] = [k for k in _changed_keys(_canon(cs), _canon(ls))]
    skip = {'boards', 'nodes', 'edges', 'characters', 'media', 'variables', 'settings', 'updatedAt', 'createdAt',
            'activeBoardId', 'ownerId'}
    out['other'] = [k for k in _changed_keys({k: _canon(v) for k, v in cloud.items() if k not in skip},
                                             {k: _canon(v) for k, v in local.items() if k not in skip})]
    out['same'] = not (out['boards'] or out['sections'] or out['settings'] or out['other'])
    return out


def summary(d):
    """給人看的幾行字。"""
    if d['same']:
        return ['內容跟雲端一樣，沒有要推的改動。']
    lines = []
    for b in d['boards']:
        if b['status'] == 'added':
            lines.append(f'新增白板「{b["name"]}」（{len(b["added"])} 張卡）')
            continue
        if b['status'] == 'removed':
            lines.append(f'刪掉白板「{b["name"]}」')
            continue
        parts = []
        if b['changed']:
            parts.append(f'改了 {len(b["changed"])} 張卡')
        if b['added']:
            parts.append(f'新增 {len(b["added"])} 張')
        if b['removed']:
            parts.append(f'刪掉 {len(b["removed"])} 張')
        if b['edges']:
            parts.append(f'連線變動 {b["edges"]} 條')
        lines.append(f'白板「{b["name"]}」：' + '、'.join(parts))
    names = {'characters': '角色', 'media': '素材', 'variables': '變數'}
    for sec, d2 in d['sections'].items():
        lines.append(f'{names[sec]}：新增 {len(d2["added"])}、刪掉 {len(d2["removed"])}、修改 {len(d2["changed"])}')
    if d['settings']:
        lines.append('專案設定：' + '、'.join(d['settings'][:8]))
    if d['other']:
        lines.append('其他欄位：' + '、'.join(d['other'][:8]))
    return lines
