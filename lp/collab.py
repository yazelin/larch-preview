"""/studio 編輯器的共同編輯協定，單人本機版：把編輯器送來的路徑改動套進專案 JSON。

改動格式照 Larch 前端 store 的 Fe()：{type: set|delete|order, path: [欄位名 或 {"id": …}], value?, ids?}。
"""
import copy

_BLOCKED = {'__proto__', 'prototype', 'constructor', '_larchCollaboration'}


def _is_obj(v):
    return isinstance(v, dict)


def _id_list(v):
    return isinstance(v, list) and all(_is_obj(x) and isinstance(x.get('id'), str) for x in v) \
        and len({x['id'] for x in v}) == len(v)


_MISSING = object()


def _apply_one(node, edit, i):
    path = edit['path']
    if i == len(path):
        t = edit.get('type')
        if t == 'delete':
            return _MISSING
        if t == 'set':
            return copy.deepcopy(edit.get('value'))
        if not _id_list(node if node is not _MISSING else None):   # order
            return node
        rest = {x['id']: x for x in node}
        out = [rest.pop(k) for k in edit.get('ids', []) if k in rest]
        return out + list(rest.values())
    key = path[i]
    if isinstance(key, str):
        if key in _BLOCKED or (node is not _MISSING and node is not None and not _is_obj(node)):
            return node
        base = node if _is_obj(node) else {}
        cur = base.get(key, _MISSING)
        new = _apply_one(cur, edit, i + 1)
        if new is cur:
            return node
        out = dict(base)
        if new is _MISSING:
            out.pop(key, None)
        else:
            out[key] = new
        return out
    # {"id": …}：在陣列裡用 id 找
    if node is not _MISSING and node is not None and not isinstance(node, list):
        return node
    arr = node if isinstance(node, list) else []
    idx = next((k for k, x in enumerate(arr) if _is_obj(x) and x.get('id') == key.get('id')), -1)
    if idx < 0 and (i + 1 != len(path) or edit.get('type') != 'set'):
        return node
    new = _apply_one(_MISSING if idx < 0 else arr[idx], edit, i + 1)
    if idx < 0:
        if new is _MISSING:
            return node
        # 素材庫新的放最前面：編輯器自己是插在最前面，卻只送 set 不送 order（既有項目相對順序沒變），
        # 伺服器接在最後的話，編輯器下一次對帳會看到順序不同、當成衝突去留復原紀錄
        return [new] + arr if path[:1] == ['media'] and i == 1 else arr + [new]
    if new is arr[idx]:
        return node
    out = list(arr)
    if new is _MISSING:
        out.pop(idx)
    else:
        out[idx] = new
    return out


def apply_edits(project, edits):
    for e in edits:
        project = _apply_one(project, e, 0)
    return project
