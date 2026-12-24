import json
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from .access import Access


async def record(
    c: AsyncConnection, access: Access, action: str, target_type: str, target_id: UUID, /, **detail: Any
) -> None:
    """Written in the transaction of the change, so neither exists without the other."""
    await c.execute(
        text(
            "INSERT INTO audit_log (org_id, actor_id, action, target_type, target_id, detail)"
            " VALUES (:org, :actor, :action, :type, :target, CAST(:detail AS jsonb))"
        ),
        {
            "org": access.context.org_id,
            "actor": access.user_id,
            "action": action,
            "type": target_type,
            "target": target_id,
            "detail": json.dumps(detail),
        },
    )
