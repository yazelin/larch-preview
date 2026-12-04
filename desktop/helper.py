"""桌面程式用的專案檔操作：新建、從 Larch 下載、zip 匯入匯出。

桌面外殼（Rust）呼叫這支，結果印成一行 JSON；失敗時印 {"error": "..."} 並以 1 結束。
放在 repo 裡、用 repo 的 lp/ 模組，金鑰照 lp.cloud 的順序找（環境變數、~/.config/larch/key）。
"""
import json
import os
import re
import shutil
import sys
import uuid
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# 匯出 zip 不帶的東西：編輯器自動備份、回饋、暫存
SKIP_DIRS = {'.studio-backups', 'feedback', '__pycache__', '.git'}
SKIP_FILE = re.compile(r'(\.bak\.\d{8}_\d{6}$|\.tmp$)')


def safe_name(name, fallback='project'):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', '_', (name or '').strip()).strip('. ')
    return name[:60] or fallback


def unique_dir(root, name):
    os.makedirs(root, exist_ok=True)
    d, i = os.path.join(root, name), 2
    while os.path.exists(d):
        d, i = os.path.join(root, f'{name}-{i}'), i + 1
    os.makedirs(d)
    return d


def write_json(path, data):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def cmd_new(root, name):
    d = unique_dir(root, safe_name(name, '新專案'))
    project = {
        # 沒有 id 的專案在本機都叫 local-project，編輯器存在瀏覽器的資料會混在一起
        'id': 'local-' + uuid.uuid4().hex[:12],
        'name': name or '新專案',
        'boards': [{
            'id': 'main', 'name': '主線故事',
            'nodes': [{'id': 'start', 'data': {'type': 'dialogue', 'start': True, 'speaker': '', 'text': '故事從這裡開始。'}}],
            'edges': [],
        }],
    }
    path = os.path.join(d, 'project.json')
    write_json(path, project)
    return {'path': path}


def cmd_download(root, project_id):
    from lp import cloud
    data, _etag, _rev = cloud.fetch_cloud_project(project_id)
    proj = data.get('project', data) if isinstance(data, dict) else data
    d = unique_dir(root, safe_name(proj.get('name') if isinstance(proj, dict) else '', project_id))
    path = os.path.join(d, 'project.json')
    write_json(path, data)
    return {'path': path, 'name': proj.get('name') if isinstance(proj, dict) else project_id}


def find_project_json(d):
    """解開的資料夾裡最淺的 project.json；沒有就找唯一的 .json。"""
    best = None
    for cur, dirs, files in os.walk(d):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS and not x.startswith('.')]
        if 'project.json' in files:
            depth = cur[len(d):].count(os.sep)
            if best is None or depth < best[0]:
                best = (depth, os.path.join(cur, 'project.json'))
    if best:
        return best[1]
    jsons = [os.path.join(cur, f) for cur, _, files in os.walk(d) for f in files if f.endswith('.json')]
    if len(jsons) == 1:
        return jsons[0]
    raise ValueError('zip 裡找不到 project.json')


def cmd_import_zip(zip_path, root):
    base = safe_name(os.path.splitext(os.path.basename(zip_path))[0], 'imported')
    with zipfile.ZipFile(zip_path) as z:
        d = unique_dir(root, base)
        real = os.path.realpath(d)
        try:
            for info in z.infolist():
                target = os.path.realpath(os.path.join(d, info.filename))
                if not (target == real or target.startswith(real + os.sep)):
                    raise ValueError(f'zip 裡有不安全的路徑：{info.filename}')
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError(f'zip 裡有符號連結，不匯入：{info.filename}')
            z.extractall(d)
            return {'path': find_project_json(d)}
        except Exception:
            shutil.rmtree(d, ignore_errors=True)
            raise


def cmd_export_zip(project_json, zip_out):
    src = os.path.dirname(os.path.abspath(project_json))
    n = 0
    with zipfile.ZipFile(zip_out, 'w', zipfile.ZIP_DEFLATED) as z:
        for cur, dirs, files in os.walk(src):
            dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS)
            for f in sorted(files):
                full = os.path.join(cur, f)
                if SKIP_FILE.search(f) or os.path.abspath(full) == os.path.abspath(zip_out):
                    continue
                z.write(full, os.path.relpath(full, src))
                n += 1
    return {'path': zip_out, 'files': n}


def cmd_info(project_json):
    with open(project_json, encoding='utf-8') as f:
        data = json.load(f)
    proj = data.get('project', data) if isinstance(data, dict) else {}
    return {'name': proj.get('name') or os.path.basename(os.path.dirname(os.path.abspath(project_json))),
            'id': proj.get('id')}


COMMANDS = {
    'new': (cmd_new, 2), 'download': (cmd_download, 2), 'import-zip': (cmd_import_zip, 2),
    'export-zip': (cmd_export_zip, 2), 'info': (cmd_info, 1),
}


def main(argv):
    if not argv or argv[0] not in COMMANDS or len(argv) - 1 != COMMANDS[argv[0]][1]:
        print(json.dumps({'error': f'用法：helper.py {{{"|".join(COMMANDS)}}} 參數…'}, ensure_ascii=False))
        return 2
    fn = COMMANDS[argv[0]][0]
    try:
        print(json.dumps(fn(*argv[1:]), ensure_ascii=False))
        return 0
    except Exception as e:  # 外殼只看得到這一行，什麼錯都要變成一句話
        print(json.dumps({'error': str(e) or e.__class__.__name__}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
