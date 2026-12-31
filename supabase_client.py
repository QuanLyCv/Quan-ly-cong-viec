import os
import json
from dotenv import load_dotenv
from fastapi import Request
from supabase import create_client, Client, ClientOptions

try:
    from pywebpush import webpush, WebPushException
except ImportError:
    webpush = None
    WebPushException = Exception

load_dotenv()

SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip()
SUPABASE_KEY = os.getenv("SUPABASE_KEY", "").strip()
SUPABASE_SECRET_KEY = (os.getenv("SUPABASE_SECRET_KEY") or os.getenv("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "").strip().lower()
VAPID_PUBLIC_KEY = os.getenv("VAPID_PUBLIC_KEY", "").strip()
VAPID_PRIVATE_KEY = os.getenv("VAPID_PRIVATE_KEY", "").strip()
CRON_SECRET = os.getenv("CRON_SECRET", "nvh2026").strip()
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


def send_push_to_users(user_ids: list[str], title: str, body: str, url: str = "/dashboard", badge: int = 1):
    if not webpush:
        return 0, "Server chưa cài thư viện pywebpush (hãy kiểm tra lại file requirements.txt trên GitHub)!"
    if not VAPID_PRIVATE_KEY:
        return 0, "Thiếu VAPID_PRIVATE_KEY trên Render!"
    if not SUPABASE_SECRET_KEY:
        return 0, "Thiếu SUPABASE_SECRET_KEY trên Render!"

    clean_ids = list({uid for uid in user_ids if uid})
    if not clean_ids:
        return 0, "Không có người nhận"

    try:
        adm = get_admin_client()
        subs = adm.table("push_subscriptions").select("*").in_("user_id", clean_ids).execute().data or []
    except Exception as e:
        return 0, f"Lỗi đọc bảng push_subscriptions: {str(e)}"

    if not subs:
        return 0, "Thiết bị chưa đăng ký nhận thông báo!"

    payload = json.dumps({"title": title, "body": body, "url": url, "badge": badge}, ensure_ascii=False)
    claims = {"sub": f"mailto:{ADMIN_EMAIL or 'admin@nvh.local'}"}
    sent_count = 0
    last_err = ""

    for s in subs:
        try:
            webpush(
                subscription_info={
                    "endpoint": s["endpoint"],
                    "keys": {"p256dh": s["p256dh"], "auth": s["auth"]},
                },
                data=payload,
                vapid_private_key=VAPID_PRIVATE_KEY,
                vapid_claims=claims,
            )
            sent_count += 1
        except WebPushException as ex:
            status_code = getattr(getattr(ex, "response", None), "status_code", None)
            last_err = str(ex)
            if status_code in (404, 410):
                try:
                    adm.table("push_subscriptions").delete().eq("endpoint", s["endpoint"]).execute()
                except Exception:
                    pass
        except Exception as ex:
            last_err = str(ex)

    return sent_count, last_err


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