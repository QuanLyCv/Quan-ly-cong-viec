import os
from dotenv import load_dotenv
from fastapi import Request
from supabase import create_client, Client, ClientOptions

load_dotenv()

SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip()
SUPABASE_KEY = os.getenv("SUPABASE_KEY", "").strip()

if not SUPABASE_URL or not SUPABASE_KEY:
    raise ValueError("Thiếu SUPABASE_URL hoặc SUPABASE_KEY trong file .env")


def get_anon_client() -> Client:
    return create_client(SUPABASE_URL, SUPABASE_KEY)


def get_user_client(access_token: str) -> Client:
    options = ClientOptions(
        headers={"Authorization": f"Bearer {access_token}"}
    )
    client = create_client(SUPABASE_URL, SUPABASE_KEY, options=options)
    client.postgrest.auth(access_token)
    return client


def get_auth_context(request: Request):
    """Lấy thông tin user và access_token hiện tại từ cookie hoặc middleware."""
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
