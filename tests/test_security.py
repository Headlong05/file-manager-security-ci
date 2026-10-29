import io
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path

from database import Database
from manager import FileManager, MAX_ARCHIVE, MAX_TEXT, parse_xml, safe_name


class SecurityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = Database(self.root / 'test.sqlite3')
        self.alice = self.db.register('alice', 'password123')
        self.bob = self.db.register('bob', 'password456')
        self.fm = FileManager(self.db, self.root / 'data', self.alice)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def archive(self, entries):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as z:
            for name, content in entries:
                z.writestr(name, content)
        self.fm.write_bytes('attack.zip', buffer.getvalue())

    def test_sql_injection_does_not_authenticate(self):
        self.assertIsNone(self.db.authenticate("alice' OR 1=1 --", 'password123'))
        self.assertEqual(self.db.authenticate('alice', 'password123'), self.alice)
        self.assertIsNone(self.db.authenticate('alice', 'wrongpass'))

    def test_path_traversal(self):
        for name in ('../escape', '..\\escape', '/absolute', 'a/b', 'a\\b', '.', '..'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                safe_name(name)
        self.assertFalse((self.root / 'escape').exists())

    def test_xml_bomb_and_external_entity_rejected(self):
        for data in (b'<!DOCTYPE x [<!ENTITY a "ha">]><x>&a;</x>',
                     b'<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><x>&e;</x>'):
            with self.subTest(data=data), self.assertRaises(ValueError):
                parse_xml(data)
        self.assertEqual(parse_xml(b'<x>ok</x>').text, 'ok')
        with self.assertRaises(ValueError):
            parse_xml(b'x' * (MAX_TEXT + 1))

    def test_zip_slip_rejected_without_writing(self):
        self.archive([('good.txt', b'ok'), ('../escape.txt', b'bad')])
        with self.assertRaises(ValueError):
            self.fm.extract_zip('attack.zip')
        self.assertFalse((self.root / 'data' / 'escape.txt').exists())
        self.assertFalse((self.fm.folder / 'good.txt').exists())

    def test_zip_bomb_rejected(self):
        self.archive([('large.txt', b'0' * (MAX_ARCHIVE + 1))])
        with self.assertRaises(ValueError):
            self.fm.extract_zip('attack.zip')
        self.assertFalse((self.fm.folder / 'large.txt').exists())

    def test_zip_symlink_rejected(self):
        info = zipfile.ZipInfo('link')
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        self.archive([(info, b'outside')])
        with self.assertRaises(ValueError):
            self.fm.extract_zip('attack.zip')

    def test_ownership_and_overwrite(self):
        self.fm.write_bytes('secret.txt', b'secret')
        other = FileManager(self.db, self.root / 'data', self.bob)
        with self.assertRaises(FileNotFoundError):
            other.read_bytes('secret.txt')
        self.archive([('secret.txt', b'changed')])
        with self.assertRaises(FileExistsError):
            self.fm.extract_zip('attack.zip')
        self.assertEqual(self.fm.read_bytes('secret.txt'), b'secret')

    def test_normal_zip_and_duplicate_input(self):
        self.fm.write_bytes('a.txt', b'hello')
        with self.assertRaises(ValueError):
            self.fm.create_zip('bad.zip', ['a.txt', 'a.txt'])
        self.fm.create_zip('good.zip', ['a.txt'])
        self.fm.delete('a.txt')
        self.assertEqual(self.fm.extract_zip('good.zip'), ['a.txt'])
        self.assertEqual(self.fm.read_bytes('a.txt'), b'hello')


if __name__ == '__main__':
    unittest.main()
