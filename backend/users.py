"""Manage UI accounts.

  python -m backend.users add <tên> [--admin]     (hỏi mật khẩu)
  python -m backend.users passwd <tên>
  python -m backend.users disable <tên>
  python -m backend.users list
"""

from __future__ import annotations

import argparse
import getpass
import sys

from sapo_tool.db import User, make_engine, make_session_factory
from sapo_tool.env import load_env

from .auth import hash_password


def _ask_password() -> str:
    pw = getpass.getpass("Mật khẩu: ")
    if len(pw) < 6:
        raise SystemExit("Mật khẩu cần ít nhất 6 ký tự.")
    if getpass.getpass("Nhập lại: ") != pw:
        raise SystemExit("Hai lần nhập không khớp.")
    return pw


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m backend.users")
    sub = parser.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("username")
    a.add_argument("--admin", action="store_true")
    for name in ("passwd", "disable"):
        sub.add_parser(name).add_argument("username")
    sub.add_parser("list")
    args = parser.parse_args(argv)

    Session = make_session_factory(make_engine(load_env().db_path))
    with Session() as s:
        if args.cmd == "list":
            for u in s.query(User).order_by(User.username):
                print(f"{u.username}\t{u.role}\t{'hoạt động' if u.active else 'đã khóa'}")
            return 0
        user = s.get(User, args.username)
        if args.cmd == "add":
            if user is not None:
                print("Tài khoản đã có; dùng passwd để đổi mật khẩu.", file=sys.stderr)
                return 1
            s.add(User(username=args.username, password_hash=hash_password(_ask_password()),
                       role="admin" if args.admin else "sale", active=True))  # fmt: skip
        elif user is None:
            print("Không có tài khoản này.", file=sys.stderr)
            return 1
        elif args.cmd == "passwd":
            user.password_hash = hash_password(_ask_password())
            user.active = True
        else:
            user.active = False
        s.commit()
        print("Xong.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
