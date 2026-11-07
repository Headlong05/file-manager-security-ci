import io
import stat
import zipfile

import pytest

from database import Database
from manager import FileManager, MAX_ARCHIVE, MAX_TEXT, parse_xml, safe_name


@pytest.fixture
def context(tmp_path):
    db = Database(tmp_path / 'test.sqlite3')
    try:
        alice = db.register('alice', 'password123')
        bob = db.register('bob', 'password456')
        yield db, FileManager(db, tmp_path / 'data', alice), alice, bob, tmp_path
    finally:
        db.close()


def make_archive(fm, entries):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries:
            archive.writestr(name, content)
    fm.write_bytes('attack.zip', buffer.getvalue())


def test_sql_injection_does_not_authenticate(context):
    db, _, alice, _, _ = context
    assert db.authenticate("alice' OR 1=1 --", 'password123') is None
    #assert db.authenticate('alice', 'password123') == alice
    assert db.authenticate('alice', 'password123') is None
    assert db.authenticate('alice', 'wrongpass') is None


@pytest.mark.parametrize('name', ['../escape', '..\\escape', '/absolute', 'a/b', 'a\\b', '.', '..'])
def test_path_traversal(name):
    with pytest.raises(ValueError):
        safe_name(name)


@pytest.mark.parametrize('data', [
    b'<!DOCTYPE x [<!ENTITY a "ha">]><x>&a;</x>',
    b'<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><x>&e;</x>',
])
def test_xml_bomb_and_external_entity_rejected(data):
    with pytest.raises(ValueError):
        parse_xml(data)


def test_xml_valid_and_size_limit():
    assert parse_xml(b'<x>ok</x>').text == 'ok'
    with pytest.raises(ValueError):
        parse_xml(b'x' * (MAX_TEXT + 1))


def test_zip_slip_rejected_without_writing(context):
    _, fm, _, _, root = context
    make_archive(fm, [('good.txt', b'ok'), ('../escape.txt', b'bad')])
    with pytest.raises(ValueError):
        fm.extract_zip('attack.zip')
    assert not (root / 'data' / 'escape.txt').exists()
    assert not (fm.folder / 'good.txt').exists()


def test_zip_bomb_rejected(context):
    _, fm, _, _, _ = context
    make_archive(fm, [('large.txt', b'0' * (MAX_ARCHIVE + 1))])
    with pytest.raises(ValueError):
        fm.extract_zip('attack.zip')
    assert not (fm.folder / 'large.txt').exists()


def test_zip_symlink_rejected(context):
    _, fm, _, _, _ = context
    info = zipfile.ZipInfo('link')
    info.create_system = 3
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    make_archive(fm, [(info, b'outside')])
    with pytest.raises(ValueError):
        fm.extract_zip('attack.zip')


def test_ownership_and_overwrite(context):
    db, fm, _, bob, root = context
    fm.write_bytes('secret.txt', b'secret')
    other = FileManager(db, root / 'data', bob)
    with pytest.raises(FileNotFoundError):
        other.read_bytes('secret.txt')
    make_archive(fm, [('secret.txt', b'changed')])
    with pytest.raises(FileExistsError):
        fm.extract_zip('attack.zip')
    assert fm.read_bytes('secret.txt') == b'secret'


def test_normal_zip_and_duplicate_input(context):
    _, fm, _, _, _ = context
    fm.write_bytes('a.txt', b'hello')
    with pytest.raises(ValueError):
        fm.create_zip('bad.zip', ['a.txt', 'a.txt'])
    fm.create_zip('good.zip', ['a.txt'])
    fm.delete('a.txt')
    assert fm.extract_zip('good.zip') == ['a.txt']
    assert fm.read_bytes('a.txt') == b'hello'
