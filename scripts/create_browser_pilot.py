"""Create a two-hour pilot account as the existing application OS user."""
import getpass
import sys
from uuid import uuid4

from werkzeug.security import generate_password_hash

from account_services import normalize_email
from app import db


def main():
    email = normalize_email(sys.argv[1]) if len(sys.argv) == 2 else None
    if not email:
        raise SystemExit("Usage: create_browser_pilot.py <email>")
    password = getpass.getpass("Parolă pilot: ")
    if not 12 <= len(password) <= 128:
        raise SystemExit("Parola trebuie să aibă între 12 și 128 de caractere")
    with db() as conn:
        row = conn.execute("""INSERT INTO accounts(username,password,email,email_verified_at) VALUES (%s,%s,%s,now())
            ON CONFLICT DO NOTHING RETURNING id""",
            ("email-" + uuid4().hex, generate_password_hash(password), email)).fetchone()
        if not row:
            raise SystemExit("Contul există deja")
        conn.execute("""INSERT INTO ledger(account_id,delta,kind,reason,request_id)
            VALUES (%s,7200,'CREDIT','Pilot Browser Gaming',%s)""", (row["id"], uuid4()))


if __name__ == "__main__":
    main()
