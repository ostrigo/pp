"""Создание администратора из командной строки.

Запуск: python scripts/create_admin.py
Без аргументов спрашивает логин, имя и пароль интерактивно.
"""

import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import auth, db  # noqa: E402


def ask(args) -> tuple[str, str, str]:
    """Собирает логин, имя и пароль: из аргументов или из вопросов."""
    login = args.login or input("Логин администратора: ").strip()
    name = args.name or input("Имя (например, Oleg): ").strip() or login
    password = args.password
    if not password:
        password = getpass.getpass("Пароль (не короче 8 символов): ")
        repeated = getpass.getpass("Повторите пароль: ")
        if password != repeated:
            print("Пароли не совпадают.")
            raise SystemExit(1)
    return login, name, password


def main() -> int:
    """Создаёт админа и печатает результат."""
    parser = argparse.ArgumentParser(description="Создать администратора Poodle's Plate")
    parser.add_argument("--login", help="логин")
    parser.add_argument("--name", help="отображаемое имя")
    parser.add_argument("--password", help="пароль (не короче 8 символов)")
    args = parser.parse_args()

    conn = db.connect()
    try:
        db.migrate(conn)
        login, name, password = ask(args)
        if len(login) < 3:
            print("Логин короче 3 символов.")
            return 1
        if len(password) < 8:
            print("Пароль короче 8 символов.")
            return 1
        if conn.execute("SELECT 1 FROM users WHERE login = ?", (login,)).fetchone():
            print(f"Пользователь {login!r} уже существует.")
            return 1
        user_id = auth.create_user(conn, login, name, password, "admin")
    finally:
        conn.close()
    print(f"Администратор {login!r} создан (id={user_id}). Вход: /login")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
