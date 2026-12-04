"""本機 Studio 的雲端替身：生圖轉 .11、素材上傳、素材搬家、推送前比對、版本紀錄。不連網。"""
import io, json, os, shutil, tempfile, threading, time, unittest, urllib.error, urllib.request
from unittest import mock

from PIL import Image

import serve
from lp import assets, cloud, config, diff, imagegen, media, studio

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def png(color=(0, 255, 0), size=(64, 64), square=(255, 0, 0)):
    im = Image.new('RGB', size, color)
    for x in range(20, 44):
        for y in range(20, 44):
            im.putpixel((x, y), square)
    b = io.BytesIO()
    im.save(b, 'PNG')
    return b.getvalue()


class Config(unittest.TestCase):
    def test_defaults_and_override(self):
        with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False) as f:
            json.dump({'image': {'provider': 'dot11', 'key': 'k1'}}, f)
        try:
            with mock.patch.dict(os.environ, {'LARCH_PREVIEW_CONFIG': f.name}):
                cfg = config.load()
                self.assertEqual(cfg['image']['provider'], 'dot11')
                self.assertTrue(cfg['image']['base'].startswith('https://'))   # 沒寫的沿用預設
                self.assertEqual(config.image_key(cfg), 'k1')
            with mock.patch.dict(os.environ, {'LARCH_PREVIEW_CONFIG': '/nonexistent.json'}):
                self.assertEqual(config.load()['image']['provider'], 'off')
        finally:
            os.remove(f.name)

    def test_status_off_without_provider(self):
        with mock.patch.object(config, 'load', return_value={'image': {'provider': 'off'}}):
            s = imagegen.status()
        self.assertFalse(s['configured'])
        self.assertIn('studio.json', s['error'])


class Cutout(unittest.TestCase):
    def test_green_background_becomes_transparent_without_green_fringe(self):
        out = imagegen.key_out(Image.open(io.BytesIO(png())))
        self.assertEqual(out.mode, 'RGBA')
        self.assertEqual(out.getpixel((0, 0))[3], 0)
        self.assertEqual(out.getpixel((32, 32)), (255, 0, 0, 255))
        r, g, b, a = out.getpixel((20, 32))   # 邊緣像素不能偏綠
        self.assertLessEqual(g, max(r, b))

    def test_busy_border_is_left_alone(self):
        im = Image.effect_noise((64, 64), 100).convert('RGB')
        self.assertEqual(imagegen.key_out(im).getchannel('A').getextrema(), (255, 255))

    def test_already_transparent_alpha_snapped(self):
        im = Image.new('RGBA', (8, 8), (10, 20, 30, 0))
        im.putpixel((4, 4), (1, 2, 3, 252))
        out = imagegen.key_out(im)
        self.assertEqual(out.getpixel((4, 4))[3], 255)


