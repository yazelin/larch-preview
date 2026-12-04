"""素材搬家：把專案用到的遠端素材抓回本機（離線用），或把本機素材推上 GitHub 孤兒 tag（發佈用）。

  python3 -m lp.assets pull    <project.json>                 # 遠端素材抓回專案資料夾，JSON 改相對路徑
  python3 -m lp.assets publish <project.json> [--repo 帳號/repo]   # 本機素材轉 WebP、推孤兒 tag，JSON 改 jsDelivr 網址

兩個方向都會先把專案 JSON 備份到 .studio-backups/。網址可能整串是一個欄位，也可能藏在 RPG 地圖、
戰鬥設定這類「JSON 字串裡的 JSON」，所以替換是對每個字串做子字串替換，不是只看整個欄位。

jsDelivr 的規矩（2026-10 實測）：一個 repo 版本超過 50 MB 就回 403，所以每個 tag 只放這個作品用到的檔案、
沒有上一層的孤兒 commit，用到的超過 40 MB 就分成好幾個 tag；tag 名不能以 v＋數字開頭（會被當成版本號而 404）。
"""
import argparse
import concurrent.futures
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request

from lp import config, rewrite

MEDIA_EXT = r'(?:png|jpe?g|webp|gif|svg|avif|mp3|wav|ogg|m4a|mp4|webm|glb|gltf|json|ttf|otf|woff2?)'
REMOTE = re.compile(r'https?://[A-Za-z0-9.-]+(?::\d+)?/[^\s"\'\\<>()]*?\.' + MEDIA_EXT + r'(?:\?[^\s"\'\\<>()]*)?(?=$|[\s"\'\\<>()])', re.I)
# 本機相對路徑：前面不是網址的一部分，副檔名是媒體
LOCAL_TOKEN = re.compile(r'(?<![\w/:.%-])((?:[\w\-.()\u3000-\u9fff\uff00-\uffef]+/)*[\w\-.()\u3000-\u9fff\uff00-\uffef]+\.'
                         + rewrite._MEDIA + r')(?![\w/])', re.I)
REMOTE_DIR = os.path.join('media', 'remote')
GROUP_LIMIT = 40 * 1024 * 1024
MAX_EDGE = 1920   # 舞台是 1920×1080，比這大的圖放進作品只是多佔流量
JSDELIVR = re.compile(r'^https://cdn\.jsdelivr\.net/gh/([^/@]+/[^/@]+)@([^/]+)/(.+)$')


# ── 共用 ──

