# Сценарии демонстрации

Запуск из папки проекта:

```powershell
.\.venv\Scripts\python.exe main.py
```

Сначала видны регистрация и вход, после входа — пункты 1–12. Для ввода текста,
JSON и XML нужна **отдельная строка `.` в конце**. Если примеры файлов уже есть,
возьмите другие имена: распаковка специально не перезаписывает файлы.

## 1. Пользователь, диски, журнал

1. В главном меню выберите `1`, зарегистрируйте `student_demo` с паролем длиной
   от 8 символов. Выберите `2` и войдите.
2. В меню файлов выберите `1`: появятся диски, тип файловой системы и общий,
   занятый и свободный объем в байтах.
3. Выберите `2`: список файлов нового пользователя пуст. Выберите `12`:
   увидите события регистрации, входа и просмотра.

**Методы:** `main.py:main` вызывает `Database.register` и `authenticate`.
В `security.py` функции `hash_password` и `verify_password` используют
`hashlib.pbkdf2_hmac`, `os.urandom` и `hmac.compare_digest`. Пункты 1, 2, 12
в `main.py:file_menu` вызывают `manager.disks`, `Database.list_files` и
`Database.list_operations`. `Database.log` записывает действия в SQLite.

## 2. Текст: создание, чтение, изменение, удаление

1. Пункт `3`, имя `note.txt`, содержимое `Первая версия`, затем строка `.`.
2. Пункт `4`, имя `note.txt`: увидите текст.
3. Повторите пункт `3` с тем же именем и текстом `Вторая версия` (затем `.`).
   Пункт `4` покажет новое содержимое, пункт `2` — актуальный размер.
4. Пункт `5`, имя `note.txt`: файл исчезнет из списка. Повторное чтение сообщит,
   что файл не найден. Пункт `12` покажет `create`, `read`, `modify`, `delete`.

**Методы:** `FileManager.write_bytes`, `read_bytes`, `delete` в `manager.py`.
Запись идет через `tempfile.NamedTemporaryFile` и `os.replace`, чтение — через
`Path.open("rb")`, удаление — через `Path.unlink`. `FileManager._record`
обновляет таблицу `files` и журнал `operations`. `with` закрывает файловый поток.

## 3. JSON

1. Пункт `6`, имя `config.json`. Введите строку
   `{"course": "БПО", "year": 4, "active": true}`, затем отдельную строку `.`.
2. Пункт `7`, имя `config.json`: получите те же данные с отступами.
3. Пункт `6`, имя `broken.json`, содержимое `{wrong json}` и `.`: появится
   ошибка формата, файл не будет создан.

**Методы:** `FileManager.save_json` проверяет ввод через `json.loads` и
сохраняет через `json.dumps`; `load_json` читает и разбирает его тем же
`json.loads`. Оба используют общие методы работы с файлами. Произвольные
Python-объекты не десериализуются.

## 4. XML

1. Пункт `8`, имя `items.xml`. Введите
   `<items><item id="1">Книга</item></items>`, затем `.`.
2. Пункт `9`, имя `items.xml`: увидите XML.
3. Для проверки защиты попробуйте пункт `8`, имя `unsafe.xml`, содержимое
   `<!DOCTYPE x [<!ENTITY e "test">]><x>&e;</x>` и `.`. Получите отказ.

**Методы:** `FileManager.save_xml`, `load_xml`, `parse_xml` в `manager.py`.
Используются `ElementTree.fromstring` и `ElementTree.tostring`. `parse_xml`
проверяет размер и запрещает DTD/объявления сущностей.

## 5. ZIP: создание и извлечение

1. Пункт `3`: создайте `archive_note.txt` с коротким текстом и строкой `.`.
   `config.json` и `items.xml` уже созданы выше.
2. Пункт `10`: имя `demo.zip`, список имен
   `archive_note.txt, config.json, items.xml`. Пункт `2` покажет архив.
3. Пунктом `5` удалите **три исходных файла**, оставив `demo.zip`.
4. Пункт `11`, имя `demo.zip`: файлы восстановятся. Проверьте пунктами `2`,
   `4`, `7`, `9` и `12`. Повторная распаковка откажется перезаписать файлы.

**Методы:** `FileManager.create_zip` использует `zipfile.ZipFile` с
`ZIP_DEFLATED` и `ZipFile.write`. `extract_zip` проверяет имена, количество и
размеры, читает через `ZipFile.open` кусками по 64 КиБ и ограничивает реально
прочитанные данные 20 МиБ. Временные файлы находятся в
`tempfile.TemporaryDirectory`. `safe_name` запрещает пути вроде `../file.txt`.

## 6. Второй пользователь и неверные данные

1. Пункт `0`: выйдите из аккаунта. Зарегистрируйте `second_demo`, войдите.
   Пункт `2` не покажет файлы первого пользователя; попытка прочитать
   `demo.zip` через пункт `4` сообщит, что файл не найден.
2. Пункт `3`, имя `../outside.txt`: сохранение будет отвергнуто.
3. Выйдите и попробуйте войти с неверным паролем. Вход не произойдет, а
   `login_failed` сохранится в таблице `operations`.

**Методы:** `FileManager._path` вызывает `safe_name` и отвергает ссылки;
`FileManager._owned_path` и `Database.active_file` проверяют `owner_id`.
В `database.py` значения SQL передаются отдельно от запроса через `?`.

## Карта методов

| Функция | Код проекта | Средство Python |
| --- | --- | --- |
| Диски | `manager.disks` | `GetLogicalDrives`, `GetVolumeInformationW` на Windows; `shutil.disk_usage` |
| Регистрация и вход | `Database.register`, `authenticate` | `pbkdf2_hmac`, `os.urandom`, `compare_digest`, `sqlite3` |
| Текст | `write_bytes`, `read_bytes`, `delete` | `NamedTemporaryFile`, `os.replace`, `Path.open`, `Path.unlink` |
| JSON | `save_json`, `load_json` | `json.loads`, `json.dumps` |
| XML | `save_xml`, `load_xml`, `parse_xml` | `ElementTree.fromstring`, `tostring` |
| ZIP | `create_zip`, `extract_zip` | `ZipFile.write`, `ZipFile.open` |
| Учет и журнал | `_record`, `Database.log` | `sqlite3.execute`, `with connection` |

**О потоках и скорости:** `Path.open` и `ZipFile.open` работают с потоками
ввода-вывода; отдельные потоки выполнения (threads) здесь не запускаются.
Команды выполняются последовательно. DEFLATE использует процессор для сжатия,
чтение/запись зависит и от скорости диска. PBKDF2 намеренно тратит время
процессора при входе, чтобы замедлить подбор пароля.
