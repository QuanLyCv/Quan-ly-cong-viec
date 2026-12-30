import re
import secrets
from datetime import datetime, timezone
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
    SUPABASE_URL,
    SUPABASE_KEY,
)

router = APIRouter()
templates = Jinja2Templates(directory="templates")


def _compute_deadline_meta(due_raw: str | None, status: str, now: datetime):
    if not due_raw or status == "done":
        return False, False, None
    try:
        due_dt = datetime.fromisoformat(due_raw.replace("Z", "+00:00"))
        days_left = (due_dt.date() - now.date()).days
        is_overdue = due_dt < now and days_left < 0
        is_due_soon = (not is_overdue) and (0 <= days_left <= 2)
        return is_overdue, is_due_soon, days_left
    except Exception:
        return False, False, None


@router.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request):
    user, token = get_auth_context(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)

    client = get_user_client(token)

    prof_res = client.table("profiles").select("*").eq("id", user.id).single().execute()
    profile = prof_res.data if prof_res.data else {"id": user.id, "full_name": user.email, "email": user.email}
    profile["display_login"] = format_display_username(profile.get("email") or user.email or "")

    if ADMIN_EMAIL and (user.email or "").strip().lower() == ADMIN_EMAIL:
        if profile.get("role") != "admin" or not profile.get("can_create_project"):
            try:
                get_admin_client().table("profiles").update(
                    {"role": "admin", "can_create_project": True}
                ).eq("id", user.id).execute()
                profile["role"] = "admin"
                profile["can_create_project"] = True
            except Exception:
                pass

    admin_flag = is_system_admin(user, profile)
    can_create_group = admin_flag or bool(profile.get("can_create_project"))

    proj_res = client.table("projects").select("*").order("created_at", desc=True).execute()
    projects_list = proj_res.data or []

    tasks_res = (
        client.table("tasks")
        .select("*, projects(name)")
        .order("due_date", desc=False)
        .execute()
    )
    all_tasks = tasks_res.data or []

    now = datetime.now(timezone.utc)
    status_counts = {"todo": 0, "in_progress": 0, "review": 0, "done": 0}
    overdue_count = 0
    urgent_list = []
    project_stats = {p["id"]: {"total": 0, "done": 0} for p in projects_list}

    for t in all_tasks:
        st = t.get("status", "todo")
        if st in status_counts:
            status_counts[st] += 1

        pid = t.get("project_id")
        if pid in project_stats:
            project_stats[pid]["total"] += 1
            if st == "done":
                project_stats[pid]["done"] += 1

        is_overdue, is_due_soon, days_left = _compute_deadline_meta(t.get("due_date"), st, now)
        t["is_overdue"] = is_overdue
        t["is_due_soon"] = is_due_soon
        t["days_left"] = days_left

        if is_overdue:
            overdue_count += 1

        if st != "done":
            is_mine = (t.get("assignee_id") == user.id) or (t.get("assignee_id") is None)
            if is_mine or is_overdue or is_due_soon or t.get("priority") == "urgent":
                rank = 3
                if is_overdue:
                    rank = 0
                elif t.get("priority") == "urgent":
                    rank = 1
                elif is_due_soon:
                    rank = 2
                elif t.get("priority") == "high":
                    rank = 2.5
                t["_sort_key"] = (rank, t.get("due_date") or "9999-12-31")
                urgent_list.append(t)

    urgent_list.sort(key=lambda x: x["_sort_key"])

    for p in projects_list:
        st = project_stats.get(p["id"], {"total": 0, "done": 0})
        p["total_tasks"] = st["total"]
        p["done_tasks"] = st["done"]
        p["progress"] = round((st["done"] / st["total"]) * 100) if st["total"] > 0 else 0

    kpi = {
        "total": len(all_tasks),
        "done": status_counts["done"],
        "in_progress": status_counts["in_progress"] + status_counts["review"],
        "overdue": overdue_count,
    }

    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={
            "profile": profile,
            "is_admin": admin_flag,
            "can_create_group": can_create_group,
            "projects": projects_list,
            "kpi": kpi,
            "status_counts": status_counts,
            "my_day_tasks": urgent_list[:25],
        },
    )


@router.post("/api/projects")
async def create_project(request: Request, payload: dict = Body(...)):
    user, token = get_auth_context(request)
    if not user:
        return JSONResponse({"error": "Chưa đăng nhập"}, status_code=401)

    name = (payload.get("name") or "").strip()
    description = (payload.get("description") or "").strip()
    if not name:
        return JSONResponse({"error": "Tên nhóm / dự án không được để trống"}, status_code=400)

    client = get_user_client(token)
    try:
        res = client.table("projects").insert({
            "name": name,
            "description": description,
            "owner_id": user.id,
        }).execute()
        return JSONResponse({"ok": True, "project": res.data[0]})
    except Exception:
        return JSONResponse(
            {"error": "Bạn chưa được cấp quyền Tạo nhóm mới! Vui lòng liên hệ Quản trị viên."},
            status_code=403,
        )


