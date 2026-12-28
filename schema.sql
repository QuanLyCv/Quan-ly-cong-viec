-- ==========================================
-- 1. TẠO CÁC BẢNG DỮ LIỆU CHÍNH
-- ==========================================

-- Bảng hồ sơ người dùng (liên kết 1-1 với auth.users)
CREATE TABLE IF NOT EXISTS public.profiles (
    id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    email TEXT,
    full_name TEXT,
    avatar_url TEXT,
    role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('admin', 'user')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Bảng dự án
CREATE TABLE IF NOT EXISTS public.projects (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL,
    description TEXT,
    owner_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Bảng thành viên dự án (bổ sung cho chức năng mời thành viên & phân quyền RLS)
CREATE TABLE IF NOT EXISTS public.project_members (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES public.projects(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    role TEXT NOT NULL DEFAULT 'member' CHECK (role IN ('owner', 'admin', 'member', 'viewer')),
    joined_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (project_id, user_id)
);

-- Bảng công việc (Tasks) - đã bổ sung position cho Kanban & created_by
CREATE TABLE IF NOT EXISTS public.tasks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES public.projects(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    description TEXT,
    status TEXT NOT NULL DEFAULT 'todo' CHECK (status IN ('todo', 'in_progress', 'review', 'done')),
    priority TEXT NOT NULL DEFAULT 'medium' CHECK (priority IN ('urgent', 'high', 'medium', 'low')),
    due_date TIMESTAMPTZ,
    position DOUBLE PRECISION NOT NULL DEFAULT 0,
    assignee_id UUID REFERENCES public.profiles(id) ON DELETE SET NULL,
    created_by UUID REFERENCES public.profiles(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Bảng công việc con (Subtasks)
CREATE TABLE IF NOT EXISTS public.subtasks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    task_id UUID NOT NULL REFERENCES public.tasks(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    is_completed BOOLEAN NOT NULL DEFAULT false,
    position DOUBLE PRECISION NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Bảng bình luận
CREATE TABLE IF NOT EXISTS public.comments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    task_id UUID NOT NULL REFERENCES public.tasks(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    content TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Bảng tệp đính kèm (bổ sung liên kết với Supabase Storage)
CREATE TABLE IF NOT EXISTS public.attachments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    task_id UUID NOT NULL REFERENCES public.tasks(id) ON DELETE CASCADE,
    comment_id UUID REFERENCES public.comments(id) ON DELETE CASCADE,
    uploader_id UUID REFERENCES public.profiles(id) ON DELETE SET NULL,
    file_name TEXT NOT NULL,
    file_path TEXT NOT NULL,
    file_url TEXT,
    file_size BIGINT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Bảng nhật ký hoạt động (bổ sung theo Hình 1 & Mô-đun 6)
CREATE TABLE IF NOT EXISTS public.activity_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES public.projects(id) ON DELETE CASCADE,
    task_id UUID REFERENCES public.tasks(id) ON DELETE CASCADE,
    user_id UUID REFERENCES public.profiles(id) ON DELETE SET NULL,
    action TEXT NOT NULL,
    old_value JSONB,
    new_value JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ==========================================
-- 2. TẠO INDEX GIÚP TRUY VẤN NHANH
-- ==========================================
CREATE INDEX IF NOT EXISTS idx_tasks_project_id ON public.tasks(project_id);
CREATE INDEX IF NOT EXISTS idx_tasks_assignee_id ON public.tasks(assignee_id);
CREATE INDEX IF NOT EXISTS idx_tasks_status_due ON public.tasks(status, due_date);
CREATE INDEX IF NOT EXISTS idx_subtasks_task_id ON public.subtasks(task_id);
CREATE INDEX IF NOT EXISTS idx_comments_task_id ON public.comments(task_id);
CREATE INDEX IF NOT EXISTS idx_activity_logs_project_id ON public.activity_logs(project_id);

-- ==========================================
-- 3. TRIGGER TỰ ĐỘNG HÓA
-- ==========================================

-- Tự động tạo profile khi có user mới đăng ký trên Supabase Auth
CREATE OR REPLACE FUNCTION public.handle_new_user()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public
AS $$
BEGIN
    INSERT INTO public.profiles (id, email, full_name, avatar_url)
    VALUES (
        NEW.id,
        NEW.email,
        COALESCE(NEW.raw_user_meta_data->>'full_name', split_part(NEW.email, '@', 1)),
        NEW.raw_user_meta_data->>'avatar_url'
    )
    ON CONFLICT (id) DO NOTHING;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
CREATE TRIGGER on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW EXECUTE FUNCTION public.handle_new_user();

-- Tự động thêm người tạo dự án vào bảng project_members với vai trò 'owner'
CREATE OR REPLACE FUNCTION public.handle_new_project()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER SET search_path = public
AS $$
BEGIN
    INSERT INTO public.project_members (project_id, user_id, role)
    VALUES (NEW.id, NEW.owner_id, 'owner')
    ON CONFLICT (project_id, user_id) DO NOTHING;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS on_project_created ON public.projects;
CREATE TRIGGER on_project_created
    AFTER INSERT ON public.projects
    FOR EACH ROW EXECUTE FUNCTION public.handle_new_project();

-- Tự động cập nhật cột updated_at khi sửa dữ liệu
CREATE OR REPLACE FUNCTION public.set_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_profiles_updated ON public.profiles;
CREATE TRIGGER trg_profiles_updated BEFORE UPDATE ON public.profiles FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

DROP TRIGGER IF EXISTS trg_projects_updated ON public.projects;
CREATE TRIGGER trg_projects_updated BEFORE UPDATE ON public.projects FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

DROP TRIGGER IF EXISTS trg_tasks_updated ON public.tasks;
CREATE TRIGGER trg_tasks_updated BEFORE UPDATE ON public.tasks FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

DROP TRIGGER IF EXISTS trg_comments_updated ON public.comments;
CREATE TRIGGER trg_comments_updated BEFORE UPDATE ON public.comments FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

-- ==========================================
-- 4. BẢO MẬT ROW LEVEL SECURITY (RLS)
-- ==========================================

-- Hàm kiểm tra thành viên dự án (tránh lỗi đệ quy RLS)
CREATE OR REPLACE FUNCTION public.is_project_member(p_project_id UUID)
RETURNS BOOLEAN
LANGUAGE sql
SECURITY DEFINER SET search_path = public
STABLE
AS $$
    SELECT EXISTS (
        SELECT 1 FROM public.project_members
        WHERE project_id = p_project_id AND user_id = auth.uid()
    ) OR EXISTS (
        SELECT 1 FROM public.projects
        WHERE id = p_project_id AND owner_id = auth.uid()
    );
$$;

CREATE OR REPLACE FUNCTION public.is_project_admin(p_project_id UUID)
RETURNS BOOLEAN
LANGUAGE sql
SECURITY DEFINER SET search_path = public
STABLE
AS $$
    SELECT EXISTS (
        SELECT 1 FROM public.project_members
        WHERE project_id = p_project_id AND user_id = auth.uid() AND role IN ('owner', 'admin')
    ) OR EXISTS (
        SELECT 1 FROM public.projects
        WHERE id = p_project_id AND owner_id = auth.uid()
    );
$$;

-- Bật RLS cho tất cả các bảng
ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.projects ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.project_members ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.tasks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.subtasks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.comments ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.attachments ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.activity_logs ENABLE ROW LEVEL SECURITY;

-- Policy cho profiles
DROP POLICY IF EXISTS "Xem profile nguoi dung da dang nhap" ON public.profiles;
CREATE POLICY "Xem profile nguoi dung da dang nhap" ON public.profiles
    FOR SELECT TO authenticated USING (true);

DROP POLICY IF EXISTS "Tu sua profile cua minh" ON public.profiles;
CREATE POLICY "Tu sua profile cua minh" ON public.profiles
    FOR UPDATE TO authenticated USING (auth.uid() = id) WITH CHECK (auth.uid() = id);

-- Policy cho projects
DROP POLICY IF EXISTS "Thanh vien duoc xem du an" ON public.projects;
CREATE POLICY "Thanh vien duoc xem du an" ON public.projects
    FOR SELECT TO authenticated USING (public.is_project_member(id));

DROP POLICY IF EXISTS "Nguoi dung duoc tao du an" ON public.projects;
CREATE POLICY "Nguoi dung duoc tao du an" ON public.projects
    FOR INSERT TO authenticated WITH CHECK (auth.uid() = owner_id);

DROP POLICY IF EXISTS "Admin hoac Owner duoc sua du an" ON public.projects;
CREATE POLICY "Admin hoac Owner duoc sua du an" ON public.projects
    FOR UPDATE TO authenticated USING (public.is_project_admin(id));

DROP POLICY IF EXISTS "Owner duoc xoa du an" ON public.projects;
CREATE POLICY "Owner duoc xoa du an" ON public.projects
    FOR DELETE TO authenticated USING (auth.uid() = owner_id);

-- Policy cho project_members
DROP POLICY IF EXISTS "Thanh vien duoc xem danh sach nhom" ON public.project_members;
CREATE POLICY "Thanh vien duoc xem danh sach nhom" ON public.project_members
    FOR SELECT TO authenticated USING (public.is_project_member(project_id));

DROP POLICY IF EXISTS "Admin duoc moi hoac sua thanh vien" ON public.project_members;
CREATE POLICY "Admin duoc moi hoac sua thanh vien" ON public.project_members
    FOR ALL TO authenticated USING (public.is_project_admin(project_id)) WITH CHECK (public.is_project_admin(project_id));

-- Policy cho tasks
DROP POLICY IF EXISTS "Thanh vien duoc thao tac tasks" ON public.tasks;
CREATE POLICY "Thanh vien duoc thao tac tasks" ON public.tasks
    FOR ALL TO authenticated
    USING (public.is_project_member(project_id))
    WITH CHECK (public.is_project_member(project_id));

-- Policy cho subtasks
DROP POLICY IF EXISTS "Thanh vien duoc thao tac subtasks" ON public.subtasks;
CREATE POLICY "Thanh vien duoc thao tac subtasks" ON public.subtasks
    FOR ALL TO authenticated
    USING (EXISTS (SELECT 1 FROM public.tasks t WHERE t.id = task_id AND public.is_project_member(t.project_id)))
    WITH CHECK (EXISTS (SELECT 1 FROM public.tasks t WHERE t.id = task_id AND public.is_project_member(t.project_id)));

-- Policy cho comments
DROP POLICY IF EXISTS "Thanh vien duoc xem va binh luan" ON public.comments;
CREATE POLICY "Thanh vien duoc xem va binh luan" ON public.comments
    FOR SELECT TO authenticated
    USING (EXISTS (SELECT 1 FROM public.tasks t WHERE t.id = task_id AND public.is_project_member(t.project_id)));

DROP POLICY IF EXISTS "Thanh vien duoc tao comment" ON public.comments;
CREATE POLICY "Thanh vien duoc tao comment" ON public.comments
    FOR INSERT TO authenticated
    WITH CHECK (auth.uid() = user_id AND EXISTS (SELECT 1 FROM public.tasks t WHERE t.id = task_id AND public.is_project_member(t.project_id)));

DROP POLICY IF EXISTS "Chu comment duoc sua hoac xoa" ON public.comments;
CREATE POLICY "Chu comment duoc sua hoac xoa" ON public.comments
    FOR ALL TO authenticated USING (auth.uid() = user_id);

-- Policy cho attachments
DROP POLICY IF EXISTS "Thanh vien duoc thao tac attachments" ON public.attachments;
CREATE POLICY "Thanh vien duoc thao tac attachments" ON public.attachments
    FOR ALL TO authenticated
    USING (EXISTS (SELECT 1 FROM public.tasks t WHERE t.id = task_id AND public.is_project_member(t.project_id)))
    WITH CHECK (EXISTS (SELECT 1 FROM public.tasks t WHERE t.id = task_id AND public.is_project_member(t.project_id)));

-- Policy cho activity_logs
DROP POLICY IF EXISTS "Thanh vien duoc xem va ghi log" ON public.activity_logs;
CREATE POLICY "Thanh vien duoc xem va ghi log" ON public.activity_logs
    FOR ALL TO authenticated
    USING (public.is_project_member(project_id))
    WITH CHECK (public.is_project_member(project_id));

-- ==========================================
-- 5. BẬT REALTIME CHO CÁC BẢNG CẦN ĐỒNG BỘ
-- ==========================================
DO $$
BEGIN
    ALTER PUBLICATION supabase_realtime ADD TABLE public.tasks;
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$
BEGIN
    ALTER PUBLICATION supabase_realtime ADD TABLE public.subtasks;
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$
BEGIN
    ALTER PUBLICATION supabase_realtime ADD TABLE public.comments;
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$
BEGIN
    ALTER PUBLICATION supabase_realtime ADD TABLE public.activity_logs;
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;
DROP POLICY IF EXISTS "Thanh vien duoc xem du an" ON public.projects;
CREATE POLICY "Thanh vien duoc xem du an" ON public.projects
    FOR SELECT TO authenticated
    USING (owner_id = auth.uid() OR public.is_project_member(id));

DROP POLICY IF EXISTS "Nguoi dung duoc tao du an" ON public.projects;
CREATE POLICY "Nguoi dung duoc tao du an" ON public.projects
    FOR INSERT TO authenticated
    WITH CHECK (auth.uid() = owner_id);