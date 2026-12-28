import os
from dotenv import load_dotenv
from fastapi import Request
from supabase import create_client, Client, ClientOptions

load_dotenv()

SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip()
SUPABASE_KEY = os.getenv("SUPABASE_KEY", "").strip()
SUPABASE_SECRET_KEY = (os.getenv("SUPABASE_SECRET_KEY") or os.getenv("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "").strip().lower()
INTERNAL_EMAIL_DOMAIN = "nvh.local"

if not SUPABASE_URL or not SUPABASE_KEY:
    raise ValueError("Thiếu SUPABASE_URL hoặc SUPABASE_KEY trong file .env")


def normalize_login_identifier(identifier: str) -> str:
    raw = (identifier or "").strip().lower().replace(" ", "")
    if not raw:
        return ""
    if "@" in raw:
        return raw
    return f"{raw}@{INTERNAL_EMAIL_DOMAIN}"


def format_display_username(email: str) -> str:
    e = (email or "").strip()
    suffix = f"@{INTERNAL_EMAIL_DOMAIN}"
    if e.lower().endswith(suffix):
        return e[: -len(suffix)]
    return e


def get_anon_client() -> Client:
    return create_client(SUPABASE_URL, SUPABASE_KEY)


def get_user_client(access_token: str) -> Client:
    options = ClientOptions(
        headers={"Authorization": f"Bearer {access_token}"}
    )
    client = create_client(SUPABASE_URL, SUPABASE_KEY, options=options)
    client.postgrest.auth(access_token)
    return client


def get_admin_client() -> Client:
    if not SUPABASE_SECRET_KEY:
        raise ValueError("Chưa cấu hình SUPABASE_SECRET_KEY trong biến môi trường!")
    return create_client(SUPABASE_URL, SUPABASE_SECRET_KEY)


def is_system_admin(user, profile: dict | None = None) -> bool:
    if not user:
        return False
    email = (getattr(user, "email", "") or "").strip().lower()
    if ADMIN_EMAIL and email == ADMIN_EMAIL:
        return True
    if profile and profile.get("role") == "admin":
        return True
    return False


def get_auth_context(request: Request):
    access_token = getattr(request.state, "access_token", None) or request.cookies.get("sb_access_token")
    if not access_token:
        return None, None

    user = getattr(request.state, "user", None)
    if user:
        return user, access_token

    try:
        anon = get_anon_client()
        res = anon.auth.get_user(access_token)
        if res and res.user:
            return res.user, access_token
    except Exception:
        pass
    return None, None