@router.patch("/api/projects/{project_id}")
async def update_project(request: Request, project_id: str, payload: dict = Body(...)):
    user, token = get_auth_context(request)
    if not user:
        return JSONResponse({"error": "Chưa đăng nhập"}, status_code=401)

    name = (payload.get("name") or "").strip()
    description = (payload.get("description") or "").strip()
    if not name:
        return JSONResponse({"error": "Tên nhóm không được để trống"}, status_code=400)

    client = get_user_client(token)
    try:
        res = client.table("projects").update({"name": name, "description": description}).eq("id", project_id).execute()
        if not res.data:
            return JSONResponse({"error": "Chỉ Quản lý mới có quyền đổi tên nhóm!"}, status_code=403)
        return JSONResponse({"ok": True, "project": res.data[0]})
    except Exception as e:
        return JSONResponse({"error": f"Không thể cập nhật nhóm: {str(e)}"}, status_code=403)


@router.post("/api/projects/join")
async def join_by_code(request: Request, payload: dict = Body(...)):
    user, token = get_auth_context(request)
    if not user:
        return JSONResponse({"error": "Chưa đăng nhập"}, status_code=401)

    code = (payload.get("code") or "").strip().upper()
    if not code:
        return JSONResponse({"error": "Vui lòng nhập mã tham gia"}, status_code=400)

    try:
        client = get_user_client(token)
        res = client.rpc("join_project_by_code", {"p_code": code}).execute()
        return JSONResponse({"ok": True, "data": res.data})
    except Exception as e:
        return JSONResponse({"error": f"Không thể tham gia: {str(e)}"}, status_code=400)


@router.post("/api/projects/{project_id}/join-code")
async def manage_join_code(request: Request, project_id: str, payload: dict = Body(...)):
    user, token = get_auth_context(request)
    if not user:
        return JSONResponse({"error": "Chưa đăng nhập"}, status_code=401)

    client = get_user_client(token)
    action = payload.get("action")
    updates = {}
    if action == "regenerate":
        updates["join_code"] = secrets.token_hex(3).upper()
    elif action == "toggle":
        updates["join_enabled"] = bool(payload.get("join_enabled"))

    try:
        res = client.table("projects").update(updates).eq("id", project_id).execute()
        return JSONResponse({"ok": True, "project": res.data[0]})
    except Exception as e:
        return JSONResponse({"error": f"Chỉ Quản lý mới đổi được mã: {str(e)}"}, status_code=403)


@router.delete("/api/projects/{project_id}")
async def delete_project(request: Request, project_id: str):
    user, token = get_auth_context(request)
    if not user:
        return JSONResponse({"error": "Chưa đăng nhập"}, status_code=401)

    client = get_user_client(token)
    client.table("projects").delete().eq("id", project_id).execute()
    return JSONResponse({"ok": True})


