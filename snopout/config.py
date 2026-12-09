import os

from dotenv import load_dotenv

load_dotenv()  


def get_github_token() -> str | None:
    token = os.getenv("GITHUB_TOKEN", "").strip()
    return token or None

def get_db_path() -> str:
    return os.getenv("SNOPOUT_DB", "snopout.db")

def get_jwt_secret() -> str:
    # Fail fast: a missing or weak secret makes every token forgeable.
    secret = os.getenv("JWT_SECRET", "").strip()
    if len(secret) < 32:
        raise RuntimeError("JWT_SECRET must be set to at least 32 characters")
    return secret


def get_jwt_expire_minutes() -> int:
    return int(os.getenv("JWT_EXPIRE_MINUTES", "30"))