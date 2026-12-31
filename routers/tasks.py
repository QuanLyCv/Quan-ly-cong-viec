import time
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Request, Body, UploadFile, File, BackgroundTasks
from fastapi.responses import JSONResponse
from supabase_client import (
    get_user_client,
    get_admin_client,
    get_auth_context,
    send_push_to_users,
    VAPID_PUBLIC_KEY,
    CRON_SECRET,
)

router = APIRouter()


def _log_activity(client, project_id: str, task_id: str | None, user_id: str, action: str, old_val=None, new_val=None):
    try:
        client.table("activity_logs").insert({
            "project_id": project_id,
            "task_id": task_id,
            "user_id": user_id,
            "action": action,
            "old_value": old_val,
            "new_value": new_val,
        }).execute()
    except Exception:
        pass


def _normalize_url(raw_url: str) -> str:
    u = (raw_url or "").strip()
    if not u:
        return ""
    if not u.startswith(("http://", "https://")):
        u = "https://" + u
    return u


@router.post("/api/projects/{project_id}/upload-file")
async def upload_shared_task_file(request: Request, project_id: str, file: UploadFile = File(...)):
    user, token = get_auth_context(request)
    if not user:
        return JSONResponse({"error": "Chưa đăng nhập"}, status_code=401)

    client = get_user_client(token)
    content = await file.read()
    safe_name = file.filename.replace(" ", "_")
    storage_path = f"{project_id}/shared/{int(time.time())}_{safe_name}"

    try:
        client.storage.from_("attachments").upload(
            path=storage_path,
            file=content,
            file_options={"content-type": file.content_type or "application/octet-stream"},
        )
        file_url = client.storage.from_("attachments").get_public_url(storage_path)
        return JSONResponse({
            "ok": True,
            "file": {
                "file_name": file.filename,
                "file_path": storage_path,
                "file_url": file_url,
                "file_size": len(content),
            },
        })
    except Exception as e:
        return JSONResponse({"error": f"Không thể tải tệp lên: {str(e)}"}, status_code=403)


@router.post("/api/projects/{project_id}/tasks")
async def create_task(request: Request, project_id: str, background_tasks: BackgroundTasks, payload: dict = Body(...)):
    user, token = get_auth_context(request)
    if not user:
        return JSONResponse({"error": "Chưa đăng nhập"}, status_code=401)

    title = (payload.get("title") or "").strip()
    if not title:
        return JSONResponse({"error": "Tiêu đề công việc không được trống"}, status_code=400)

    due_date = payload.get("due_date") or None
    description = (payload.get("description") or "").strip()
    status = payload.get("status", "todo")
    priority = payload.get("priority", "medium")
    ref_url = _normalize_url(payload.get("reference_url") or "")
    ref_name = (payload.get("reference_name") or "").strip() or "Liên kết / Trang tính đính kèm"
    ref_file = payload.get("reference_file")

    assignee_ids = payload.get("assignee_ids")
    if not isinstance(assignee_ids, list):
        single = payload.get("assignee_id") or None
        assignee_ids = [single] if single else [None]
    elif len(assignee_ids) == 0:
        assignee_ids = [None]

    client = get_user_client(token)
    base_pos = float(time.time())
    rows = []
    for idx, aid in enumerate(assignee_ids):
        rows.append({
            "project_id": project_id,
            "title": title,
            "description": description,
            "status": status,
            "priority": priority,
            "due_date": due_date,
            "assignee_id": aid if aid else None,
            "created_by": user.id,
            "position": base_pos + idx * 0.001,
        })

    try:
        res = client.table("tasks").insert(rows).execute()
        created = res.data or []
        att_rows = []
        for t in created:
            if ref_url:
                att_rows.append({
                    "task_id": t["id"],
                    "uploader_id": user.id,
                    "file_name": ref_name,
                    "file_path": "__EXTERNAL_LINK__",
                    "file_url": ref_url,
                    "file_size": 0,
                })
            if isinstance(ref_file, dict) and ref_file.get("file_url"):
                att_rows.append({
                    "task_id": t["id"],
                    "uploader_id": user.id,
                    "file_name": f"[Văn bản/Biên bản] {ref_file.get('file_name', 'Tài liệu')}",
                    "file_path": ref_file.get("file_path", ""),
                    "file_url": ref_file.get("file_url"),
                    "file_size": ref_file.get("file_size", 0),
                })
        if att_rows:
            client.table("attachments").insert(att_rows).execute()

        for t in created:
            _log_activity(client, project_id, t["id"], user.id, f"Đã giao công việc '{title}'")

        notify_uids = [aid for aid in assignee_ids if aid and aid != user.id]
        if notify_uids:
            prefix = "🔥 CẤP TỐC: " if priority == "urgent" else "📋 Việc mới: "
            due_txt = f"Hạn chót: {due_date}" if due_date else "Chưa đặt hạn"
            background_tasks.add_task(
                send_push_to_users,
                notify_uids,
                f"{prefix}{title}",
                due_txt,
                f"/projects/{project_id}",
                1,
            )

        return JSONResponse({"ok": True, "count": len(created), "tasks": created})
    except Exception as e:
        return JSONResponse({"error": f"Không có quyền tạo công việc: {str(e)}"}, status_code=403)