@router.get("/projects/{project_id}", response_class=HTMLResponse)
async def project_detail(request: Request, project_id: str):
    user, token = get_auth_context(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)

    client = get_user_client(token)
    prof_res = client.table("profiles").select("*").eq("id", user.id).single().execute()
    profile = prof_res.data
    profile["display_login"] = format_display_username(profile.get("email") or user.email or "")

    proj_res = client.table("projects").select("*").eq("id", project_id).single().execute()
    if not proj_res.data:
        return RedirectResponse(url="/dashboard", status_code=302)
    project = proj_res.data

    all_projs_res = client.table("projects").select("id, name").order("created_at", desc=True).execute()

    members_res = (
        client.table("project_members")
        .select("id, role, user_id, profiles(id, full_name, email, avatar_url)")
        .eq("project_id", project_id)
        .execute()
    )
    members = members_res.data or []
    for m in members:
        if m.get("profiles") and m["profiles"].get("email"):
            m["profiles"]["email"] = format_display_username(m["profiles"]["email"])

    my_role = "member"
    if project.get("owner_id") == user.id:
        my_role = "owner"
    else:
        for m in members:
            if m.get("user_id") == user.id:
                my_role = m.get("role", "member")
                break

    # Lấy danh sách tài khoản chưa tham gia nhóm này để gợi ý cho Quản lý tích chọn
    available_users = []
    if my_role in ("owner", "admin"):
        existing_ids = {m.get("user_id") for m in members}
        all_profs = client.table("profiles").select("id, full_name, email").order("email", desc=False).execute().data or []
        for p in all_profs:
            if p["id"] not in existing_ids:
                available_users.append({
                    "id": p["id"],
                    "username": format_display_username(p.get("email") or ""),
                    "full_name": p.get("full_name") or "",
                })

    tasks_res = (
        client.table("tasks")
        .select("*, assignee:profiles!tasks_assignee_id_fkey(id, full_name, avatar_url, email), subtasks(id, title, is_completed)")
        .eq("project_id", project_id)
        .order("due_date", desc=False)
        .order("created_at", desc=True)
        .execute()
    )
    tasks_list = tasks_res.data or []
    now = datetime.now(timezone.utc)
    for t in tasks_list:
        is_overdue, is_due_soon, days_left = _compute_deadline_meta(t.get("due_date"), t.get("status", "todo"), now)
        t["is_overdue"] = is_overdue
        t["is_due_soon"] = is_due_soon
        t["days_left"] = days_left
        if t.get("assignee") and t["assignee"].get("email"):
            t["assignee"]["email"] = format_display_username(t["assignee"]["email"])

    prio_rank = {"urgent": 0, "high": 1, "medium": 2, "low": 3}
    tasks_list.sort(
        key=lambda t: (
            1 if t.get("status") == "done" else 0,
            t.get("due_date") or "9999-12-31",
            prio_rank.get(t.get("priority", "medium"), 2),
        )
    )

    return templates.TemplateResponse(
        request=request,
        name="project.html",
        context={
            "profile": profile,
            "is_admin": is_system_admin(user, profile),
            "project": project,
            "all_projects": all_projs_res.data or [],
            "members": members,
            "available_users": available_users,
            "tasks": tasks_list,
            "my_role": my_role,
            "current_user_id": user.id,
            "supabase_url": SUPABASE_URL,
            "supabase_key": SUPABASE_KEY,
            "access_token": token,
        },
    )


@router.post("/api/projects/{project_id}/members")
async def invite_member(request: Request, project_id: str, payload: dict = Body(...)):
    user, token = get_auth_context(request)
    if not user:
        return JSONResponse({"error": "Chưa đăng nhập"}, status_code=401)

    role = payload.get("role", "member")
    if role not in ("admin", "member", "viewer"):
        role = "member"

    client = get_user_client(token)
    added = 0

    # Cách 1: Thêm hàng loạt từ danh sách tích chọn (user_ids)
    user_ids = payload.get("user_ids")
    if isinstance(user_ids, list) and len(user_ids) > 0:
        for uid in user_ids:
            if not uid:
                continue
            try:
                client.table("project_members").upsert(
                    {"project_id": project_id, "user_id": uid, "role": role},
                    on_conflict="project_id,user_id",
                ).execute()
                added += 1
            except Exception as e:
                return JSONResponse({"error": f"Chỉ Quản lý mới có quyền mời thành viên: {str(e)}"}, status_code=403)
        return JSONResponse({"ok": True, "added": added, "not_found": []})

    # Cách 2: Dự phòng nếu nhập tay (tách theo dấu phẩy, chấm phẩy hoặc xuống dòng)
    raw_items = (payload.get("email") or "").strip()
    items = [e.strip() for e in re.split(r"[,;\n\r]+", raw_items) if e.strip()]
    if not items:
        return JSONResponse({"error": "Vui lòng tích chọn ít nhất 1 người để thêm vào nhóm"}, status_code=400)

    not_found = []
    for raw in items:
        em = normalize_login_identifier(raw)
        found = client.table("profiles").select("id").ilike("email", em).execute()
        if not found.data:
            found = client.table("profiles").select("id").ilike("full_name", raw).execute()
        if not found.data:
            not_found.append(raw)
            continue
        target_user = found.data[0]
        try:
            client.table("project_members").upsert(
                {"project_id": project_id, "user_id": target_user["id"], "role": role},
                on_conflict="project_id,user_id",
            ).execute()
            added += 1
        except Exception as e:
            return JSONResponse({"error": f"Chỉ Quản lý mới có quyền mời thành viên: {str(e)}"}, status_code=403)

    return JSONResponse({"ok": True, "added": added, "not_found": not_found})


@router.delete("/api/projects/{project_id}/members/{member_user_id}")
async def remove_member(request: Request, project_id: str, member_user_id: str):
    user, token = get_auth_context(request)
    if not user:
        return JSONResponse({"error": "Chưa đăng nhập"}, status_code=401)

    client = get_user_client(token)
    client.table("project_members").delete().eq("project_id", project_id).eq("user_id", member_user_id).execute()
    return JSONResponse({"ok": True})