class Jobs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.calls = []

        def runner(prompt, size, refs=(), cancelled=lambda: False, on_state=lambda s: None):
            self.calls.append((prompt, size, len(refs)))
            on_state('running')
            return png()
        self.jobs = imagegen.Jobs(self.tmp, lambda url: png() if url == 'media/a.png' else None, runner)
        self.on = mock.patch.object(imagegen, 'status', return_value={'configured': True})
        self.on.start()

    def tearDown(self):
        self.on.stop()
        shutil.rmtree(self.tmp)

    def wait(self, rid):
        for _ in range(100):
            j = self.jobs.get(rid)
            if j['status'] not in ('queued', 'running'):
                return j
            time.sleep(0.02)
        self.fail('工作沒有結束')

    def test_portrait_job_completes_with_transparent_webp(self):
        self.jobs.submit({'requestId': 'abc-1', 'prompt': '女孩', 'kind': 'portrait',
                          'references': ['data:image/png;base64,' + __import__('base64').b64encode(png()).decode(), 'media/a.png']})
        j = self.wait('abc-1')
        self.assertEqual(j['status'], 'completed')
        self.assertTrue(j['image_url'].startswith('media/ai/portrait-'))
        self.assertTrue(j['image_url'].endswith('.webp'))
        im = Image.open(os.path.join(self.tmp, j['image_url']))
        self.assertEqual(im.getpixel((0, 0))[3], 0)
        prompt, size, nrefs = self.calls[0]
        self.assertIn('#00FF00', prompt)
        self.assertEqual((size, nrefs), ('1024x1536', 2))
        self.assertEqual(self.jobs.list('in-place')[0]['id'], 'abc-1')
        self.assertTrue(self.jobs.dismiss('abc-1'))
        self.assertIsNone(self.jobs.get('abc-1'))

    def test_scene_keeps_background_and_failure_message(self):
        self.jobs.submit({'requestId': 'abc-2', 'prompt': '海邊', 'kind': 'scene'})
        j = self.wait('abc-2')
        self.assertEqual(Image.open(os.path.join(self.tmp, j['image_url'])).mode, 'RGB')
        self.assertNotIn('#00FF00', self.calls[0][0])

        def broken(*a, **k):
            raise RuntimeError('額度用完')
        self.jobs.runner = broken
        self.jobs.submit({'requestId': 'abc-3', 'prompt': '海邊'})
        j = self.wait('abc-3')
        self.assertEqual(j['status'], 'failed')
        self.assertIn('額度用完', j['error'])

    def test_bad_input(self):
        with self.assertRaises(ValueError):
            self.jobs.submit({'requestId': '../x', 'prompt': 'a'})
        with self.assertRaises(ValueError):
            self.jobs.submit({'requestId': 'ok', 'prompt': ' '})

    def test_disabled_provider_refuses(self):
        with mock.patch.object(imagegen, 'status', return_value={'configured': False, 'error': '沒有開'}):
            with self.assertRaises(PermissionError):
                self.jobs.submit({'prompt': 'a'})

    def test_sync_edit_and_cutout(self):
        rel = self.jobs.sync_edit('media/a.png', '表情改成：笑')
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, rel)))
        self.assertIn('Image 1', self.calls[-1][0])
        rel = self.jobs.cutout('media/a.png')
        self.assertEqual(Image.open(os.path.join(self.tmp, rel)).getpixel((0, 0))[3], 0)


