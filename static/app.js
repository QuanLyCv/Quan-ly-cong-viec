const cfg = window.PROJECT_CONFIG || {};
const projectId = cfg.projectId;
const myRole = cfg.myRole || "member";
const currentUserId = cfg.currentUserId || "";
let allTasks = cfg.tasks || [];
let currentTaskId = null;
let currentTaskDetail = null;
let calDate = new Date();
let isDragging = false;
let filterMine = false;
let filterUrgent = false;

function escapeHtml(str) {
    if (!str) return "";
    return String(str)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
}

function linkifyText(str) {
    const safe = escapeHtml(str);
    return safe.replace(/(https?:\/\/[^\s<]+)/g, (url) => {
        return `<a href="${url}" target="_blank" rel="noopener noreferrer" class="text-sky-700 underline break-all hover:text-sky-900">${url}</a>`;
    });
}

// ==========================================
// 0. ĐỔI TÊN & MÔ TẢ NHÓM
// ==========================================
function openEditProjectModal() {
    const m = document.getElementById("edit-project-modal");
    if (m) { m.classList.remove("hidden"); m.classList.add("flex"); }
}
function closeEditProjectModal() {
    const m = document.getElementById("edit-project-modal");
    if (m) { m.classList.add("hidden"); m.classList.remove("flex"); }
}
const editProjForm = document.getElementById("edit-project-form");
if (editProjForm) {
    editProjForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const res = await fetch(`/api/projects/${projectId}`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                name: document.getElementById("edit-proj-name").value,
                description: document.getElementById("edit-proj-desc").value
            })
        });
        const data = await res.json();
        if (res.ok) location.reload();
        else alert(data.error || "Không thể đổi tên nhóm!");
    });
}

// ==========================================
// 1. CHUYỂN CHẾ ĐỘ XEM & BỘ LỌC NHANH
// ==========================================
function switchView(view) {
    ["kanban", "list", "calendar"].forEach((v) => {
        const el = document.getElementById(`view-${v}`);
        if (el) el.style.display = (v === view) ? "" : "none";
        const btn = document.getElementById(`btn-view-${v}`);
        if (btn) {
            btn.className = (v === view)
                ? "px-3 py-1.5 text-sm font-semibold rounded-lg bg-teal-700 text-white"
                : "px-3 py-1.5 text-sm font-semibold rounded-lg text-slate-600 hover:bg-slate-50";
        }
    });
    if (view === "calendar") renderCalendar();
}

function toggleQuickFilter(type) {
    if (type === "mine") {
        filterMine = !filterMine;
        const b = document.getElementById("btn-filter-mine");
        b.className = filterMine
            ? "px-3 py-2 text-xs sm:text-sm font-semibold bg-teal-700 text-white rounded-xl"
            : "px-3 py-2 text-xs sm:text-sm font-semibold bg-white border border-slate-200 text-slate-700 rounded-xl hover:bg-slate-50";
    } else if (type === "urgent") {
        filterUrgent = !filterUrgent;
        const b = document.getElementById("btn-filter-urgent");
        b.className = filterUrgent
            ? "px-3 py-2 text-xs sm:text-sm font-semibold bg-rose-600 text-white rounded-xl"
            : "px-3 py-2 text-xs sm:text-sm font-semibold bg-white border border-slate-200 text-slate-700 rounded-xl hover:bg-slate-50";
    }
    applyFilters();
}

function applyFilters() {
    const q = (document.getElementById("filter-search").value || "").toLowerCase().trim();
    const prio = document.getElementById("filter-priority").value;

    document.querySelectorAll(".task-card, .task-row").forEach((el) => {
        const title = el.dataset.title || "";
        const p = el.dataset.priority || "";
        const aid = el.dataset.assigneeId || "";
        const isUrg = el.dataset.urgent === "1";

        const matchQ = !q || title.includes(q);
        const matchP = !prio || p === prio;
        const matchMine = !filterMine || aid === currentUserId;
        const matchUrgent = !filterUrgent || isUrg;

        el.classList.toggle("hidden", !(matchQ && matchP && matchMine && matchUrgent));
    });
}