@router.get("/api/tasks/{task_id}")
async def get_task_detail(request: Request, task_id: str):
    user, token = get_auth_context(request)
    if not user:
        return JSONResponse({"error": "Chưa đăng nhập"}, status_code=401)

    client = get_user_client(token)
    task_res = (
        client.table("tasks")
        .select("*, assignee:profiles!tasks_assignee_id_fkey(id, full_name, avatar_url, email)")
        .eq("id", task_id)
        .single()
        .execute()
    )
    if not task_res.data:
        return JSONResponse({"error": "Không tìm thấy công việc"}, status_code=404)

    subtasks = client.table("subtasks").select("*").eq("task_id", task_id).order("created_at", desc=False).execute().data or []
    comments = (
        client.table("comments")
        .select("*, profiles(id, full_name, avatar_url)")
        .eq("task_id", task_id)
        .order("created_at", desc=False)
        .execute()
        .data
        or []
    )
    attachments = client.table("attachments").select("*").eq("task_id", task_id).order("created_at", desc=True).execute().data or []
    logs = (
        client.table("activity_logs")
        .select("*, profiles(full_name)")
        .eq("task_id", task_id)
        .order("created_at", desc=True)
        .limit(20)
        .execute()
        .data
        or []
    )

    return JSONResponse({
        "task": task_res.data,
        "subtasks": subtasks,
        "comments": comments,
        "attachments": attachments,
        "logs": logs,
    })