class Media(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_multipart_and_no_overwrite(self):
        body = (b'--XX\r\nContent-Disposition: form-data; name="file"; filename="../\xe8\x83\x8c\xe6\x99\xaf 1.png"\r\n'
                b'Content-Type: image/png\r\n\r\nPNGDATA\r\n--XX\r\nContent-Disposition: form-data; name="folder_path"\r\n\r\n/larch/x\r\n--XX--\r\n')
        fields = media.parse_multipart('multipart/form-data; boundary=XX', body)
        self.assertEqual(fields['file'][1], b'PNGDATA')
        a = media.store(self.tmp, fields['file'][0], fields['file'][1])
        b = media.store(self.tmp, fields['file'][0], b'other')
        self.assertTrue(a.startswith('media/uploads/'))
        self.assertNotIn('..', a)
        self.assertNotEqual(a, b)
        with open(os.path.join(self.tmp, a), 'rb') as f:
            self.assertEqual(f.read(), b'PNGDATA')

    def test_chunks(self):
        c = media.Chunks(self.tmp)
        u = c.start({'name': 'v.mp4', 'size': 6})['id']
        self.assertEqual(c.put(u, 0, b'abc'), {'received': 3})
        self.assertEqual(c.put(u, 0, b'abc')['code'], 'CHUNK_OFFSET')
        c.put(u, 3, b'def')
        rel = c.finish(u, self.tmp)
        with open(os.path.join(self.tmp, rel), 'rb') as f:
            self.assertEqual(f.read(), b'abcdef')


class Assets(unittest.TestCase):
    R2 = 'https://pub-0123abcd.r2.dev/u/p/1_bg.png'

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.pj = os.path.join(self.tmp, 'project.json')
        rpg = json.dumps({'tilesets': [{'url': self.R2}], 'note': 'x'})
        self.doc = {'project': {'id': 'project-abcdef12-3', 'boards': [{'id': 'b', 'nodes': [
            {'id': 'n1', 'data': {'background': self.R2, 'pluginValues': {'map': rpg}}},
            {'id': 'n2', 'data': {'background': 'local/hero.png', 'text': '看 local/hero.png 這張'}}]}]}}
        with open(self.pj, 'w') as f:
            json.dump(self.doc, f)
        os.makedirs(os.path.join(self.tmp, 'local'))
        with open(os.path.join(self.tmp, 'local', 'hero.png'), 'wb') as f:
            f.write(png(size=(3000, 1000)))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def load(self):
        with open(self.pj) as f:
            return json.load(f)

    def test_pull_rewrites_whole_and_embedded_urls(self):
        res = assets.pull(self.pj, fetch=lambda u: b'IMG', log=lambda *a: None)
        self.assertEqual((res['downloaded'], res['failed']), (1, []))
        p = self.load()['project']
        rel = p['boards'][0]['nodes'][0]['data']['background']
        self.assertTrue(rel.startswith('media/remote/pub-0123abcd.r2.dev/'))
        self.assertIn(rel, p['boards'][0]['nodes'][0]['data']['pluginValues']['map'])
        self.assertNotIn('https://', json.dumps(p))
        self.assertTrue(os.path.isfile(res['backup']))
        # 再跑一次：沒有遠端網址，什麼都不做
        self.assertEqual(assets.pull(self.pj, fetch=lambda u: self.fail(u), log=lambda *a: None)['changed'], 0)

    def test_pull_failure_keeps_url(self):
        def down(u):
            raise OSError('404')
        res = assets.pull(self.pj, fetch=down, log=lambda *a: None)
        self.assertEqual(len(res['failed']), 1)
        self.assertIn(self.R2, json.dumps(self.load()))

    def test_publish_converts_groups_and_rewrites(self):
        pushed = []
        res = assets.publish(self.pj, repo='me/assets', prefix='v1x', push=lambda repo, tag, files: pushed.append((tag, files)),
                             fetch=lambda u, timeout=60: b'', log=lambda *a: None, stamp='20261204')
        tag, files = pushed[0]
        self.assertFalse(tag.startswith('v1'))   # v＋數字開頭會被 jsDelivr 當版本號
        self.assertEqual([f[1] for f in files], ['local/hero.webp'])
        im = Image.open(io.BytesIO(files[0][2]))
        self.assertEqual((im.format, max(im.size)), ('WEBP', assets.MAX_EDGE))
        url = f'https://cdn.jsdelivr.net/gh/me/assets@{tag}/local/hero.webp'
        n2 = self.load()['project']['boards'][0]['nodes'][1]['data']
        self.assertEqual(n2['background'], url)
        self.assertEqual(n2['text'], f'看 {url} 這張')
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, 'local', 'hero.webp')))
        # 推上去的檔，抓回本機時直接指回本機那份
        res = assets.pull(self.pj, fetch=lambda u: b'R2', log=lambda *a: None)
        self.assertEqual(self.load()['project']['boards'][0]['nodes'][1]['data']['background'], 'local/hero.webp')

    def test_publish_bad_urls_leave_json(self):
        def down(u, timeout=60):
            raise OSError('403')
        with mock.patch.object(assets.time, 'sleep'):
            res = assets.publish(self.pj, repo='me/assets', push=lambda *a: None, fetch=down, log=lambda *a: None)
        self.assertTrue(res['bad'])
        self.assertEqual(self.load(), self.doc)

    def test_publish_needs_repo(self):
        with mock.patch.object(config, 'load', return_value={'github': {}}):
            with self.assertRaises(ValueError):
                assets.publish(self.pj)

    def test_groups_limit(self):
        items = [('a', 'a', b'x' * 30), ('b', 'b', b'x' * 30), ('c', 'c', b'x' * 10)]
        self.assertEqual([[i[0] for i in g] for g in assets.groups(items, limit=50)], [['a'], ['b', 'c']])

    def test_served_roundtrip(self):
        p = self.load()['project']
        served = assets.to_served(p, self.tmp)
        n2 = served['boards'][0]['nodes'][1]['data']
        self.assertEqual(n2['background'], '/files/local/hero.png')
        self.assertEqual(n2['text'], '看 /files/local/hero.png 這張')
        self.assertEqual(served['boards'][0]['nodes'][0]['data']['background'], self.R2)   # 網址不動
        self.assertEqual(assets.from_served(served), p)
        labels = assets.to_served({'name': 'local/hero.png', 'url': 'local/hero.png'}, self.tmp)
        self.assertEqual(labels, {'name': 'local/hero.png', 'url': '/files/local/hero.png'})   # 名稱剛好是檔名也不改
        missing = assets.to_served({'a': 'nothere/x.png'}, self.tmp)
        self.assertEqual(missing, {'a': 'nothere/x.png'})   # 資料夾裡沒有的不改