// ==========================================
// 2. KÉO-THẢ BẢNG THẺ (SortableJS)
// ==========================================
function initKanban() {
    if (myRole === "viewer") return;
    document.querySelectorAll(".kanban-col").forEach((col) => {
        new Sortable(col, {
            group: "kanban",
            animation: 150,
            delay: 120,
            delayOnTouchOnly: true,
            ghostClass: "opacity-40",
            onStart: () => { isDragging = true; },
            onEnd: async (evt) => {
                setTimeout(() => { isDragging = false; }, 100);
                const taskId = evt.item.dataset.taskId;
                const newStatus = evt.to.dataset.status;
                const newPos = calcNewPosition(evt.to, evt.newIndex);

                updateColumnCounts();
                const res = await fetch(`/api/tasks/${taskId}`, {
                    method: "PATCH",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ status: newStatus, position: newPos })
                });

                if (!res.ok) {
                    const err = await res.json().catch(() => ({}));
                    alert(err.error || "Bạn không có quyền thực hiện thao tác này!");
                    location.reload();
                    return;
                }

                const t = allTasks.find((x) => x.id === taskId);
                if (t) {
                    t.status = newStatus;
                    t.position = newPos;
                }
            }
        });
    });
}

function calcNewPosition(colEl, newIndex) {
    const cards = Array.from(colEl.querySelectorAll(".task-card"));
    const getPos = (el) => {
        const t = allTasks.find((x) => x.id === el.dataset.taskId);
        return t ? Number(t.position || 0) : 0;
    };
    if (cards.length <= 1) return Date.now() / 1000;
    if (newIndex === 0) return getPos(cards[1]) - 100;
    if (newIndex >= cards.length - 1) return getPos(cards[cards.length - 2]) + 100;
    const prev = getPos(cards[newIndex - 1]);
    const next = getPos(cards[newIndex + 1]);
    return prev === next ? Date.now() / 1000 : (prev + next) / 2;
}

function updateColumnCounts() {
    document.querySelectorAll(".kanban-col").forEach((col) => {
        const st = col.dataset.status;
        const count = col.querySelectorAll(".task-card").length;
        const badge = document.querySelector(`.col-count[data-col="${st}"]`);
        if (badge) badge.textContent = count;
    });
}

// ==========================================
// 3. CHẾ ĐỘ XEM LỊCH (CALENDAR)
// ==========================================
function changeCalendarMonth(delta) {
    calDate.setMonth(calDate.getMonth() + delta);
    renderCalendar();
}

function renderCalendar() {
    const year = calDate.getFullYear();
    const month = calDate.getMonth();
    document.getElementById("calendar-title").textContent = `Tháng ${month + 1} / ${year}`;

    const firstDay = new Date(year, month, 1).getDay();
    const daysInMonth = new Date(year, month + 1, 0).getDate();
    const grid = document.getElementById("calendar-grid");
    grid.innerHTML = "";

    for (let i = 0; i < firstDay; i++) {
        grid.innerHTML += `<div class="min-h-[82px] bg-slate-50 rounded-lg"></div>`;
    }

    for (let d = 1; d <= daysInMonth; d++) {
        const mm = String(month + 1).padStart(2, "0");
        const dd = String(d).padStart(2, "0");
        const dateStr = `${year}-${mm}-${dd}`;
        const dayTasks = allTasks.filter((t) => t.due_date && t.due_date.startsWith(dateStr));

        let tasksHtml = dayTasks
            .map((t) => {
                const bg = t.priority === "urgent" || t.is_overdue ? "bg-rose-100 text-rose-900" : "bg-teal-100 text-teal-900";
                return `<div onclick="openTaskDetail('${t.id}')" class="mt-1 px-1.5 py-0.5 text-[11px] rounded ${bg} truncate cursor-pointer">${escapeHtml(t.title)}</div>`;
            })
            .join("");

        grid.innerHTML += `
            <div class="min-h-[82px] border border-slate-100 rounded-lg p-1.5 bg-white">
                <div class="text-xs font-bold text-slate-600">${d}</div>
                ${tasksHtml}
            </div>
        `;
    }
}

// ==========================================
// 4. TẠO TASK (UPLOAD BIÊN BẢN PDF/WORD + TÍCH CHỌN + GIAO BỔ SUNG)
// ==========================================
function openCreateTaskModal(keepValues = false) {
    const fileInp = document.getElementById("new-task-file");
    if (fileInp) fileInp.value = "";
    if (!keepValues) {
        document.getElementById("new-task-title").value = "";
        document.getElementById("new-task-desc").value = "";
        document.getElementById("new-task-link").value = "";
        document.getElementById("new-task-link-name").value = "";
        document.getElementById("new-task-priority").value = "medium";
        document.getElementById("new-task-due").value = "";
    }
    updateSelectedAssigneeCount();
    const m = document.getElementById("create-task-modal");
    m.classList.remove("hidden"); m.classList.add("flex");
}