@router.patch("/api/tasks/{task_id}")
async def update_task(request: Request, task_id: str, background_tasks: BackgroundTasks, payload: dict = Body(...)):
    user, token = get_auth_context(request)
    if not user:
        return JSONResponse({"error": "Chưa đăng nhập"}, status_code=401)

    client = get_user_client(token)
    old_res = client.table("tasks").select("project_id, status, title, created_by, assignee_id").eq("id", task_id).single().execute()
    if not old_res.data:
        return JSONResponse({"error": "Không tìm thấy task"}, status_code=404)

    allowed_fields = ["title", "description", "status", "priority", "due_date", "assignee_id", "position"]
    updates = {}
    for k in allowed_fields:
        if k in payload:
            val = payload[k]
            if k in ("due_date", "assignee_id") and val == "":
                val = None
            updates[k] = val

    try:
        res = client.table("tasks").update(updates).eq("id", task_id).execute()
        new_status = updates.get("status")
        if new_status and new_status != old_res.data["status"]:
            _log_activity(
                client,
                old_res.data["project_id"],
                task_id,
                user.id,
                f"Đổi trạng thái từ '{old_res.data['status']}' sang '{new_status}'",
            )
            if new_status == "review" and old_res.data.get("created_by") and old_res.data["created_by"] != user.id:
                background_tasks.add_task(
                    send_push_to_users,
                    [old_res.data["created_by"]],
                    f"📥 Đã nộp báo cáo: {old_res.data['title']}",
                    "Vào kiểm tra và duyệt Hoàn thành.",
                    f"/projects/{old_res.data['project_id']}?task={task_id}",
                    1,
                )
            elif new_status == "done" and old_res.data.get("assignee_id") and old_res.data["assignee_id"] != user.id:
                background_tasks.add_task(
                    send_push_to_users,
                    [old_res.data["assignee_id"]],
                    f"✅ Đã được duyệt Hoàn thành: {old_res.data['title']}",
                    "Quản lý đã xác nhận hoàn thành công việc của bạn.",
                    f"/projects/{old_res.data['project_id']}?task={task_id}",
                    1,
                )
        return JSONResponse({"ok": True, "task": res.data[0]})
    except Exception as e:
        msg = str(e)
        if "Hoàn thành" in msg or "Chờ duyệt" in msg:
            msg = "Vui lòng chuyển sang 'Chờ duyệt' để Quản lý (BGH/Tổ trưởng/GVCN) xác nhận Hoàn thành!"
        elif "Quản lý" in msg or "chỉ có quyền Xem" in msg:
            msg = "Bạn không có quyền sửa nội dung hoặc hạn chót của việc do Quản lý giao!"
        return JSONResponse({"error": msg}, status_code=403)


@router.delete("/api/tasks/{task_id}")
async def delete_task(request: Request, task_id: str):
    user, token = get_auth_context(request)
    if not user:
        return JSONResponse({"error": "Chưa đăng nhập"}, status_code=401)

    client = get_user_client(token)
    try:
        res = client.table("tasks").delete().eq("id", task_id).execute()
        if not res.data:
            return JSONResponse({"error": "Chỉ Quản lý hoặc người tự tạo việc mới có quyền xóa!"}, status_code=403)
        return JSONResponse({"ok": True})
    except Exception as e:
        return JSONResponse({"error": f"Không có quyền xóa: {str(e)}"}, status_code=403)


@router.post("/api/tasks/{task_id}/subtasks")
async def add_subtask(request: Request, task_id: str, payload: dict = Body(...)):
    user, token = get_auth_context(request)
    if not user:
        return JSONResponse({"error": "Chưa đăng nhập"}, status_code=401)

    title = (payload.get("title") or "").strip()
    if not title:
        return JSONResponse({"error": "Thiếu nội dung subtask"}, status_code=400)

    client = get_user_client(token)
    try:
        res = client.table("subtasks").insert({"task_id": task_id, "title": title}).execute()
        return JSONResponse({"ok": True, "subtask": res.data[0]})
    except Exception:
        return JSONResponse({"error": "Bạn không có quyền thêm việc con"}, status_code=403)


@router.patch("/api/subtasks/{subtask_id}")
async def toggle_subtask(request: Request, subtask_id: str, payload: dict = Body(...)):
    user, token = get_auth_context(request)
    if not user:
        return JSONResponse({"error": "Chưa đăng nhập"}, status_code=401)

    client = get_user_client(token)
    updates = {}
    if "is_completed" in payload:
        updates["is_completed"] = bool(payload["is_completed"])
    if "title" in payload:
        updates["title"] = payload["title"]
    try:
        res = client.table("subtasks").update(updates).eq("id", subtask_id).execute()
        return JSONResponse({"ok": True, "subtask": res.data[0]})
    except Exception:
        return JSONResponse({"error": "Bạn không có quyền cập nhật"}, status_code=403)


@router.delete("/api/subtasks/{subtask_id}")
async def delete_subtask(request: Request, subtask_id: str):
    user, token = get_auth_context(request)
    if not user:
        return JSONResponse({"error": "Chưa đăng nhập"}, status_code=401)

    client = get_user_client(token)
    try:
        client.table("subtasks").delete().eq("id", subtask_id).execute()
        return JSONResponse({"ok": True})
    except Exception:
        return JSONResponse({"error": "Không có quyền xóa"}, status_code=403)


