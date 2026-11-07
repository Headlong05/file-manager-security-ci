import json
import os
import shutil
import stat
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET  # nosec B405  # parse_xml rejects DTD and entities

from database import Database


MAX_TEXT = 1 * 1024 * 1024
MAX_ARCHIVE = 20 * 1024 * 1024
MAX_MEMBERS = 100


def safe_name(name: str) -> str:
    if (not name or len(name) > 100 or name in {".", ".."}
            or any(c in name for c in '/\\:<>|?*\0')
            or any(ord(c) < 32 for c in name)
            or name.endswith((" ", "."))
            or Path(name).is_reserved()):
        raise ValueError("Допустимо только безопасное имя файла без пути (до 100 символов).")
    return name


def parse_xml(data: bytes) -> ET.Element:
    if len(data) > MAX_TEXT:
        raise ValueError("XML превышает 1 МиБ.")
    text = data.decode("utf-8")
    upper = text.upper()
    if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        raise ValueError("DTD и XML-сущности запрещены.")
    return ET.fromstring(text)  # nosec B314  # size and DTD/entity checks above


class FileManager:
    def __init__(self, database: Database, root: Path, user_id: int):
        self.db = database
        self.user_id = user_id
        self.folder = root / str(user_id)
        self.folder.mkdir(parents=True, exist_ok=True)
        if self.folder.is_symlink():
            raise ValueError("Каталог пользователя не должен быть ссылкой.")

    def _path(self, name: str) -> Path:
        path = self.folder / safe_name(name)
        if path.is_symlink():
            raise ValueError("Символические ссылки запрещены.")
        return path

    def _owned_path(self, name: str) -> tuple[Path, int]:
        path = self._path(name)
        row = self.db.active_file(self.user_id, name)
        if row is None or not path.is_file():
            raise FileNotFoundError("Файл не найден в вашем каталоге.")
        return path, row["id"]

    def _record(self, name: str, size: int, action: str) -> None:
        row = self.db.active_file(self.user_id, name)
        with self.db.connection:
            if row is None:
                cursor = self.db.connection.execute(
                    "INSERT INTO files(name, size, location, owner_id) VALUES (?, ?, ?, ?)",
                    (name, size, str(self._path(name)), self.user_id),
                )
                file_id = cursor.lastrowid
            else:
                file_id = row["id"]
                self.db.connection.execute(
                    "UPDATE files SET size = ? WHERE id = ?", (size, file_id)
                )
            self.db.connection.execute(
                "INSERT INTO operations(operation_type, file_id, user_id, details) "
                "VALUES (?, ?, ?, ?)", (action, file_id, self.user_id, name)
            )

    def write_bytes(self, name: str, data: bytes) -> None:
        if len(data) > MAX_TEXT:
            raise ValueError("Файл превышает 1 МиБ.")
        path = self._path(name)
        row = self.db.active_file(self.user_id, name)
        if path.exists() and row is None:
            raise FileExistsError("На диске уже есть файл с таким именем.")
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.folder, delete=False) as temp:
                temp_path = Path(temp.name)
                temp.write(data)
            os.replace(temp_path, path)
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
        self._record(name, len(data), "modify" if row else "create")

    def read_bytes(self, name: str) -> bytes:
        path, file_id = self._owned_path(name)
        with path.open("rb") as source:
            data = source.read(MAX_TEXT + 1)
        if len(data) > MAX_TEXT:
            raise ValueError("Файл превышает 1 МиБ.")
        self.db.log(self.user_id, "read", file_id, name)
        return data

    def delete(self, name: str) -> None:
        path, file_id = self._owned_path(name)
        path.unlink()
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE files SET deleted_at = CURRENT_TIMESTAMP WHERE id = ?", (file_id,)
            )
            self.db.connection.execute(
                "INSERT INTO operations(operation_type, file_id, user_id, details) "
                "VALUES (?, ?, ?, ?)", ("delete", file_id, self.user_id, name)
            )

    def save_json(self, name: str, text: str) -> None:
        if not name.lower().endswith(".json"):
            raise ValueError("Имя JSON-файла должно оканчиваться на .json.")
        data = json.loads(text)  # только JSON, без опасной десериализации Python-объектов
        encoded = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        self.write_bytes(name, encoded)

    def load_json(self, name: str):
        return json.loads(self.read_bytes(name).decode("utf-8"))

    def save_xml(self, name: str, text: str) -> None:
        if not name.lower().endswith(".xml"):
            raise ValueError("Имя XML-файла должно оканчиваться на .xml.")
        root = parse_xml(text.encode("utf-8"))
        encoded = ET.tostring(root, encoding="utf-8", xml_declaration=True)
        self.write_bytes(name, encoded)

    def load_xml(self, name: str) -> str:
        root = parse_xml(self.read_bytes(name))
        return ET.tostring(root, encoding="unicode")

    def create_zip(self, archive_name: str, names: list[str]) -> None:
        if not archive_name.lower().endswith(".zip"):
            raise ValueError("Имя архива должно оканчиваться на .zip.")
        archive = self._path(archive_name)
        if archive.exists() or self.db.active_file(self.user_id, archive_name):
            raise FileExistsError("Архив с таким именем уже существует.")
        if not names or len(names) > MAX_MEMBERS or len(set(names)) != len(names):
            raise ValueError("Нужно от 1 до 100 разных файлов.")
        paths = [self._owned_path(name)[0] for name in names]
        if sum(path.stat().st_size for path in paths) > MAX_ARCHIVE:
            raise ValueError("Суммарный размер файлов превышает 20 МиБ.")
        with tempfile.NamedTemporaryFile(dir=self.folder, suffix=".zip", delete=False) as temp:
            temp_path = Path(temp.name)
        try:
            with zipfile.ZipFile(temp_path, "w", compression=zipfile.ZIP_DEFLATED) as target:
                for path in paths:
                    target.write(path, arcname=path.name)
            os.replace(temp_path, archive)
            self._record(archive_name, archive.stat().st_size, "archive_create")
        finally:
            temp_path.unlink(missing_ok=True)

    def extract_zip(self, archive_name: str) -> list[str]:
        archive, archive_id = self._owned_path(archive_name)
        names: list[str] = []
        seen_names: set[str] = set()
        with zipfile.ZipFile(archive) as source:
            entries = source.infolist()
            if not entries or len(entries) > MAX_MEMBERS:
                raise ValueError("В архиве должно быть от 1 до 100 файлов.")
            for entry in entries:
                name = safe_name(entry.filename)
                kind = stat.S_IFMT(entry.external_attr >> 16)
                normalized = os.path.normcase(name)
                if entry.is_dir() or kind == stat.S_IFLNK or normalized in seen_names:
                    raise ValueError("В архиве есть каталог, ссылка или повтор имени.")
                if self._path(name).exists() or self.db.active_file(self.user_id, name):
                    raise FileExistsError(f"Файл {name} уже существует.")
                names.append(name)
                seen_names.add(normalized)
            if sum(entry.file_size for entry in entries) > MAX_ARCHIVE:
                raise ValueError("Распакованный архив превышает 20 МиБ.")
            total = 0
            with tempfile.TemporaryDirectory(dir=self.folder) as temporary:
                staged = Path(temporary)
                for entry in entries:
                    with source.open(entry) as src, (staged / entry.filename).open("wb") as dst:
                        while chunk := src.read(64 * 1024):
                            total += len(chunk)
                            if total > MAX_ARCHIVE:
                                raise ValueError("Превышен лимит распаковки 20 МиБ.")
                            dst.write(chunk)
                for name in names:
                    os.replace(staged / name, self._path(name))
                    self._record(name, self._path(name).stat().st_size, "extract_create")
        self.db.log(self.user_id, "archive_extract", archive_id, archive_name)
        return names


def disks() -> list[tuple[str, int, int, int, str]]:
    if os.name == "nt":
        import ctypes
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        roots = [f"{chr(65 + i)}:\\" for i in range(26) if mask & (1 << i)]
    else:
        roots = ["/"]
    result = []
    for root in roots:
        try:
            usage = shutil.disk_usage(root)
            filesystem = "не определена"
            if os.name == "nt":
                buffer = ctypes.create_unicode_buffer(256)
                if ctypes.windll.kernel32.GetVolumeInformationW(
                    root, None, 0, None, None, None, buffer, len(buffer)
                ):
                    filesystem = buffer.value
            result.append((root, usage.total, usage.used, usage.free, filesystem))
        except OSError:
            continue
    return result