def read_doc(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def write_doc(path, doc, reason):
    """先備份，再原子寫入。備份檔名帶原因，方便從 .studio-backups/ 找回。"""
    d = os.path.join(os.path.dirname(os.path.abspath(path)), '.studio-backups')
    os.makedirs(d, exist_ok=True)
    bak = os.path.join(d, f'{os.path.basename(path)}.{time.strftime("%Y%m%d-%H%M%S")}.before-{reason}')
    shutil.copy2(path, bak)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    return bak


def map_strings(value, fn, skip=()):
    """skip：這些鍵底下的字串不動（素材名稱、標題這類給人看的字，剛好跟檔名一樣也不是網址）。"""
    if isinstance(value, dict):
        return {k: v if k in skip and isinstance(v, str) else map_strings(v, fn, skip) for k, v in value.items()}
    if isinstance(value, list):
        return [map_strings(v, fn, skip) for v in value]
    if isinstance(value, str):
        return fn(value)
    return value


def each_string(value):
    if isinstance(value, dict):
        for v in value.values():
            yield from each_string(v)
    elif isinstance(value, list):
        for v in value:
            yield from each_string(v)
    elif isinstance(value, str):
        yield value


def _get(url, timeout=60):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 larch-preview'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


# ── 給瀏覽器看的形狀 ──
# RPG 引擎只收 http(s)、/ 開頭或 data: 的圖片網址（rpg-core 的 j()），專案裡的相對路徑它當成格式錯誤，整張地圖讀不出來。
# 所以送給播放器與編輯器之前，把專案資料夾裡真的有的相對路徑改成 /files/<路徑>；編輯器存回來時再改回相對路徑，
# 磁碟上的專案檔永遠是相對路徑，搬資料夾、推 GitHub 都不受影響。

LABEL_KEYS = frozenset({'name', 'title', 'label', 'variant', 'description', 'alt', 'caption'})

SERVED = re.compile(r'(?<![\w:.%-])/files/((?:[\w\-.()　-鿿＀-￯]+/)*[\w\-.()　-鿿＀-￯]+\.'
                    + rewrite._MEDIA + r')(?![\w/])', re.I)


def to_served(project, project_dir):
    exists = {}

    def ok(rel):
        if rel not in exists:
            exists[rel] = '..' not in rel.split('/') and os.path.isfile(os.path.join(project_dir, rel))
        return exists[rel]

    def fix(s):
        if '.' not in s:
            return s
        return LOCAL_TOKEN.sub(lambda m: '/files/' + m.group(1).removeprefix('./') if ok(m.group(1).removeprefix('./')) else m.group(0), s)
    return map_strings(project, fix, LABEL_KEYS)


def from_served(project):
    return map_strings(project, lambda s: SERVED.sub(lambda m: m.group(1), s) if '/files/' in s else s)


# ── 抓回本機 ──

def local_path_for(url, project_dir):
    """遠端網址 → 專案資料夾裡的相對路徑。自己推上去的 jsDelivr 檔，本機原檔還在就直接指回原檔。"""
    m = JSDELIVR.match(url.split('?')[0])
    if m:
        rel = urllib.parse.unquote(m.group(3))
        if os.path.isfile(os.path.join(project_dir, rel)) and '..' not in rel.split('/'):
            return rel, False
        sub = os.path.join(REMOTE_DIR, m.group(1).replace('/', '_') + '@' + m.group(2), rel)
    else:
        u = urllib.parse.urlsplit(url)
        sub = os.path.join(REMOTE_DIR, u.hostname or 'host', urllib.parse.unquote(u.path.lstrip('/')))
    parts = [re.sub(r'[^\w.\-()\u3000-\u9fff\uff00-\uffef@]+', '_', p) for p in sub.replace(os.sep, '/').split('/') if p not in ('', '.', '..')]
    return '/'.join(parts), True


def pull(project_path, fetch=_get, workers=8, log=print):
    """把專案裡的遠端素材抓回本機。回傳 {downloaded, reused, failed:[…], backup}。"""
    project_dir = os.path.dirname(os.path.abspath(project_path))
    doc = read_doc(project_path)
    urls = sorted({m.group(0) for s in each_string(doc) for m in REMOTE.finditer(s)})
    plan = {u: local_path_for(u, project_dir) for u in urls}
    todo = [(u, rel) for u, (rel, need) in plan.items() if need and not os.path.isfile(os.path.join(project_dir, rel))]
    failed, done = [], 0

    def one(item):
        u, rel = item
        data = fetch(u)
        full = os.path.join(project_dir, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full + '.part', 'wb') as f:
            f.write(data)
        os.replace(full + '.part', full)
        return u

    with concurrent.futures.ThreadPoolExecutor(workers) as ex:
        futs = {ex.submit(one, it): it for it in todo}
        for fut in concurrent.futures.as_completed(futs):
            u = futs[fut][0]
            try:
                fut.result()
                done += 1
                if done % 20 == 0:
                    log(f'已下載 {done}/{len(todo)}')
            except Exception as e:   # 一個檔抓不到不影響其他檔；那個網址就留著不改
                failed.append({'url': u, 'error': str(e)})
    bad = {f['url'] for f in failed}
    table = {u: rel for u, (rel, _) in plan.items() if u not in bad}
    if not table:
        return {'downloaded': 0, 'reused': 0, 'failed': failed, 'backup': None, 'changed': 0}
    pattern = re.compile('|'.join(re.escape(u) for u in sorted(table, key=len, reverse=True)))
    new = map_strings(doc, lambda s: pattern.sub(lambda m: table[m.group(0)], s))
    bak = write_doc(project_path, new, 'pull-assets')
    return {'downloaded': done, 'reused': len(table) - done, 'failed': failed, 'backup': bak, 'changed': len(table)}


# ── 推上 GitHub ──

def local_refs(doc, project_dir):
    """專案字串裡提到、而且專案資料夾裡真的有的本機檔案（相對路徑）。"""
    found = set()
    for s in each_string(doc):
        for m in LOCAL_TOKEN.finditer(s):
            rel = m.group(1).removeprefix('./')
            if '..' in rel.split('/'):
                continue
            if os.path.isfile(os.path.join(project_dir, rel)):
                found.add(rel)
    return sorted(found)


def to_webp(data, max_edge=MAX_EDGE):
    """PNG／JPEG 轉 WebP、縮到長邊 max_edge；GIF、SVG 不動。回傳 (位元組, 新副檔名或 None)。"""
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    if getattr(im, 'is_animated', False):
        return data, None
    im = im.convert('RGBA' if ('A' in im.getbands() or im.mode == 'P') else 'RGB')
    im.thumbnail((max_edge, max_edge))
    b = io.BytesIO()
    im.save(b, 'WEBP', quality=88, method=6)
    return b.getvalue(), '.webp'


def prepare(project_dir, rels):
    """回傳 [(原相對路徑, 上傳的相對路徑, 位元組)]。"""
    out = []
    for rel in rels:
        with open(os.path.join(project_dir, rel), 'rb') as f:
            data = f.read()
        dest = rel
        if re.search(r'\.(png|jpe?g|webp)$', rel, re.I):
            try:
                conv, ext = to_webp(data)
                if ext:
                    dest = os.path.splitext(rel)[0] + ext
                    data = conv
            except Exception:   # 讀不了的圖原樣上傳
                pass
        out.append((rel, dest, data))
    return out


def groups(items, limit=GROUP_LIMIT):
    out, cur, size = [], [], 0
    for it in items:
        n = len(it[2])
        if cur and size + n > limit:
            out.append(cur)
            cur, size = [], 0
        cur.append(it)
        size += n
    if cur:
        out.append(cur)
    return out


def tag_name(prefix, project_id, n, stamp):
    short = re.sub(r'[^a-z0-9]', '', (project_id or 'project').lower().removeprefix('project-'))[:8] or 'project'
    name = f'{prefix}-{short}-{stamp}-{n}'
    if re.match(r'^v\d', name):   # jsDelivr 會把 v＋數字開頭的 tag 當版本號
        name = 'a' + name
    return name


def push_tag(repo, tag, files, run=subprocess.run):
    """在暫存資料夾開一個沒有上一層的 commit，只放這組檔案，打 tag 推上去。"""
    with tempfile.TemporaryDirectory(prefix='lp-assets-') as tmp:
        for _, dest, data in files:
            full = os.path.join(tmp, dest)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, 'wb') as f:
                f.write(data)
        env = {**os.environ, 'GIT_AUTHOR_NAME': 'larch-preview', 'GIT_AUTHOR_EMAIL': 'larch-preview@localhost',
               'GIT_COMMITTER_NAME': 'larch-preview', 'GIT_COMMITTER_EMAIL': 'larch-preview@localhost'}
        for cmd in (['git', 'init', '-q'], ['git', 'add', '-A'], ['git', 'commit', '-q', '-m', f'素材 {tag}'],
                    ['git', 'tag', tag], ['git', 'push', '-q', f'https://github.com/{repo}.git', f'refs/tags/{tag}']):
            r = run(cmd, cwd=tmp, env=env, capture_output=True, text=True)
            if r.returncode:
                raise RuntimeError(f'{" ".join(cmd[:3])} 失敗：{(r.stderr or r.stdout).strip()[-300:]}')


