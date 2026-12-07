# create_admin.py - (9-этап) өндірісте бірінші әкімшіні қосу (демо-аккаунттар өшірулі болғанда).
#   python -m app.create_admin --email admin@college.kz --name "Әкімші"
# Құпиясөз экраннан жасырын сұралады (командалық жолда және логта көрінбейді).
from __future__ import annotations

import argparse
import getpass
import sys

from .config import load_dotenv


def main(argv=None, password: str | None = None) -> int:
    parser = argparse.ArgumentParser(description="E-Portfolio AI: әкімші қосу")
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", default="Әкімші")
    args = parser.parse_args(argv)

    load_dotenv()
    from .database import connection, init_db
    from .errors import AppError
    from .services.admin_service import create_user

    init_db()   # дерекқор жоқ болса жасалады, ескі нұсқа көтеріледі
    if password is None:
        password = getpass.getpass("Құпиясөз (кемінде 8 таңба): ")
        if password != getpass.getpass("Қайталаңыз: "):
            print("Құпиясөздер сәйкес емес.", file=sys.stderr)
            return 1
    if len(password) < 8:
        print("Құпиясөз кемінде 8 таңба болуы керек.", file=sys.stderr)
        return 1
    try:
        with connection() as conn:
            user = create_user(conn, 0, args.name, args.email, password, "admin")
    except AppError as exc:
        print(f"Қате: {exc.detail}", file=sys.stderr)
        return 1
    print(f"Әкімші қосылды: id={user['id']}, {user['email']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
