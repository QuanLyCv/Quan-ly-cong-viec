import re
from fastapi import APIRouter, Request, Body
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from supabase_client import (
    get_user_client,
    get_admin_client,
    get_auth_context,
    is_system_admin,
    normalize_login_identifier,
    format_display_username,
    ADMIN_EMAIL,
)

router = APIRouter()
templates = Jinja2Templates(directory="templates")


def _check_admin(request: Request):
    user, token = get_auth_context(request)
    if not user:
        return None, None, None
    client = get_user_client(token)
    prof_res = client.table("profiles").select("*").eq("id", user.id).single().execute()
    profile = prof_res.data if prof_res.data else {"id": user.id, "email": user.email, "role": "user"}
    if not is_system_admin(user, profile):
        return user, profile, False
    return user, profile, True


@router.get("/admin", response_class=HTMLResponse)
async def admin_page(request: Request):
    user, profile, allowed = _check_admin(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    if not allowed:
        return RedirectResponse(url="/dashboard", status_code=302)

    profile["display_login"] = format_display_username(profile.get("email") or user.email or "")

    try:
        adm = get_admin_client()
    except Exception as e:
        return HTMLResponse(f"<h3>Lỗi cấu hình: {e}</h3>", status_code=500)

    profs = adm.table("profiles").select("*").order("created_at", desc=True).execute().data or []
    projects = adm.table("projects").select("id, name").order("created_at", desc=True).execute().data or []

    banned_ids = set()
    try:
        auth_users = adm.auth.admin.list_users(page=1, per_page=1000)
        users_list = getattr(auth_users, "users", auth_users) or []
        for au in users_list:
            if getattr(au, "banned_until", None):
                banned_ids.add(str(au.id))
    except Exception:
        pass

    for p in profs:
        em = (p.get("email") or "").lower()
        p["username_display"] = format_display_username(p.get("email") or "")
        p["is_root_admin"] = bool(ADMIN_EMAIL and em == ADMIN_EMAIL)
        p["is_banned"] = str(p.get("id")) in banned_ids
        p["can_create_project"] = bool(p.get("can_create_project")) or p.get("role") == "admin" or p["is_root_admin"]

    return templates.TemplateResponse(
        request=request,
        name="admin.html",
        context={
            "profile": profile,
            "is_admin": True,
            "users": profs,
            "projects": projects,
            "current_user_id": user.id,
        },
    )


@router.post("/api/admin/users/bulk")
async def bulk_create_users(request: Request, payload: dict = Body(...)):
    user, _, allowed = _check_admin(request)
    if not user or not allowed:
        return JSONResponse({"error": "Không có quyền Quản trị viên"}, status_code=403)

    lines_text = (payload.get("lines") or "").strip()
    default_pwd = (payload.get("default_password") or "123456").strip()
    if len(default_pwd) < 6:
        return JSONResponse({"error": "Mật khẩu mặc định phải từ 6 ký tự trở lên"}, status_code=400)

    target_project_id = (payload.get("project_id") or "").strip() or None
    target_project_role = payload.get("project_role", "member")
    if target_project_role not in ("admin", "member", "viewer"):
        target_project_role = "member"
    allow_create_group = bool(payload.get("can_create_project", False))

    adm = get_admin_client()
    created_count = 0
    errors = []

    for raw_line in lines_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        parts = [p.strip() for p in re.split(r"\||\t|,", line)]
        username = parts[0] if len(parts) >= 1 else ""
        full_name = parts[1] if len(parts) >= 2 and parts[1] else username
        pwd = parts[2] if len(parts) >= 3 and parts[2] else default_pwd

        if not username:
            continue
        if len(pwd) < 6:
            errors.append(f"{username}: mật khẩu dưới 6 ký tự")
            continue

        internal_email = normalize_login_identifier(username)
        try:
            res = adm.auth.admin.create_user({
                "email": internal_email,
                "password": pwd,
                "email_confirm": True,
                "user_metadata": {"full_name": full_name},
            })
            new_uid = res.user.id if res and res.user else None
            if new_uid:
                created_count += 1
                if allow_create_group:
                    adm.table("profiles").update({"can_create_project": True}).eq("id", new_uid).execute()
                if target_project_id:
                    adm.table("project_members").upsert(
                        {"project_id": target_project_id, "user_id": new_uid, "role": target_project_role},
                        on_conflict="project_id,user_id",
                    ).execute()
        except Exception as e:
            errors.append(f"{username}: {str(e)[:80]}")

    return JSONResponse({"ok": True, "created": created_count, "errors": errors})


@router.post("/api/admin/users/{target_uid}/reset-password")
async def admin_reset_password(request: Request, target_uid: str, payload: dict = Body(...)):
    user, _, allowed = _check_admin(request)
    if not user or not allowed:
        return JSONResponse({"error": "Không có quyền Quản trị viên"}, status_code=403)

    new_pwd = (payload.get("password") or "").strip()
    if len(new_pwd) < 6:
        return JSONResponse({"error": "Mật khẩu mới phải có ít nhất 6 ký tự"}, status_code=400)

    adm = get_admin_client()
    try:
        adm.auth.admin.update_user_by_id(target_uid, {"password": new_pwd})
        return JSONResponse({"ok": True})
    except Exception as e:
        return JSONResponse({"error": f"Không thể đổi mật khẩu: {str(e)}"}, status_code=400)


@router.post("/api/admin/users/{target_uid}/create-project-perm")
async def admin_toggle_create_project(request: Request, target_uid: str, payload: dict = Body(...)):
    user, _, allowed = _check_admin(request)
    if not user or not allowed:
        return JSONResponse({"error": "Không có quyền Quản trị viên"}, status_code=403)

    allow = bool(payload.get("can_create_project"))
    adm = get_admin_client()
    adm.table("profiles").update({"can_create_project": allow}).eq("id", target_uid).execute()
    return JSONResponse({"ok": True})


@router.post("/api/admin/users/{target_uid}/role")
async def admin_toggle_role(request: Request, target_uid: str, payload: dict = Body(...)):
    user, _, allowed = _check_admin(request)
    if not user or not allowed:
        return JSONResponse({"error": "Không có quyền Quản trị viên"}, status_code=403)

    new_role = payload.get("role")
    if new_role not in ("admin", "user"):
        return JSONResponse({"error": "Vai trò không hợp lệ"}, status_code=400)

    adm = get_admin_client()
    prof = adm.table("profiles").select("email").eq("id", target_uid).single().execute()
    if prof.data and ADMIN_EMAIL and (prof.data.get("email") or "").lower() == ADMIN_EMAIL:
        return JSONResponse({"error": "Không thể thay đổi quyền của Admin gốc!"}, status_code=403)

    updates = {"role": new_role}
    if new_role == "admin":
        updates["can_create_project"] = True
    adm.table("profiles").update(updates).eq("id", target_uid).execute()
    return JSONResponse({"ok": True})


@router.post("/api/admin/users/{target_uid}/ban")
async def admin_toggle_ban(request: Request, target_uid: str, payload: dict = Body(...)):
    user, _, allowed = _check_admin(request)
    if not user or not allowed:
        return JSONResponse({"error": "Không có quyền Quản trị viên"}, status_code=403)

    ban = bool(payload.get("ban"))
    adm = get_admin_client()
    prof = adm.table("profiles").select("email").eq("id", target_uid).single().execute()
    if prof.data and ADMIN_EMAIL and (prof.data.get("email") or "").lower() == ADMIN_EMAIL:
        return JSONResponse({"error": "Không thể khóa tài khoản Admin gốc!"}, status_code=403)
    if target_uid == user.id:
        return JSONResponse({"error": "Không thể tự khóa chính mình!"}, status_code=400)

    adm.auth.admin.update_user_by_id(target_uid, {"ban_duration": "876000h" if ban else "none"})
    return JSONResponse({"ok": True})


@router.delete("/api/admin/users/{target_uid}")
async def admin_delete_user(request: Request, target_uid: str):
    user, _, allowed = _check_admin(request)
    if not user or not allowed:
        return JSONResponse({"error": "Không có quyền Quản trị viên"}, status_code=403)

    adm = get_admin_client()
    prof = adm.table("profiles").select("email").eq("id", target_uid).single().execute()
    if prof.data and ADMIN_EMAIL and (prof.data.get("email") or "").lower() == ADMIN_EMAIL:
        return JSONResponse({"error": "Không thể xóa Admin gốc!"}, status_code=403)
    if target_uid == user.id:
        return JSONResponse({"error": "Không thể tự xóa chính mình!"}, status_code=400)

    adm.auth.admin.delete_user(target_uid)
    return JSONResponse({"ok": True})