function closeCreateTaskModal() {
    const m = document.getElementById("create-task-modal");
    m.classList.add("hidden"); m.classList.remove("flex");
}

function cloneTaskToOthers() {
    if (!currentTaskDetail || !currentTaskDetail.task) return;
    const t = currentTaskDetail.task;
    const atts = currentTaskDetail.attachments || [];
    const extLink = atts.find((a) => a.file_path === "__EXTERNAL_LINK__");

    document.getElementById("new-task-title").value = t.title || "";
    document.getElementById("new-task-desc").value = t.description || "";
    document.getElementById("new-task-priority").value = t.priority || "medium";
    document.getElementById("new-task-due").value = t.due_date ? t.due_date.slice(0, 10) : "";
    document.getElementById("new-task-link").value = extLink ? (extLink.file_url || "") : "";
    document.getElementById("new-task-link-name").value = extLink ? (extLink.file_name || "") : "";

    document.querySelectorAll(".assignee-checkbox").forEach((cb) => { cb.checked = false; });
    const selAll = document.getElementById("select-all-assignees");
    if (selAll) selAll.checked = false;

    closeTaskDetail();
    openCreateTaskModal(true);
}

function filterAssigneeList() {
    const q = (document.getElementById("assignee-search").value || "").toLowerCase().trim();
    document.querySelectorAll(".assignee-item").forEach((el) => {
        const text = el.dataset.search || "";
        el.classList.toggle("hidden", q && !text.includes(q));
    });
}

function toggleAllAssignees(checked) {
    document.querySelectorAll(".assignee-item:not(.hidden) .assignee-checkbox").forEach((cb) => {
        cb.checked = checked;
    });
    updateSelectedAssigneeCount();
}

function updateSelectedAssigneeCount() {
    const count = document.querySelectorAll(".assignee-checkbox:checked").length;
    const span = document.getElementById("selected-assignee-count");
    if (span) span.textContent = count;
}

const createForm = document.getElementById("create-task-form");
if (createForm) {
    createForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const btn = document.getElementById("btn-create-task-submit");
        btn.disabled = true;
        btn.textContent = "Đang xử lý...";

        let uploadedFileMeta = null;
        const fileInp = document.getElementById("new-task-file");
        if (fileInp && fileInp.files.length > 0) {
            btn.textContent = "Đang tải biên bản lên...";
            const fd = new FormData();
            fd.append("file", fileInp.files[0]);
            const upRes = await fetch(`/api/projects/${projectId}/upload-file`, { method: "POST", body: fd });
            const upData = await upRes.json().catch(() => ({}));
            if (!upRes.ok) {
                btn.disabled = false;
                btn.textContent = "Lưu công việc";
                alert(upData.error || "Không thể tải file biên bản lên!");
                return;
            }
            uploadedFileMeta = upData.file;
        }

        const isAdmin = myRole === "owner" || myRole === "admin";
        const checkedIds = isAdmin
            ? Array.from(document.querySelectorAll(".assignee-checkbox:checked")).map((cb) => cb.value)
            : [currentUserId];

        const payload = {
            title: document.getElementById("new-task-title").value,
            description: document.getElementById("new-task-desc").value,
            reference_url: document.getElementById("new-task-link").value,
            reference_name: document.getElementById("new-task-link-name").value,
            reference_file: uploadedFileMeta,
            status: "todo",
            priority: document.getElementById("new-task-priority").value,
            due_date: document.getElementById("new-task-due").value || null,
            assignee_ids: checkedIds
        };

        const res = await fetch(`/api/projects/${projectId}/tasks`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });
        const data = await res.json();
        btn.disabled = false;
        btn.textContent = "Lưu công việc";

        if (res.ok) location.reload();
        else alert(data.error || "Không thể tạo công việc!");
    });
}

