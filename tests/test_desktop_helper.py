"""desktop/helper.py：桌面程式用的新建、zip 匯入匯出。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HELPER = os.path.join(ROOT, 'desktop', 'helper.py')


def run(*args):
    p = subprocess.run([sys.executable, HELPER, *args], capture_output=True, text=True)
    return p.returncode, json.loads(p.stdout.strip().splitlines()[-1])


class HelperTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_new_project_is_playable_shape(self):
        code, out = run('new', self.root, '我的故事')
        self.assertEqual(code, 0, out)
        with open(out['path'], encoding='utf-8') as f:
            proj = json.load(f)
        self.assertEqual(proj['name'], '我的故事')
        self.assertTrue(proj['boards'][0]['nodes'][0]['data']['start'])
        # 同名再建一次不會蓋掉
        code, out2 = run('new', self.root, '我的故事')
        self.assertNotEqual(out['path'], out2['path'])

    def test_export_then_import_roundtrip_skips_backups(self):
        _, out = run('new', self.root, 'demo')
        d = os.path.dirname(out['path'])
        os.makedirs(os.path.join(d, 'bg'))
        open(os.path.join(d, 'bg', 'night.webp'), 'wb').write(b'img')
        os.makedirs(os.path.join(d, '.studio-backups'))
        open(os.path.join(d, '.studio-backups', 'x.json'), 'w').write('{}')
        open(os.path.join(d, 'project.json.bak.20261204_120000'), 'w').write('{}')
        zip_path = os.path.join(self.root, 'demo.zip')
        code, ex = run('export-zip', out['path'], zip_path)
        self.assertEqual(code, 0, ex)
        names = zipfile.ZipFile(zip_path).namelist()
        self.assertEqual(sorted(names), ['bg/night.webp', 'project.json'])

        dest = os.path.join(self.root, 'imported')
        code, im = run('import-zip', zip_path, dest)
        self.assertEqual(code, 0, im)
        self.assertTrue(im['path'].endswith('project.json'))
        self.assertTrue(os.path.isfile(os.path.join(os.path.dirname(im['path']), 'bg', 'night.webp')))

    def test_import_finds_nested_project_json(self):
        zip_path = os.path.join(self.root, 'nested.zip')
        with zipfile.ZipFile(zip_path, 'w') as z:
            z.writestr('作品/project.json', '{"boards": []}')
            z.writestr('作品/deep/other/project.json', '{}')
        code, out = run('import-zip', zip_path, os.path.join(self.root, 'p'))
        self.assertEqual(code, 0, out)
        self.assertTrue(out['path'].endswith(os.path.join('作品', 'project.json')))

    def test_import_rejects_path_traversal(self):
        zip_path = os.path.join(self.root, 'evil.zip')
        with zipfile.ZipFile(zip_path, 'w') as z:
            z.writestr('../escape.txt', 'x')
            z.writestr('project.json', '{}')
        code, out = run('import-zip', zip_path, os.path.join(self.root, 'p'))
        self.assertEqual(code, 1)
        self.assertIn('不安全', out['error'])
        self.assertFalse(os.path.exists(os.path.join(self.root, 'escape.txt')))

    def test_info_reads_wrapped_name(self):
        p = os.path.join(self.root, 'w.json')
        open(p, 'w', encoding='utf-8').write(json.dumps({'project': {'name': '包起來', 'id': 'x'}}))
        code, out = run('info', p)
        self.assertEqual((code, out['name']), (0, '包起來'))

    def test_bad_usage_is_json(self):
        code, out = run('nope')
        self.assertEqual(code, 2)
        self.assertIn('用法', out['error'])


if __name__ == '__main__':
    unittest.main()
