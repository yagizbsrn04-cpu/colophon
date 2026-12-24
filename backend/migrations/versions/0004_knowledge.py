"""Knowledge management: write rights per knowledge base, processing details of versions."""

from pathlib import Path

from alembic import op

revision, down_revision = "0004", "0003"


def _run(name: str) -> None:
    op.get_bind().connection.driver_connection.execute(  # type: ignore[union-attr]
        (Path(__file__).parents[1] / "sql" / name).read_text(encoding="utf-8")
    )


def upgrade() -> None:
    _run("0004_up.sql")


def downgrade() -> None:
    _run("0004_down.sql")
