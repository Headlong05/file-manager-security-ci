import getpass
import json
import sqlite3
import zipfile
from pathlib import Path
from xml.etree import ElementTree  # nosec B405  # used only for ParseError

from database import Database
from manager import FileManager, disks


BASE = Path(__file__).resolve().parent


def multiline() -> str:
    print("Введите содержимое. Отдельная строка с точкой завершает ввод:")
    lines = []
    while (line := input()) != ".":
        lines.append(line)
    return "\n".join(lines)


def file_menu(db: Database, user_id: int) -> None:
    files = FileManager(db, BASE / "data", user_id)
    actions = {
        "1": "Диски", "2": "Мои файлы", "3": "Записать текст",
        "4": "Прочитать текст", "5": "Удалить файл", "6": "Сохранить JSON",
        "7": "Прочитать JSON", "8": "Сохранить XML", "9": "Прочитать XML",
        "10": "Создать ZIP", "11": "Распаковать ZIP", "12": "Журнал действий",
        "0": "Выйти из аккаунта",
    }
    while True:
        print("\n" + " | ".join(f"{key}: {value}" for key, value in actions.items()))
        choice = input("> ").strip()
        if choice == "0":
            db.log(user_id, "logout")
            return
        try:
            if choice == "1":
                db.log(user_id, "list_disks")
                for name, total, used, free, filesystem in disks():
                    print(f"{name} ({filesystem})  всего {total:,} Б  "
                          f"занято {used:,} Б  свободно {free:,} Б")
            elif choice == "2":
                for row in db.list_files(user_id):
                    print(f"{row['name']} | {row['size']} Б | {row['created_at']}")
            elif choice == "3":
                files.write_bytes(input("Имя файла: ").strip(), multiline().encode("utf-8"))
                print("Сохранено.")
            elif choice == "4":
                print(files.read_bytes(input("Имя файла: ").strip()).decode("utf-8"))
            elif choice == "5":
                files.delete(input("Имя файла: ").strip())
                print("Удалено.")
            elif choice == "6":
                files.save_json(input("Имя .json: ").strip(), multiline())
                print("JSON сохранен.")
            elif choice == "7":
                data = files.load_json(input("Имя .json: ").strip())
                print(json.dumps(data, ensure_ascii=False, indent=2))
            elif choice == "8":
                files.save_xml(input("Имя .xml: ").strip(), multiline())
                print("XML сохранен.")
            elif choice == "9":
                print(files.load_xml(input("Имя .xml: ").strip()))
            elif choice == "10":
                name = input("Имя нового .zip: ").strip()
                names = [part.strip() for part in input("Имена файлов через запятую: ").split(",")]
                files.create_zip(name, names)
                print("Архив создан.")
            elif choice == "11":
                names = files.extract_zip(input("Имя .zip: ").strip())
                print("Извлечены:", ", ".join(names))
            elif choice == "12":
                for row in db.list_operations(user_id):
                    print(f"{row['timestamp']} | {row['operation_type']} | {row['details']}")
            else:
                print("Нет такого пункта.")
        except (ValueError, OSError, sqlite3.Error, UnicodeError,
                json.JSONDecodeError, ElementTree.ParseError, zipfile.BadZipFile) as error:
            print(f"Ошибка: {error}")


def main() -> None:
    db = Database(BASE / "manager.sqlite3")
    try:
        while True:
            print("\n1: Регистрация | 2: Вход | 0: Выход")
            choice = input("> ").strip()
            if choice == "0":
                return
            if choice not in {"1", "2"}:
                print("Нет такого пункта.")
                continue
            username = input("Логин: ").strip()
            password = getpass.getpass("Пароль: ")
            try:
                if choice == "1":
                    db.register(username, password)
                    print("Пользователь создан. Теперь войдите.")
                else:
                    user_id = db.authenticate(username, password)
                    if user_id is None:
                        print("Неверный логин или пароль.")
                    else:
                        file_menu(db, user_id)
            except (ValueError, sqlite3.IntegrityError) as error:
                print(f"Ошибка: {error}")
    except (KeyboardInterrupt, EOFError):
        print("\nРабота завершена.")
    finally:
        db.close()


if __name__ == "__main__":
    main()


