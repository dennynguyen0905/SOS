"""Cảnh báo reviewing/confirmed tính là đã tiếp nhận (is_acknowledged = true).

Chỉ sửa dữ liệu: trước đây "Xác nhận" vẫn tính là chưa xử lý nên số "chưa xử lý"
không giảm sau thao tác của operator. Xem ACKNOWLEDGED_STATUSES trong config.py.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "UPDATE alerts SET is_acknowledged = TRUE "
        "WHERE status IN ('reviewing', 'confirmed') AND is_acknowledged = FALSE"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE alerts SET is_acknowledged = FALSE "
        "WHERE status IN ('reviewing', 'confirmed')"
    )
