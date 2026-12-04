import json, os, shutil, tempfile, threading, time, unittest, urllib.error, urllib.request
from unittest import mock

import serve
from lp import studio

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = {'id': 'larch-rpg-system', 'name': 'RPG 系統', 'cards': []}


class Fixed(unittest.TestCase):
    def test_session_is_fake_local_user(self):
        code, body = studio.fixed_get('/api/auth/session')
        self.assertEqual(code, 200)
        self.assertTrue(body['authenticated'])
        self.assertEqual(body['user']['email'], 'local@localhost')

    def test_known_and_unknown(self):
        self.assertEqual(studio.fixed_get('/api/festivals/halloween-2026')[1]['active'], False)
        self.assertEqual(studio.fixed_get('/api/account/projects/p1/sharing')[1]['links'], [])
        self.assertEqual(studio.fixed_get('/api/trpg/access')[0], 403)
        self.assertIsNone(studio.fixed_get('/api/admin/users'))

    def test_no_real_account_data(self):
        text = json.dumps([studio.LOCAL_USER, studio.BILLING, studio.PRODUCT_FEATURES], ensure_ascii=False)
        self.assertNotIn('ching-tech', text)
        self.assertNotIn('trial-coupon', text)
        self.assertEqual(studio.BILLING['credits']['balance'], 0)