// ==========================================
// 5. CHI TIẾT TASK & KHÓA QUYỀN THEO VAI TRÒ
// ==========================================
async function openTaskDetail(taskId) {
    if (isDragging) return;
    currentTaskId = taskId;
    const modal = document.getElementById("task-detail-modal");
    modal.classList.remove("hidden"); modal.classList.add("flex");
    document.getElementById("add-link-box").classList.add("hidden");

    const res = await fetch(`/api/tasks/${taskId}`);
    if (!res.ok) return;
    const data = await res.json();
    currentTaskDetail = data;
    const t = data.task;

    document.getElementById("detail-title").value = t.title || "";
    document.getElementById("detail-desc").value = t.description || "";
    document.getElementById("detail-status").value = t.status || "todo";
    document.getElementById("detail-priority").value = t.priority || "medium";
    document.getElementById("detail-due").value = t.due_date ? t.due_date.slice(0, 10) : "";
    document.getElementById("detail-assignee").value = t.assignee_id || "";

    const isAdmin = myRole === "owner" || myRole === "admin";
    const isViewer = myRole === "viewer";
    const isAssignedByManager = !isAdmin && t.created_by !== currentUserId;
    const lockDesc = isViewer || isAssignedByManager;

    document.getElementById("member-lock-notice").classList.toggle("hidden", !isAssignedByManager || isViewer);
    document.getElementById("detail-title").disabled = lockDesc;
    document.getElementById("detail-desc").classList.toggle("hidden", lockDesc);
    const readBox = document.getElementById("detail-desc-readable");
    readBox.classList.toggle("hidden", !lockDesc);
    readBox.innerHTML = t.description ? linkifyText(t.description) : "<span class='text-slate-400'>Không có mô tả</span>";

    document.getElementById("detail-priority").disabled = lockDesc;
    document.getElementById("detail-due").disabled = lockDesc;
    document.getElementById("detail-assignee").disabled = !isAdmin;
    document.getElementById("detail-status").disabled = isViewer;
    document.getElementById("btn-delete-task").classList.toggle("hidden", lockDesc);
    document.getElementById("btn-duplicate-task").classList.toggle("hidden", !isAdmin);
    document.getElementById("subtask-add-box").classList.toggle("hidden", isViewer);
    document.getElementById("attachment-upload-btn").classList.toggle("hidden", isViewer);
    document.getElementById("link-add-btn").classList.toggle("hidden", isViewer);
    document.getElementById("comment-add-box").classList.toggle("hidden", isViewer);

    renderSubtasks(data.subtasks, isViewer);
    renderAttachments(data.attachments, isViewer);
    renderComments(data.comments);
    renderLogs(data.logs);
}

function closeTaskDetail() {
    currentTaskId = null;
    const modal = document.getElementById("task-detail-modal");
    modal.classList.add("hidden"); modal.classList.remove("flex");
}

document.getElementById("detail-title").addEventListener("blur", (e) => {
    if (currentTaskId && !e.target.disabled && e.target.value.trim()) {
        saveTaskField("title", e.target.value.trim());
    }
});

async function saveTaskField(field, value) {
    if (!currentTaskId) return;
    const res = await fetch(`/api/tasks/${currentTaskId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ [field]: value })
    });
    if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        alert(err.error || "Không có quyền sửa trường này!");
        openTaskDetail(currentTaskId);
        return;
    }
    const t = allTasks.find((x) => x.id === currentTaskId);
    if (t) t[field] = value;
}

async function deleteCurrentTask() {
    if (!currentTaskId || !confirm("Bạn chắc chắn muốn xóa công việc này?")) return;
    const res = await fetch(`/api/tasks/${currentTaskId}`, { method: "DELETE" });
    if (res.ok) location.reload();
    else {
        const err = await res.json().catch(() => ({}));
        alert(err.error || "Chỉ Quản lý mới có quyền xóa!");
    }
}

// --- Subtasks ---
function renderSubtasks(items, isViewer) {
    const box = document.getElementById("subtasks-list");
    if (!items.length) {
        box.innerHTML = `<p class="text-xs text-slate-400">Chưa có bước con</p>`;
        return;
    }
    box.innerHTML = items.map((s) => `
        <div class="flex items-center justify-between gap-2 bg-slate-50 px-3 py-1.5 rounded-lg">
            <label class="flex items-center gap-2 text-sm cursor-pointer flex-1">
                <input type="checkbox" ${isViewer ? "disabled" : ""} ${s.is_completed ? "checked" : ""} onchange="toggleSubtask('${s.id}', this.checked)" class="rounded text-teal-700">
                <span class="${s.is_completed ? "line-through text-slate-400" : "text-slate-800"}">${escapeHtml(s.title)}</span>
            </label>
            ${isViewer ? "" : `<button onclick="deleteSubtask('${s.id}')" class="text-xs text-slate-400 hover:text-rose-600">&times;</button>`}
        </div>
    `).join("");
}

async function addSubtask() {
    const inp = document.getElementById("new-subtask-input");
    const title = inp.value.trim();
    if (!title || !currentTaskId) return;
    inp.value = "";
    await fetch(`/api/tasks/${currentTaskId}/subtasks`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title })
    });
    openTaskDetail(currentTaskId);
}

async function toggleSubtask(id, is_completed) {
    await fetch(`/api/subtasks/${id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ is_completed })
    });
    openTaskDetail(currentTaskId);
}