def cdn_url(repo, tag, dest):
    return f'https://cdn.jsdelivr.net/gh/{repo}@{tag}/' + urllib.parse.quote(dest)


def check_urls(urls, fetch=_get, tries=4, log=print):
    bad = []
    for u in urls:
        for i in range(tries):
            try:
                fetch(u, timeout=60)
                break
            except Exception as e:
                if i == tries - 1:
                    bad.append({'url': u, 'error': str(e)})
                else:
                    time.sleep(3 * (i + 1))
    if bad:
        log(f'{len(bad)} 個網址打不開')
    return bad


def publish(project_path, repo=None, prefix=None, push=push_tag, fetch=_get, log=print, stamp=None):
    cfg = config.load().get('github') or {}
    repo = repo or cfg.get('repo')
    prefix = prefix or cfg.get('tagPrefix') or 'assets'
    if not repo or not re.fullmatch(r'[\w.-]+/[\w.-]+', repo):
        raise ValueError('沒有指定 GitHub repo：在 ~/.config/larch-preview/studio.json 設 github.repo，或用 --repo 帳號/repo')
    project_dir = os.path.dirname(os.path.abspath(project_path))
    doc = read_doc(project_path)
    rels = local_refs(doc, project_dir)
    if not rels:
        return {'files': 0, 'tags': [], 'urls': [], 'bad': [], 'backup': None}
    items = prepare(project_dir, rels)
    stamp = stamp or time.strftime('%Y%m%d%H%M%S')
    pid = rewrite.unwrap(doc).get('id')
    table, tags = {}, []
    for n, grp in enumerate(groups(items), 1):
        tag = tag_name(prefix, pid, n, stamp)
        log(f'推 {tag}：{len(grp)} 個檔，{sum(len(x[2]) for x in grp) // 1024} KB')
        push(repo, tag, grp)
        tags.append(tag)
        for rel, dest, _ in grp:
            table[rel] = cdn_url(repo, tag, dest)
    bad = check_urls(list(table.values()), fetch=fetch, log=log)
    if bad:   # 有網址打不開就不改 JSON，免得作品放上去缺圖
        return {'files': len(table), 'tags': tags, 'urls': list(table.values()), 'bad': bad, 'backup': None}
    for rel, dest, data in items:   # 轉成 WebP 的那份也留在本機，之後「抓回本機」會直接指回這個檔，不用再下載
        full = os.path.join(project_dir, dest)
        if dest != rel and not os.path.exists(full):
            with open(full, 'wb') as f:
                f.write(data)
    pattern = re.compile(r'(?<![\w/:.%-])(?:\./)?(' + '|'.join(re.escape(r) for r in sorted(table, key=len, reverse=True)) + r')(?![\w/])')
    new = map_strings(doc, lambda s: pattern.sub(lambda m: table[m.group(1)], s))
    bak = write_doc(project_path, new, 'publish-assets')
    return {'files': len(table), 'tags': tags, 'urls': list(table.values()), 'bad': [], 'backup': bak}


def main(argv=None):
    ap = argparse.ArgumentParser(description='專案素材抓回本機，或推上 GitHub 孤兒 tag')
    ap.add_argument('action', choices=['pull', 'publish'])
    ap.add_argument('project')
    ap.add_argument('--repo')
    ap.add_argument('--prefix')
    a = ap.parse_args(argv)
    res = pull(a.project) if a.action == 'pull' else publish(a.project, a.repo, a.prefix)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 1 if (res.get('failed') or res.get('bad')) else 0


if __name__ == '__main__':
    sys.exit(main())