class Plugins(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.patch = mock.patch.object(studio, 'PLUGIN_CACHE', self.tmp)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        shutil.rmtree(self.tmp)

    def project(self):
        return {'settings': {'plugins': {'larch-rpg-system': {'enabled': True}, 'off': {'enabled': False}}}}

    def test_fetch_then_cache_then_offline(self):
        calls = []
        def fetch(url):
            calls.append(url)
            return json.dumps(PLUGIN).encode()
        self.assertEqual(studio.plugins(self.project(), fetch), {'installed': ['larch-rpg-system'], 'plugins': [PLUGIN]})
        self.assertEqual(calls, ['https://larch.ink/api/plugins/larch-rpg-system'])
        studio.plugins(self.project(), fetch)      # 一天內不重抓
        self.assertEqual(len(calls), 1)

        def offline(url):
            raise urllib.error.URLError('down')
        old = time.time() - 3 * 86400
        os.utime(os.path.join(self.tmp, 'larch-rpg-system.json'), (old, old))
        self.assertEqual(studio.plugins(self.project(), offline)['installed'], ['larch-rpg-system'])

    def test_never_fetched_and_offline(self):
        def offline(url):
            raise urllib.error.URLError('down')
        self.assertEqual(studio.plugins(self.project(), offline), {'installed': [], 'plugins': []})

    def test_bad_id_is_not_fetched(self):
        self.assertIsNone(studio.fetch_plugin('../etc', lambda url: self.fail(url)))


class Save(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, 'project.json')

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_keeps_agent_wrapper(self):
        with open(self.path, 'w') as f:
            json.dump({'project': {'name': '舊'}, 'revision': 3}, f)
        studio.save_project(self.path, {'name': '新'})
        with open(self.path) as f:
            self.assertEqual(json.load(f), {'project': {'name': '新'}, 'revision': 3})

    def test_backup_throttled_and_capped(self):
        with open(self.path, 'w') as f:
            f.write('{}')
        now = 1_800_000_000
        self.assertTrue(studio.backup(self.path, now))
        self.assertIsNone(studio.backup(self.path, now + 60))      # 十分鐘內不再備份
        d = os.path.join(self.tmp, studio.BACKUP_DIR)
        for i in range(1, studio.BACKUP_KEEP + 5):
            t = now + i * (studio.BACKUP_EVERY + 1)
            for f in os.listdir(d):   # 讓最新那份看起來夠舊
                os.utime(os.path.join(d, f), (t - studio.BACKUP_EVERY - 1,) * 2)
            studio.backup(self.path, t)
        self.assertEqual(len(os.listdir(d)), studio.BACKUP_KEEP)


class Player(unittest.TestCase):
    def test_saves_and_progress_roundtrip(self):
        p = studio.PlayerStore()
        p.put('/api/player-saves/p1/slot-1', {'save': {'savedAt': '2026-12-04', 'card': 'a'}})
        self.assertEqual(p.get('/api/player-saves/p1', {'slots': ['slot-1,slot-2']})[1],
                         {'slots': {'slot-1': {'savedAt': '2026-12-04', 'card': 'a'}}})
        self.assertEqual(p.get('/api/player-saves/p1', {'latest': ['1']})[1]['latest']['card'], 'a')
        self.assertEqual(p.get('/api/player-saves/p2', {'latest': ['1']})[1], {'latest': None})
        p.put('/api/player-progress/p1', {'record': {'seen': 1}})
        self.assertEqual(p.get('/api/player-progress/p1', {})[1], {'record': {'seen': 1}})


class Server(unittest.TestCase):
    """替身端點只回給 /studio 頁面；整份 PUT 的版本判斷。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.pj = os.path.join(self.tmp, 'project.json')
        shutil.copy(os.path.join(ROOT, 'fixtures', 'minimal', 'project.json'), self.pj)
        self.srv = serve.make_server(serve.Preview(self.pj), 0)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f'http://127.0.0.1:{self.srv.server_address[1]}'
        self.studio = {'Referer': self.base + '/studio?project=x'}

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close()
        shutil.rmtree(self.tmp)

    def call(self, path, method='GET', body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        h = {'Content-Type': 'application/json', **(headers or {})}
        req = urllib.request.Request(self.base + path, data, h, method=method)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.load(r), r.headers
        except urllib.error.HTTPError as e:
            return e.code, None, e.headers

    def test_session_only_for_studio(self):
        self.assertEqual(self.call('/api/auth/session', headers=self.studio)[0], 200)
        self.assertEqual(self.call('/api/auth/session')[0], 404)
        self.assertEqual(self.call('/api/auth/session', headers={'Referer': self.base + '/play/market/local'})[0], 404)
        self.assertEqual(self.call('/api/auth/session', headers={'Referer': 'http://evil.test/studio'})[0], 404)

    def test_studio_redirect(self):
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):
                return None
        opener = urllib.request.build_opener(NoRedirect)
        with self.assertRaises(urllib.error.HTTPError) as e:
            opener.open(self.base + '/studio')
        self.assertEqual(e.exception.code, 302)
        self.assertTrue(e.exception.headers['Location'].startswith('/studio?project='))

    def test_put_accepts_own_revision_rejects_outside_edit(self):
        code, project, headers = self.call('/api/account/projects/x', headers=self.studio)
        rev = headers['X-Larch-Revision']
        project['boards'][0]['nodes'][0]['data']['text'] = '改一'
        self.assertEqual(self.call('/api/account/projects/x', 'PUT', project, {**self.studio, 'If-Match': rev})[0], 200)
        # 編輯器沒跟上新版本號，但檔案最後是它自己寫的：照收
        project['boards'][0]['nodes'][0]['data']['text'] = '改二'
        self.assertEqual(self.call('/api/account/projects/x', 'PUT', project, {**self.studio, 'If-Match': rev})[0], 200)
        # 被別人（VS Code、agent）改過：擋
        time.sleep(0.01)
        with open(self.pj) as f:
            doc = json.load(f)
        doc['boards'][0]['nodes'][0]['data']['text'] = '外面改的'
        with open(self.pj, 'w') as f:
            json.dump(doc, f)
        self.assertEqual(self.call('/api/account/projects/x', 'PUT', project, {**self.studio, 'If-Match': rev})[0], 409)
        with open(self.pj) as f:
            self.assertEqual(json.load(f)['boards'][0]['nodes'][0]['data']['text'], '外面改的')
        self.assertTrue(os.path.isdir(os.path.join(self.tmp, studio.BACKUP_DIR)))

    def test_put_needs_studio(self):
        self.assertEqual(self.call('/api/account/projects/x', 'PUT', {}, {'If-Match': '0'})[0], 403)


if __name__ == '__main__':
    unittest.main()