async function deleteSubtask(id) {
    await fetch(`/api/subtasks/${id}`, { method: "DELETE" });
    openTaskDetail(currentTaskId);
}

// --- Attachments & External Links ---
function toggleAddLinkBox() {
    document.getElementById("add-link-box").classList.toggle("hidden");
}

async function addExternalLink() {
    if (!currentTaskId) return;
    const url = document.getElementById("new-link-url").value.trim();
    const title = document.getElementById("new-link-name").value.trim();
    if (!url) {
        alert("Vui lòng dán đường link vào!");
        return;
    }
    const res = await fetch(`/api/tasks/${currentTaskId}/links`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url, title })
    });
    if (res.ok) {
        document.getElementById("new-link-url").value = "";
        document.getElementById("new-link-name").value = "";
        openTaskDetail(currentTaskId);
    } else {
        const err = await res.json().catch(() => ({}));
        alert(err.error || "Không thể gắn link!");
    }
}

function renderAttachments(items, isViewer) {
    const box = document.getElementById("attachments-list");
    if (!items.length) {
        box.innerHTML = `<p class="text-xs text-slate-400">Chưa có văn bản, liên kết hay tệp đính kèm nào</p>`;
        return;
    }
    const isAdmin = myRole === "owner" || myRole === "admin";
    box.innerHTML = items.map((a) => {
        const isLink = a.file_path === "__EXTERNAL_LINK__";
        const icon = isLink ? "🔗" : "📄";
        const safeUrl = (a.file_url || "").startsWith("http") ? escapeHtml(a.file_url) : "#";
        const canDelete = !isViewer && (isAdmin || a.uploader_id === currentUserId);
        return `
        <div class="flex items-center justify-between gap-2 bg-slate-50 px-3 py-2 rounded-lg border border-slate-200">
            <a href="${safeUrl}" target="_blank" rel="noopener noreferrer" class="text-teal-800 font-semibold hover:underline truncate flex-1">
                ${icon} ${escapeHtml(a.file_name)}
            </a>
            <div class="flex items-center gap-2 shrink-0">
                <a href="${safeUrl}" target="_blank" rel="noopener noreferrer" class="text-xs font-semibold px-2.5 py-1 bg-white border border-teal-300 text-teal-800 rounded-md hover:bg-teal-50">
                    👁 Xem / Tải
                </a>
                ${canDelete ? `<button onclick="deleteAttachment('${a.id}')" class="text-xs text-rose-600 hover:underline">Xóa</button>` : ""}
            </div>
        </div>`;
    }).join("");
}

async function uploadAttachment(inputEl) {
    if (!inputEl.files.length || !currentTaskId) return;
    const fd = new FormData();
    fd.append("file", inputEl.files[0]);
    const res = await fetch(`/api/tasks/${currentTaskId}/attachments`, { method: "POST", body: fd });
    inputEl.value = "";
    if (res.ok) openTaskDetail(currentTaskId);
    else alert("Lỗi tải tệp lên!");
}

async function deleteAttachment(id) {
    const res = await fetch(`/api/attachments/${id}`, { method: "DELETE" });
    if (res.ok) openTaskDetail(currentTaskId);
    else {
        const err = await res.json().catch(() => ({}));
        alert(err.error || "Bạn chỉ được xóa tệp hoặc link do chính mình tải lên!");
    }
}

// --- Comments & Logs ---
function renderComments(items) {
    const box = document.getElementById("comments-list");
    if (!items.length) {
        box.innerHTML = `<p class="text-xs text-slate-400">Chưa có trao đổi nào</p>`;
        return;
    }
    box.innerHTML = items.map((c) => `
        <div class="bg-slate-50 p-2.5 rounded-xl text-sm">
            <div class="flex items-center justify-between text-xs text-slate-500 mb-0.5">
                <span class="font-semibold text-slate-800">${escapeHtml(c.profiles?.full_name || "Thành viên")}</span>
                <span>${(c.created_at || "").slice(0, 16).replace("T", " ")}</span>
            </div>
            <p class="text-slate-700">${linkifyText(c.content)}</p>
        </div>
    `).join("");
}

async function addComment() {
    const inp = document.getElementById("new-comment-input");
    const content = inp.value.trim();
    if (!content || !currentTaskId) return;
    inp.value = "";
    await fetch(`/api/tasks/${currentTaskId}/comments`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content })
    });
    openTaskDetail(currentTaskId);
}

