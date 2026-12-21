"""
Kết nối DB và quản lý session.

Khác bản cũ: KHÔNG còn `Base.metadata.create_all`. Cấu trúc DB do Alembic quản
lý, vì `create_all` không bao giờ thêm được cột mới vào bảng đã tồn tại —
đúng cái bẫy làm bản trước không migrate được (xem YEU-CAU-BACKEND §2.1).
"""
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from config import config

engine = create_async_engine(
    config.database_url,
    pool_size=5,
    max_overflow=10,
    pool_pre_ping=True,
)

AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_db():
    """Dependency của FastAPI: một session cho mỗi request."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