class Diff(unittest.TestCase):
    def project(self):
        return {'id': 'p', 'name': '作品', 'settings': {'plugins': {'x': {'v': '{"a":1}'}}},
                'characters': [{'id': 'c1', 'name': '甲'}],
                'boards': [{'id': 'b1', 'name': '主線', 'nodes': [
                    {'id': 'n1', 'position': {'x': 0, 'y': 0}, 'data': {'type': 'dialogue', 'text': '你好'}},
                    {'id': 'n2', 'position': {'x': 1, 'y': 0}, 'data': {'type': 'dialogue', 'text': '再見'}}], 'edges': []}]}

    def test_editor_noise_is_not_a_change(self):
        a, b = self.project(), self.project()
        for n in b['boards'][0]['nodes']:
            n['measured'] = {'width': 200, 'height': 80}
            n['type'] = 'story'
        b['settings']['liveApiKey'] = 'secret'
        b['settings']['plugins']['x']['v'] = '{ "a": 1 }'
        self.assertTrue(diff.compare(a, b)['same'])

    def test_real_changes_listed(self):
        a, b = self.project(), self.project()
        b['boards'][0]['nodes'][0]['data']['text'] = '你好嗎'
        b['boards'][0]['nodes'].pop()
        b['boards'][0]['nodes'].append({'id': 'n3', 'data': {'title': '新卡'}})
        b['characters'][0]['name'] = '乙'
        d = diff.compare(a, b)
        bd = d['boards'][0]
        self.assertEqual([c['id'] for c in bd['changed']], ['n1'])
        self.assertEqual(bd['changed'][0]['fields'], ['text'])
        self.assertEqual([n['id'] for n in bd['added']], ['n3'])
        self.assertEqual([n['id'] for n in bd['removed']], ['n2'])
        self.assertEqual(d['sections']['characters']['changed'], ['c1'])
        text = '\n'.join(diff.summary(d))
        self.assertIn('改了 1 張卡', text)
        self.assertIn('角色', text)

    def test_strip_for_push(self):
        p = self.project()
        p['settings']['liveApiKey'] = 'secret'
        self.assertNotIn('liveApiKey', diff.strip_for_push(p)['settings'])
        self.assertIn('liveApiKey', p['settings'])   # 原物件不動


class Cloud(unittest.TestCase):
    def test_weak_etag(self):
        self.assertEqual(cloud._etag('W/"413"'), '413')
        self.assertEqual(cloud._etag('"7"'), '7')
        self.assertEqual(cloud._etag(''), '')

    def test_push_refuses_when_cloud_changed_after_diff_and_strips_key(self):
        tmp = tempfile.mkdtemp()
        try:
            pj = os.path.join(tmp, 'project.json')
            with open(pj, 'w') as f:
                json.dump({'project': {'id': 'p', 'settings': {'liveApiKey': 'secret'}}}, f)
            with mock.patch.object(cloud, 'fetch_cloud_project', return_value=({}, '5', '5')):
                with self.assertRaises(RuntimeError):
                    cloud.push(pj, 'p', 'key', expect_etag='4')
                sent = {}

                class R:
                    headers = {'ETag': 'W/"6"', 'X-Larch-Revision': '6'}
                    def __enter__(self): return self
                    def __exit__(self, *a): pass
                    def read(self): return b'{"name": "p"}'

                def urlopen(req, timeout=30):
                    sent['body'] = json.loads(req.data)
                    sent['if'] = req.headers['If-match']
                    return R()
                with mock.patch.object(cloud.urllib.request, 'urlopen', urlopen):
                    res = cloud.push(pj, 'p', 'key', expect_etag='5')
            self.assertEqual(res['revision'], '6')
            self.assertEqual(sent['if'], '"5"')
            self.assertNotIn('project', sent['body']['project'])           # 沒有包兩層
            self.assertNotIn('liveApiKey', sent['body']['project']['settings'])
        finally:
            shutil.rmtree(tmp)


