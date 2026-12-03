"""a writer names its records, so a record sent twice is written once

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-03 10:00:00.000000

Adds source_key, the writer's own name for a record, and source_digest, the digest of the record
as it was sent, with a unique index on the tenant and the key over the rows that carry one.
Existing rows get the empty default, which the integrity check expects of a field their audit
entries predate. No entry is rewritten.
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision: str = "0005"
down_revision: str | Sequence[str] | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TEXT = sqlmodel.sql.sqltypes.AutoString()
_KEYED = sa.text("source_key != ''")


def upgrade() -> None:
    with op.batch_alter_table("run_record", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("source_key", _TEXT, nullable=False, server_default="")
        )
        batch_op.add_column(
            sa.Column("source_digest", _TEXT, nullable=False, server_default="")
        )
        batch_op.create_index(
            "uq_run_record_tenant_source_key",
            ["tenant", "source_key"],
            unique=True,
            sqlite_where=_KEYED,
            postgresql_where=_KEYED,
        )


def downgrade() -> None:
    with op.batch_alter_table("run_record", schema=None) as batch_op:
        batch_op.drop_index("uq_run_record_tenant_source_key")
        batch_op.drop_column("source_digest")
        batch_op.drop_column("source_key")
