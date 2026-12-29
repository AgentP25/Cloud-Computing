"""Makes the ADMIN_PASSWORD_HASH setting.

Usage: python backend/make_admin_password.py
Asks for the password twice without showing it, then prints the hash to paste into .env or SSM.
The password itself is not saved anywhere.
"""
import getpass

from werkzeug.security import generate_password_hash


def main():
    password = getpass.getpass("New admin password: ")
    if not password:
        raise SystemExit("The password cannot be empty.")
    if getpass.getpass("Type it again: ") != password:
        raise SystemExit("The two passwords are different.")
    print("\nADMIN_PASSWORD_HASH=" + generate_password_hash(password))


if __name__ == "__main__":
    main()