class Versions(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.pj = os.path.join(self.tmp, 'project.json')
        with open(self.pj, 'w') as f:
            json.dump({'name': '一'}, f)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_create_list_restore(self):
        v = studio.create_version(self.pj, 'p', '第一版')
        self.assertEqual(v['label'], '第一版')
        with open(self.pj, 'w') as f:
            json.dump({'name': '二'}, f)
        studio.save_recovery(self.pj, {'name': '編輯器手上的', 'bg': '/files/a.png'})
        listed = studio.versions(self.pj, 'p')['versions']
        self.assertEqual({x['label'] for x in listed} >= {'第一版', '還原前編輯器手上那份'}, True)
        rec = next(x for x in listed if x['id'].endswith('.recovery'))
        self.assertEqual(json.loads(studio.read_version(self.pj, rec['id']))['bg'], 'a.png')
        studio.restore_version(self.pj, v['id'])
        with open(self.pj) as f:
            self.assertEqual(json.load(f), {'name': '一'})
        self.assertTrue(any(x['id'].endswith('.before-restore') for x in studio.versions(self.pj, 'p')['versions']))
        with self.assertRaises(KeyError):
            studio.restore_version(self.pj, '../project.json')
        self.assertIsNone(studio.read_version(self.pj, '../project.json'))

    def test_manual_versions_not_rotated(self):
        studio.create_version(self.pj, 'p')
        now = time.time()
        for i in range(studio.BACKUP_KEEP + 3):
            t = now + i * (studio.BACKUP_EVERY + 1)
            d = os.path.join(self.tmp, studio.BACKUP_DIR)
            for f in os.listdir(d):
                os.utime(os.path.join(d, f), (t - studio.BACKUP_EVERY - 1,) * 2)
            with mock.patch.object(studio.time, 'strftime', return_value=f'20990101-{i:06d}'):
                studio.backup(self.pj, t)
        self.assertTrue(any(f.endswith('.manual') for f in os.listdir(os.path.join(self.tmp, studio.BACKUP_DIR))))


class CollabOrder(unittest.TestCase):
    def test_new_media_goes_first_like_editor(self):
        from lp import collab
        p = {'media': [{'id': 'a'}], 'boards': [{'id': 'b', 'nodes': [{'id': 'n1'}]}]}
        p = collab.apply_edits(p, [{'type': 'set', 'path': ['media', {'id': 'new'}], 'value': {'id': 'new'}},
                                   {'type': 'set', 'path': ['boards', {'id': 'b'}, 'nodes', {'id': 'n2'}], 'value': {'id': 'n2'}}])
        self.assertEqual([m['id'] for m in p['media']], ['new', 'a'])
        self.assertEqual([n['id'] for n in p['boards'][0]['nodes']], ['n1', 'n2'])   # 其他陣列照舊接在後面

    def test_recovery_capped(self):
        tmp = tempfile.mkdtemp()
        try:
            pj = os.path.join(tmp, 'project.json')
            with open(pj, 'w') as f:
                f.write('{}')
            for i in range(studio.RECOVERY_KEEP + 3):
                with mock.patch.object(studio.time, 'strftime', return_value=f'20990101-{i:06d}'):
                    studio.save_recovery(pj, {'n': i})
            left = [f for f in os.listdir(os.path.join(tmp, studio.BACKUP_DIR)) if f.endswith('.recovery')]
            self.assertEqual(len(left), studio.RECOVERY_KEEP)
        finally:
            shutil.rmtree(tmp)


class Server(unittest.TestCase):
    """伺服器這層：相對路徑素材送出去是 /files/、存回來是相對路徑；上傳；版本；生圖狀態。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.pj = os.path.join(self.tmp, 'project.json')
        doc = json.load(open(os.path.join(ROOT, 'fixtures', 'minimal', 'project.json')))
        doc['boards'][0]['nodes'][0]['data']['background'] = 'bg/room.png'
        with open(self.pj, 'w') as f:
            json.dump(doc, f)
        os.makedirs(os.path.join(self.tmp, 'bg'))
        with open(os.path.join(self.tmp, 'bg', 'room.png'), 'wb') as f:
            f.write(png())
        self.srv = serve.make_server(serve.Preview(self.pj), 0)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f'http://127.0.0.1:{self.srv.server_address[1]}'
        self.studio = {'Referer': self.base + '/studio?project=x'}

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close()
        shutil.rmtree(self.tmp)

    def call(self, path, method='GET', body=None, headers=None, raw=None, ctype='application/json'):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(self.base + path, data, {'Content-Type': ctype, **(headers or {})}, method=method)
        try:
            with urllib.request.urlopen(req) as r:
                b = r.read()
                return r.status, (json.loads(b) if 'json' in (r.headers['Content-Type'] or '') else b), r.headers
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b'null'), e.headers

    def test_served_shape_and_save_back(self):
        code, project, headers = self.call('/api/account/projects/x', headers=self.studio)
        self.assertEqual(project['boards'][0]['nodes'][0]['data']['background'], '/files/bg/room.png')
        project['boards'][0]['nodes'][0]['data']['text'] = '改過'
        self.assertEqual(self.call('/api/account/projects/x', 'PUT', project,
                                   {**self.studio, 'If-Match': headers['X-Larch-Revision']})[0], 200)
        with open(self.pj) as f:
            saved = json.load(f)['boards'][0]['nodes'][0]['data']
        self.assertEqual((saved['background'], saved['text']), ('bg/room.png', '改過'))

    def test_relative_media_served_at_root_and_studio(self):
        for p in ('/bg/room.png', '/studio/bg/room.png', '/files/bg/room.png'):
            self.assertEqual(self.call(p)[0], 200, p)
        self.assertEqual(self.call('/project.json')[0], 404)   # 專案檔本身不從根目錄給

    def test_thumbnail(self):
        code, body, headers = self.call('/api/media/thumbnail?w=32&url=bg/room.png', headers=self.studio)
        self.assertEqual((code, headers['Content-Type']), (200, 'image/webp'))
        self.assertEqual(Image.open(io.BytesIO(body)).size[0], 32)

    def test_upload_needs_same_origin(self):
        raw = (b'--XX\r\nContent-Disposition: form-data; name="file"; filename="a.png"\r\nContent-Type: image/png\r\n\r\n'
               + png() + b'\r\n--XX--\r\n')
        ct = 'multipart/form-data; boundary=XX'
        code, body, _ = self.call('/api/akarion/media', 'POST', raw=raw, ctype=ct, headers=self.studio)
        self.assertEqual(code, 200)
        self.assertTrue(body['url'].startswith('/files/media/uploads/'))   # 跟載入專案時一樣的形式，編輯器才不會當成衝突
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, body['url'][len('/files/'):])))
        self.assertEqual(self.call('/api/akarion/media', 'POST', raw=raw, ctype=ct,
                                   headers={**self.studio, 'Origin': 'http://evil.test'})[0], 403)

    def test_versions_endpoints(self):
        code, v, _ = self.call('/api/account/projects/x/versions', 'POST', {'label': '存一下'}, self.studio)
        self.assertEqual(code, 200)
        code, listed, _ = self.call('/api/account/projects/x/versions', headers=self.studio)
        self.assertIn('存一下', [x['label'] for x in listed['versions']])
        self.assertEqual(self.call(f'/api/account/projects/x/versions/{v["id"]}/restore', 'POST', raw=b'',
                                   headers=self.studio)[0], 200)

    def test_image_status_and_voice(self):
        with mock.patch.object(config, 'load', return_value={'image': {'provider': 'off'}}):
            code, s, _ = self.call('/api/akarion/ai/image/status', headers=self.studio)
            self.assertFalse(s['configured'])
            code, err, _ = self.call('/api/akarion/ai/image/jobs', 'POST', {'prompt': 'a'}, self.studio)
            self.assertEqual(code, 503)
        code, err, _ = self.call('/api/ai/voice', 'POST', {'text': 'a'}, self.studio)
        self.assertEqual(code, 501)
        self.assertIn('本機版不支援', err['error'])

    def test_desktop_capabilities(self):
        code, caps, _ = self.call('/api/lp/desktop/capabilities')
        self.assertEqual(code, 200)
        for key, focus in (('pushLarch', 'sec-larch'), ('pushGithub', 'sec-github')):
            self.assertTrue(caps[key].startswith('/shell/tools.html?focus='))
            page = self.call(caps[key].split('?')[0])[1]
            self.assertIn(focus.encode(), page)

    def test_studio_page_gets_tools_button(self):
        code, html, _ = self.call('/studio?project=x')
        self.assertIn(b'/shell/studio-tools.js', html)


if __name__ == '__main__':
    unittest.main()
