import os
import psycopg2
from dotenv import load_dotenv

# Đọc biến môi trường từ file .env trên máy
load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

if not DATABASE_URL:
    raise ValueError("Lỗi: Chưa tìm thấy DATABASE_URL trong file .env!")

def init_database():
    with open("schema.sql", "r", encoding="utf-8") as file:
        sql_script = file.read()

    print("Đang kết nối tới Supabase PostgreSQL...")
    with psycopg2.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(sql_script)
    print("Thành công! Đã khởi tạo toàn bộ bảng, Trigger và RLS trên Supabase.")

if __name__ == "__main__":
    init_database()
