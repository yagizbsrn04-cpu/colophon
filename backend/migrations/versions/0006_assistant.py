"""Answers: what a message says about its sources."""

from pathlib import Path

from alembic import op

revision, down_revision = "0006", "0005"


def _run(name: str) -> None:
    op.get_bind().connection.driver_connection.execute(  # type: ignore[union-attr]
        (Path(__file__).parents[1] / "sql" / name).read_text(encoding="utf-8")
    )


def upgrade() -> None:
    _run("0006_up.sql")


def downgrade() -> None:
    _run("0006_down.sql")
