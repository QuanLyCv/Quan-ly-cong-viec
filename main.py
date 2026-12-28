from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from supabase_client import get_anon_client, get_auth_context
from routers import auth, projects, tasks

app = FastAPI(title="Quản Lý Công Việc")

# Gắn thư mục static (JS, PWA, icon)
app.mount("/static", StaticFiles(directory="static"), name="static")


@app.middleware("http")
async def refresh_supabase_session(request: Request, call_next):
    """Tự động làm mới token đăng nhập nếu access_token hết hạn (1 giờ)."""
    access_token = request.cookies.get("sb_access_token")
    refresh_token = request.cookies.get("sb_refresh_token")
    new_session = None

    if access_token:
        try:
            anon = get_anon_client()
            res = anon.auth.get_user(access_token)
            if res and res.user:
                request.state.user = res.user
                request.state.access_token = access_token
        except Exception:
            if refresh_token:
                try:
                    anon = get_anon_client()
                    refreshed = anon.auth.refresh_session(refresh_token)
                    if refreshed and refreshed.session and refreshed.user:
                        new_session = refreshed.session
                        request.state.user = refreshed.user
                        request.state.access_token = new_session.access_token
                except Exception:
                    pass

    response = await call_next(request)

    if new_session:
        response.set_cookie("sb_access_token", new_session.access_token, httponly=True, samesite="lax", max_age=60 * 60 * 24 * 7)
        response.set_cookie("sb_refresh_token", new_session.refresh_token, httponly=True, samesite="lax", max_age=60 * 60 * 24 * 30)

    return response


@app.get("/sw.js")
async def service_worker():
    """Phục vụ Service Worker ở thư mục gốc để PWA hoạt động toàn trang."""
    return FileResponse("static/sw.js", media_type="application/javascript")


@app.get("/")
async def home(request: Request):
    user, _ = get_auth_context(request)
    if user:
        return RedirectResponse(url="/dashboard", status_code=302)
    return RedirectResponse(url="/login", status_code=302)


app.include_router(auth.router)
app.include_router(projects.router)
app.include_router(tasks.router)
