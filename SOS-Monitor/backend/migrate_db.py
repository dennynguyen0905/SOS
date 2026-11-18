import asyncio
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import create_engine, MetaData
from sqlalchemy.orm import sessionmaker
import sqlite3

import os
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SQLITE_URL = f"sqlite:///{BASE_DIR}/sos_monitor.db"
POSTGRES_URL = "postgresql+psycopg2://postgres:postgres@localhost:5432/sosalert"

def migrate():
    print("Bắt đầu migrate từ SQLite sang PostgreSQL...")
    sqlite_engine = create_engine(SQLITE_URL)
    pg_engine = create_engine(POSTGRES_URL)
    
    metadata = MetaData()
    # Phản chiếu (reflect) cấu trúc bảng từ SQLite
    metadata.reflect(bind=sqlite_engine)
    
    # Tạo bảng trên PostgreSQL
    print("Tạo các bảng trên PostgreSQL...")
    metadata.create_all(bind=pg_engine)
    
    # Copy dữ liệu
    with sqlite_engine.connect() as sq_conn, pg_engine.begin() as pg_conn:
        for table in metadata.sorted_tables:
            print(f"Đang copy dữ liệu bảng: {table.name}...")
            # Lấy toàn bộ dữ liệu
            records = sq_conn.execute(table.select()).fetchall()
            if records:
                # Chuyển đổi Row thành list các dict
                data = [dict(zip(table.columns.keys(), row)) for row in records]
                pg_conn.execute(table.insert(), data)
                print(f"  -> Đã copy {len(records)} dòng.")
            else:
                print("  -> Bảng trống.")
                
    print("Migrate thành công!")

if __name__ == "__main__":
    migrate()
