# Creates or updates the admin and viewer users. Passwords are typed, never stored in code or git.

import getpass
import sys

from snopout.api.auth import hash_password
from snopout.config import get_db_path
from snopout.db.schema import get_connection, init_db

UPSERT = (
    "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?) "
    "ON CONFLICT (username) DO UPDATE SET password_hash = excluded.password_hash, role = excluded.role"
)

if __name__ == "__main__":
    conn = get_connection(get_db_path())
    init_db(conn)
    for username, role in (("admin", "admin"), ("viewer", "viewer")):
        password = getpass.getpass(f"password for {username} (min 10 chars): ")
        if len(password) < 10:
            sys.exit("password too short")
        with conn:
            conn.execute(UPSERT, (username, hash_password(password), role))
        print("saved", username, role)