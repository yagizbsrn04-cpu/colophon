"""Baseline schema: 43 tables, row-level security and grants."""

from pathlib import Path

from alembic import op

revision, down_revision = "0001", None


def _run(name: str) -> None:
    # The driver connection takes several statements at once and leaves % and : alone.
    op.get_bind().connection.driver_connection.execute(  # type: ignore[union-attr]
        (Path(__file__).parents[1] / "sql" / name).read_text(encoding="utf-8")
    )


def upgrade() -> None:
    _run("0001_up.sql")


def downgrade() -> None:
    """Deletes all data. For development and tests only."""
    _run("0001_down.sql")
