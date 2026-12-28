import time
import httpx
from fastapi import APIRouter, Request, Form, UploadFile, File, Body
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from supabase_client import (
    get_anon_client,
    get_user_client,
    get_auth_context,
    normalize_login_identifier,
    SUPABASE_URL,
    SUPABASE_KEY,
)

router = APIRouter()
templates = Jinja2Templates(directory="templates")


@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, msg: str = "", error: str = ""):
    user, _ = get_auth_context(request)
    if user:
        return RedirectResponse(url="/dashboard", status_code=302)
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={"msg": msg, "error": error},
    )


@router.post("/auth/login")
async def login_submit(request: Request, username: str = Form(...), password: str = Form(...)):
    login_email = normalize_login_identifier(username)
    if not login_email:
        return RedirectResponse(url="/login?error=Vui+long+nhap+ten+dang+nhap", status_code=302)
    try:
        anon = get_anon_client()
        res = anon.auth.sign_in_with_password({"email": login_email, "password": password})
        if not res.session:
            return RedirectResponse(url="/login?error=Sai+ten+dang+nhap+hoac+mat+khau", status_code=302)

        response = RedirectResponse(url="/dashboard", status_code=302)
        response.set_cookie("sb_access_token", res.session.access_token, httponly=True, samesite="lax", max_age=60 * 60 * 24 * 7)
        response.set_cookie("sb_refresh_token", res.session.refresh_token, httponly=True, samesite="lax", max_age=60 * 60 * 24 * 30)
        return response
    except Exception as e:
        err_txt = str(e)
        if "banned" in err_txt.lower():
            return RedirectResponse(url="/login?error=Tai+khoan+cua+ban+da+bi+khoa.+Lien+he+Quan+tri+vien!", status_code=302)
        return RedirectResponse(url="/login?error=Sai+ten+dang+nhap+hoac+mat+khau", status_code=302)


@router.post("/auth/register")
async def register_disabled():
    return RedirectResponse(
        url="/login?error=He+thong+da+tat+dang+ky+tu+do.+Vui+long+lien+he+Quan+tri+vien+de+duoc+cap+tai+khoan!",
        status_code=302,
    )


@router.get("/logout")
async def logout():
    response = RedirectResponse(url="/login", status_code=302)
    response.delete_cookie("sb_access_token")
    response.delete_cookie("sb_refresh_token")
    return response


@router.post("/api/profile")
async def update_profile(
    request: Request,
    full_name: str = Form(...),
    avatar: UploadFile | None = File(default=None),
):
    user, token = get_auth_context(request)
    if not user:
        return JSONResponse({"error": "Chưa đăng nhập"}, status_code=401)

    client = get_user_client(token)
    update_data = {"full_name": full_name.strip()}

    if avatar and avatar.filename:
        content = await avatar.read()
        if content:
            ext = avatar.filename.split(".")[-1].lower()
            path = f"{user.id}/avatar_{int(time.time())}.{ext}"
            client.storage.from_("avatars").upload(
                path=path,
                file=content,
                file_options={"content-type": avatar.content_type or "image/png", "upsert": "true"},
            )
            public_url = client.storage.from_("avatars").get_public_url(path)
            update_data["avatar_url"] = public_url

    res = client.table("profiles").update(update_data).eq("id", user.id).execute()
    return JSONResponse({"ok": True, "profile": res.data[0] if res.data else update_data})


@router.post("/api/change-password")
async def change_own_password(request: Request, payload: dict = Body(...)):
    user, token = get_auth_context(request)
    if not user:
        return JSONResponse({"error": "Chưa đăng nhập"}, status_code=401)

    new_password = (payload.get("new_password") or "").strip()
    if len(new_password) < 6:
        return JSONResponse({"error": "Mật khẩu mới phải có ít nhất 6 ký tự"}, status_code=400)

    try:
        async with httpx.AsyncClient() as http:
            r = await http.put(
                f"{SUPABASE_URL}/auth/v1/user",
                headers={
                    "apikey": SUPABASE_KEY,
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                },
                json={"password": new_password},
                timeout=15.0,
            )
        if r.status_code in (200, 201):
            return JSONResponse({"ok": True})
        return JSONResponse({"error": f"Không thể đổi mật khẩu: {r.text[:120]}"}, status_code=400)
    except Exception as e:
        return JSONResponse({"error": f"Lỗi đổi mật khẩu: {str(e)}"}, status_code=400)