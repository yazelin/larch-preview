import os
import shutil
import tempfile
import unittest
from export_pages import export_static_site

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE = os.path.join(ROOT, 'fixtures', 'minimal', 'project.json')

class TestExportPages(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_export_minimal(self):
        export_static_site(FIXTURE, self.tmp, copy_assets=False)
        self.assertTrue(os.path.exists(os.path.join(self.tmp, 'index.html')))
        self.assertTrue(os.path.exists(os.path.join(self.tmp, 'market.json')))
        self.assertTrue(os.path.exists(os.path.join(self.tmp, 'assets')))

        with open(os.path.join(self.tmp, 'index.html'), 'r', encoding='utf-8') as f:
            html = f.read()
        self.assertIn('__LARCH_GAME_SITE__', html)
        self.assertIn('window.localStorage', html)

    def test_webgame_assets_link_then_copy(self):
        project = os.path.join(ROOT, 'fixtures', 'webgame', 'project.json')
        game = os.path.join(self.tmp, 'webgame', 'localwebgame00001')
        export_static_site(project, self.tmp)
        self.assertTrue(os.path.islink(game))
        export_static_site(project, self.tmp, copy_assets=True)
        self.assertFalse(os.path.islink(game))
        self.assertTrue(os.path.isfile(os.path.join(game, 'index.html')))

if __name__ == '__main__':
    unittest.main()
