import time
from fastapi import APIRouter, Request, Form, UploadFile, File
from fastapi.responses import RedirectResponse, JSONResponse, HTMLResponse
from fastapi.templating import Jinja2Templates
from supabase_client import get_anon_client, get_user_client, get_auth_context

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
async def login_submit(request: Request, email: str = Form(...), password: str = Form(...)):
    try:
        anon = get_anon_client()
        res = anon.auth.sign_in_with_password({"email": email.strip(), "password": password})
        if not res.session:
            return RedirectResponse(url="/login?error=Sai+email+hoac+mat+khau", status_code=302)

        response = RedirectResponse(url="/dashboard", status_code=302)
        response.set_cookie("sb_access_token", res.session.access_token, httponly=True, samesite="lax", max_age=60 * 60 * 24 * 7)
        response.set_cookie("sb_refresh_token", res.session.refresh_token, httponly=True, samesite="lax", max_age=60 * 60 * 24 * 30)
        return response
    except Exception as e:
        return RedirectResponse(url=f"/login?error=Dang+nhap+that+bai:+{str(e)[:80]}", status_code=302)


@router.post("/auth/register")
async def register_submit(
    request: Request,
    full_name: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
):
    try:
        anon = get_anon_client()
        res = anon.auth.sign_up({
            "email": email.strip(),
            "password": password,
            "options": {"data": {"full_name": full_name.strip()}}
        })
        if res.session:
            response = RedirectResponse(url="/dashboard", status_code=302)
            response.set_cookie("sb_access_token", res.session.access_token, httponly=True, samesite="lax", max_age=60 * 60 * 24 * 7)
            response.set_cookie("sb_refresh_token", res.session.refresh_token, httponly=True, samesite="lax", max_age=60 * 60 * 24 * 30)
            return response
        return RedirectResponse(
            url="/login?msg=Dang+ky+thanh+cong!+Hay+xac+nhan+email+(hoac+tat+Confirm+Email+tren+Supabase)+roi+dang+nhap.",
            status_code=302,
        )
    except Exception as e:
        return RedirectResponse(url=f"/login?error=Dang+ky+that+bai:+{str(e)[:80]}", status_code=302)


@router.post("/auth/forgot-password")
async def forgot_password(email: str = Form(...)):
    try:
        anon = get_anon_client()
        anon.auth.reset_password_for_email(email.strip())
        return RedirectResponse(url="/login?msg=Da+gui+email+khoi+phuc+mat+khau+(neu+email+ton+tai).", status_code=302)
    except Exception as e:
        return RedirectResponse(url=f"/login?error={str(e)[:80]}", status_code=302)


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