@router.post("/api/tasks/{task_id}/comments")
async def add_comment(request: Request, task_id: str, payload: dict = Body(...)):
    user, token = get_auth_context(request)
    if not user:
        return JSONResponse({"error": "Chưa đăng nhập"}, status_code=401)

    content = (payload.get("content") or "").strip()
    if not content:
        return JSONResponse({"error": "Nội dung bình luận trống"}, status_code=400)

    client = get_user_client(token)
    try:
        task_info = client.table("tasks").select("project_id").eq("id", task_id).single().execute()
        res = client.table("comments").insert({
            "task_id": task_id,
            "user_id": user.id,
            "content": content,
        }).execute()
        if task_info.data:
            _log_activity(client, task_info.data["project_id"], task_id, user.id, "Đã bình luận mới")
        return JSONResponse({"ok": True, "comment": res.data[0]})
    except Exception:
        return JSONResponse({"error": "Bạn chỉ có quyền xem, không thể bình luận"}, status_code=403)


@router.post("/api/tasks/{task_id}/links")
async def add_external_link(request: Request, task_id: str, payload: dict = Body(...)):
    user, token = get_auth_context(request)
    if not user:
        return JSONResponse({"error": "Chưa đăng nhập"}, status_code=401)

    url = _normalize_url(payload.get("url") or "")
    if not url:
        return JSONResponse({"error": "Vui lòng dán đường link hợp lệ"}, status_code=400)

    title = (payload.get("title") or "").strip() or url
    client = get_user_client(token)
    task_info = client.table("tasks").select("project_id").eq("id", task_id).single().execute()
    if not task_info.data:
        return JSONResponse({"error": "Không tìm thấy công việc"}, status_code=404)

    try:
        res = client.table("attachments").insert({
            "task_id": task_id,
            "uploader_id": user.id,
            "file_name": title,
            "file_path": "__EXTERNAL_LINK__",
            "file_url": url,
            "file_size": 0,
        }).execute()
        _log_activity(client, task_info.data["project_id"], task_id, user.id, f"Đã gắn liên kết '{title}'")
        return JSONResponse({"ok": True, "attachment": res.data[0]})
    except Exception as e:
        return JSONResponse({"error": f"Không có quyền gắn liên kết: {str(e)}"}, status_code=403)


@router.post("/api/tasks/{task_id}/attachments")
async def upload_attachment(request: Request, task_id: str, file: UploadFile = File(...)):
    user, token = get_auth_context(request)
    if not user:
        return JSONResponse({"error": "Chưa đăng nhập"}, status_code=401)

    client = get_user_client(token)
    task_info = client.table("tasks").select("project_id").eq("id", task_id).single().execute()
    if not task_info.data:
        return JSONResponse({"error": "Không tìm thấy task"}, status_code=404)

    content = await file.read()
    project_id = task_info.data["project_id"]
    safe_name = file.filename.replace(" ", "_")
    storage_path = f"{project_id}/{task_id}/{int(time.time())}_{safe_name}"

    try:
        client.storage.from_("attachments").upload(
            path=storage_path,
            file=content,
            file_options={"content-type": file.content_type or "application/octet-stream"},
        )
        file_url = client.storage.from_("attachments").get_public_url(storage_path)

        res = client.table("attachments").insert({
            "task_id": task_id,
            "uploader_id": user.id,
            "file_name": file.filename,
            "file_path": storage_path,
            "file_url": file_url,
            "file_size": len(content),
        }).execute()

        _log_activity(client, project_id, task_id, user.id, f"Đã nộp tệp '{file.filename}'")
        return JSONResponse({"ok": True, "attachment": res.data[0]})
    except Exception as e:
        return JSONResponse({"error": f"Không thể tải tệp lên: {str(e)}"}, status_code=403)