function renderLogs(items) {
    const box = document.getElementById("logs-list");
    box.innerHTML = items.map((l) => `
        <div>• <b>${escapeHtml(l.profiles?.full_name || "Ai đó")}</b>: ${escapeHtml(l.action)} (${(l.created_at || "").slice(0, 16).replace("T", " ")})</div>
    `).join("") || "<div>Chưa có nhật ký</div>";
}

// ==========================================
// 6. THÀNH VIÊN (GỢI Ý TÌM THEO MÃ MÔN/LỚP & TÍCH CHỌN)
// ==========================================
function openMembersModal() {
    const m = document.getElementById("members-modal");
    m.classList.remove("hidden"); m.classList.add("flex");
}
function closeMembersModal() {
    const m = document.getElementById("members-modal");
    m.classList.add("hidden"); m.classList.remove("flex");
}

function filterMemberPicker() {
    const inp = document.getElementById("member-picker-search");
    if (!inp) return;
    const q = inp.value.toLowerCase().trim();
    document.querySelectorAll(".member-picker-item").forEach((el) => {
        const text = el.dataset.search || "";
        el.classList.toggle("hidden", q && !text.includes(q));
    });
}

function toggleAllMemberPicker(checked) {
    document.querySelectorAll(".member-picker-item:not(.hidden) .member-picker-checkbox").forEach((cb) => {
        cb.checked = checked;
    });
    updateSelectedMemberCount();
}

function updateSelectedMemberCount() {
    const count = document.querySelectorAll(".member-picker-checkbox:checked").length;
    const span = document.getElementById("selected-member-count");
    if (span) span.textContent = count;
}

function copyJoinCode() {
    if (!cfg.joinCode) return;
    navigator.clipboard.writeText(cfg.joinCode).then(() => {
        alert(`Đã copy mã tham gia: ${cfg.joinCode}\nBạn chỉ cần dán mã này vào nhóm Zalo để GV/HS tự vào nhóm!`);
    });
}

async function regenerateJoinCode() {
    const res = await fetch(`/api/projects/${projectId}/join-code`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "regenerate" })
    });
    if (res.ok) location.reload();
}

async function toggleJoinEnabled(val) {
    const res = await fetch(`/api/projects/${projectId}/join-code`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "toggle", join_enabled: val })
    });
    if (res.ok) location.reload();
}

const inviteForm = document.getElementById("invite-member-form");
if (inviteForm) {
    inviteForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const userIds = Array.from(document.querySelectorAll(".member-picker-checkbox:checked")).map((cb) => cb.value);
        if (!userIds.length) {
            alert("Vui lòng tích chọn ít nhất 1 người ở danh sách trên!");
            return;
        }
        const role = document.getElementById("invite-role").value;
        const res = await fetch(`/api/projects/${projectId}/members`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ user_ids: userIds, role })
        });
        const data = await res.json();
        if (res.ok) location.reload();
        else alert(data.error || "Không thể thêm thành viên");
    });
}

async function removeMember(userId) {
    if (!confirm("Xóa thành viên này khỏi nhóm?")) return;
    const res = await fetch(`/api/projects/${projectId}/members/${userId}`, { method: "DELETE" });
    if (res.ok) location.reload();
}

// ==========================================
// 7. SUPABASE REALTIME ĐỒNG BỘ TỨC THỜI
// ==========================================
function initRealtime() {
    if (!window.supabase || !cfg.supabaseUrl || !cfg.supabaseKey) return;
    try {
        const sb = window.supabase.createClient(cfg.supabaseUrl, cfg.supabaseKey);
        if (cfg.accessToken) sb.realtime.setAuth(cfg.accessToken);

        sb.channel(`proj-${projectId}`)
            .on("postgres_changes", { event: "*", schema: "public", table: "tasks", filter: `project_id=eq.${projectId}` }, () => {
                if (!currentTaskId && !isDragging) location.reload();
            })
            .on("postgres_changes", { event: "INSERT", schema: "public", table: "comments" }, () => {
                if (currentTaskId) openTaskDetail(currentTaskId);
            })
            .subscribe();
    } catch (e) {
        console.warn("Realtime init skip:", e);
    }
}

document.addEventListener("DOMContentLoaded", () => {
    initKanban();
    initRealtime();

    const params = new URLSearchParams(window.location.search);
    const taskParam = params.get("task");
    if (taskParam) openTaskDetail(taskParam);
});