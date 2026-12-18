"""
Tests of the folders, the dated logs, the list of apps and the icons. No window and no node needed:

    python -m unittest discover -s tests -t .      (or: make check)
"""

import datetime
import logging
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from Fcp import Logs
from Hyphae import Apps, Paths

ROOT = Path(__file__).resolve().parent.parent
KEYS = ('hyphae', 'radio', 'site', 'tube', 'movie', 'chat', 'social', 'drive')


class TempHome(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {'HYPHAE_HOME': str(self.home)})
        self.env.start()
        for key in KEYS + ('menu',):
            os.environ.pop('HYPHAE_{0}_HOME'.format(key.upper()), None)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()


class PathsTest(TempHome):
    def test_layout(self):
        self.assertEqual(Paths.app_dir('chat'), self.home / 'chat')
        self.assertTrue((self.home / 'chat').is_dir())
        self.assertEqual(Paths.log_file('chat'), self.home / 'logs' / 'chat.log')

    def test_one_app_elsewhere(self):
        alice = self.home / 'alice'
        with mock.patch.dict(os.environ, {'HYPHAE_CHAT_HOME': str(alice)}):
            self.assertEqual(Paths.app_dir('chat'), alice)
            self.assertEqual(Paths.log_dir('chat'), alice / 'logs')
            self.assertEqual(Paths.log_dir('radio'), self.home / 'logs')

    def test_old_site_folder_is_moved(self):
        old = self.home / 'freewebsite'
        old.mkdir()
        (old / 'freewebsite.db').write_text('db')
        (old / 'conf').write_text('conf')
        folder = Paths.app_dir('site')
        self.assertFalse(old.exists())
        self.assertEqual((folder / 'site.db').read_text(), 'db')
        self.assertEqual((folder / 'conf').read_text(), 'conf')

    def test_old_site_folder_is_left_when_the_new_one_exists(self):
        (self.home / 'freewebsite').mkdir()
        (self.home / 'site').mkdir()
        Paths.app_dir('site')
        self.assertTrue((self.home / 'freewebsite').exists())


class LogsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def logger(self, handler):
        logger = logging.getLogger('test-{0}'.format(id(handler)))
        logger.propagate = False
        logger.setLevel(logging.DEBUG)
        logger.addHandler(handler)
        self.addCleanup(lambda: (logger.removeHandler(handler), handler.close()))
        return logger

    def test_file_has_the_date(self):
        handler = Logs.DailyFileHandler(self.folder / 'chat.log')
        self.logger(handler).info('hello')
        today = datetime.date.today().isoformat()
        self.assertEqual([p.name for p in self.folder.iterdir()], ['chat-{0}.log'.format(today)])

    def test_new_day_new_file(self):
        handler = Logs.DailyFileHandler(self.folder / 'chat.log')
        log = self.logger(handler)
        with mock.patch.object(Logs, 'today', return_value=datetime.date(2026, 12, 1)):
            log.info('one')
        with mock.patch.object(Logs, 'today', return_value=datetime.date(2026, 12, 2)):
            log.info('two')
        names = sorted(p.name for p in self.folder.iterdir())
        self.assertEqual(names, ['chat-2026-12-01.log', 'chat-2026-12-02.log'])

    def test_a_full_day_continues_in_parts(self):
        handler = Logs.DailyFileHandler(self.folder / 'chat.log', max_bytes=100)
        log = self.logger(handler)
        with mock.patch.object(Logs, 'today', return_value=datetime.date(2026, 12, 3)):
            for _ in range(10):
                log.info('x' * 40)
        names = sorted(p.name for p in self.folder.iterdir())
        self.assertIn('chat-2026-12-03.log', names)
        self.assertIn('chat-2026-12-03.1.log', names)
        self.assertTrue(all(p.stat().st_size < 200 for p in self.folder.iterdir()))

    def test_old_files_are_deleted(self):
        for name in ('chat-2026-11-01.log', 'chat-2026-12-10.log', 'radio-2026-11-01.log', 'notes.txt'):
            (self.folder / name).write_text('x')
        Logs.prune(self.folder, 'chat', keep_days=14, day=datetime.date(2026, 12, 18))
        names = sorted(p.name for p in self.folder.iterdir())
        self.assertEqual(names, ['chat-2026-12-10.log', 'notes.txt', 'radio-2026-11-01.log'])

    def test_one_handler_per_file(self):
        path = self.folder / 'tube.log'
        self.assertIs(Logs.shared_handler(path), Logs.shared_handler(str(path)))


class AppsTest(TempHome):
    def test_every_app_is_found(self):
        for app in Apps.APPS:
            self.assertTrue(Apps.is_installed(app), app.module)

    def test_console_log_of_one_run(self):
        log_dir = self.home / 'logs'
        runner = Apps.Runner(log_dir=log_dir, build_command=lambda app: [os.sys.executable, '-c', 'print("hi")'])
        app = Apps.find_app('chat')
        process = runner.start(app)
        process.wait(30)
        finished = runner.poll()
        self.assertEqual(len(finished), 1)
        self.assertIn('hi', finished[0].log)
        self.assertTrue(Apps.log_path(app, log_dir).name.startswith('menu-chat-'))


class IconsTest(unittest.TestCase):
    def test_every_app_has_its_icons(self):
        icons = ROOT / 'Hyphae' / 'assets' / 'icons'
        for key in KEYS:
            for size in (16, 32, 48, 64, 128, 256, 512):
                self.assertTrue((icons / key / '{0}.png'.format(size)).is_file(), (key, size))
            self.assertTrue((icons / '{0}.ico'.format(key)).is_file(), key)
            self.assertTrue((icons / '{0}.icns'.format(key)).is_file(), key)

    def test_every_app_in_the_menu_has_an_icon(self):
        self.assertEqual({app.key for app in Apps.APPS} | {'hyphae'}, set(KEYS))


if __name__ == '__main__':
    unittest.main()