@router.delete("/api/attachments/{attachment_id}")
async def delete_attachment(request: Request, attachment_id: str):
    user, token = get_auth_context(request)
    if not user:
        return JSONResponse({"error": "Chưa đăng nhập"}, status_code=401)

    client = get_user_client(token)
    res = client.table("attachments").delete().eq("id", attachment_id).execute()
    if not res.data:
        return JSONResponse({"error": "Bạn chỉ được xóa tệp hoặc link do chính mình tải lên!"}, status_code=403)

    fpath = res.data[0].get("file_path")
    if fpath and fpath != "__EXTERNAL_LINK__":
        try:
            others = client.table("attachments").select("id").eq("file_path", fpath).limit(1).execute().data
            if not others:
                client.storage.from_("attachments").remove([fpath])
        except Exception:
            pass
    return JSONResponse({"ok": True})


@router.get("/api/my-badge-count")
async def get_my_badge_count(request: Request):
    """Đếm số việc mới (status='todo') được giao cho người dùng để hiện số đỏ giống Zalo."""
    user, token = get_auth_context(request)
    if not user:
        return JSONResponse({"count": 0})
    try:
        client = get_user_client(token)
        res = (
            client.table("tasks")
            .select("id")
            .eq("assignee_id", user.id)
            .eq("status", "todo")
            .execute()
        )
        return JSONResponse({"count": len(res.data or [])})
    except Exception:
        return JSONResponse({"count": 0})


@router.get("/api/push/vapid-public-key")
async def get_vapid_public_key():
    return JSONResponse({"public_key": VAPID_PUBLIC_KEY})


@router.post("/api/push/subscribe")
async def save_push_subscription(request: Request, payload: dict = Body(...)):
    user, token = get_auth_context(request)
    if not user:
        return JSONResponse({"error": "Chưa đăng nhập"}, status_code=401)

    endpoint = payload.get("endpoint")
    keys = payload.get("keys") or {}
    p256dh = keys.get("p256dh")
    auth = keys.get("auth")
    if not endpoint or not p256dh or not auth:
        return JSONResponse({"error": "Thiếu thông tin Push Subscription"}, status_code=400)

    client = get_user_client(token)
    client.table("push_subscriptions").upsert(
        {"user_id": user.id, "endpoint": endpoint, "p256dh": p256dh, "auth": auth},
        on_conflict="endpoint",
    ).execute()
    return JSONResponse({"ok": True})


@router.post("/api/push/test")
async def test_push(request: Request):
    user, _ = get_auth_context(request)
    if not user:
        return JSONResponse({"error": "Chưa đăng nhập"}, status_code=401)
    sent, err = send_push_to_users(
        [user.id],
        "🔔 Thông báo đã hoạt động!",
        "Từ nay khi có việc mới hoặc sắp hết hạn, điện thoại của bạn sẽ tự báo tại đây.",
        "/dashboard",
        1,
    )
    if sent == 0:
        return JSONResponse({"ok": False, "error": err or "Không gửi được thông báo"}, status_code=400)
    return JSONResponse({"ok": True, "sent": sent})


@router.get("/api/cron/remind-deadlines")
async def cron_remind_deadlines(secret: str = ""):
    if secret != CRON_SECRET:
        return JSONResponse({"error": "Sai mã bí mật"}, status_code=403)

    adm = get_admin_client()
    tomorrow = (datetime.now(timezone.utc) + timedelta(days=1)).date().isoformat()
    tasks = (
        adm.table("tasks")
        .select("id, title, assignee_id, project_id, due_date, status")
        .neq("status", "done")
        .lte("due_date", f"{tomorrow}T23:59:59Z")
        .execute()
        .data
        or []
    )

    by_user = {}
    for t in tasks:
        aid = t.get("assignee_id")
        if aid:
            by_user.setdefault(aid, []).append(t)

    for uid, utasks in by_user.items():
        first_title = utasks[0]["title"]
        body = f"Bạn có {len(utasks)} việc quá hạn hoặc sắp tới hạn (VD: {first_title})."
        send_push_to_users([uid], "⏰ Nhắc hạn công việc!", body, "/dashboard", len(utasks))

    return JSONResponse({"ok": True, "notified_users": len(by_user), "matched_tasks": len(tasks)})