"""SQLAlchemy repository for the Scam Calls mode.

Every method takes the owner's `user_id` and puts it in the WHERE clause, so a valid id from
another account finds nothing. Deletes are explicit (lookups, then items, then the call)
rather than relying on the database's cascade, which SQLite does not enforce by default.
"""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from agent_system.adapters.outbound.persistence.scam_models import (
    ScamCallModel,
    ScamItemModel,
    ScamLookupModel,
    ScamPeopleSearchLogModel,
)


class SQLAlchemyScamRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # ---- calls ----------------------------------------------------------------------------

    async def call(self, call_id: str, user_id: str) -> ScamCallModel | None:
        stmt = select(ScamCallModel).where(ScamCallModel.id == call_id, ScamCallModel.user_id == user_id)
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def calls(self, user_id: str, limit: int = 200) -> list[ScamCallModel]:
        stmt = (select(ScamCallModel).where(ScamCallModel.user_id == user_id)
                .order_by(ScamCallModel.created_at.desc()).limit(limit))
        return list((await self._session.execute(stmt)).scalars())

    async def add_call(self, user_id: str, **fields: object) -> ScamCallModel:
        now = datetime.utcnow()
        row = ScamCallModel(id=str(uuid4()), user_id=user_id, created_at=now, updated_at=now, **fields)
        self._session.add(row)
        await self._session.flush()
        return row

    async def delete_call(self, call_id: str, user_id: str) -> bool:
        row = await self.call(call_id, user_id)
        if row is None:
            return False
        item_ids = select(ScamItemModel.id).where(ScamItemModel.call_id == call_id, ScamItemModel.user_id == user_id)
        await self._session.execute(delete(ScamLookupModel).where(
            ScamLookupModel.item_id.in_(item_ids), ScamLookupModel.user_id == user_id))
        await self._session.execute(delete(ScamItemModel).where(
            ScamItemModel.call_id == call_id, ScamItemModel.user_id == user_id))
        await self._session.delete(row)
        return True

    # ---- items ----------------------------------------------------------------------------

    async def items(self, call_id: str, user_id: str) -> list[ScamItemModel]:
        stmt = (select(ScamItemModel).where(ScamItemModel.call_id == call_id, ScamItemModel.user_id == user_id)
                .order_by(ScamItemModel.created_at, ScamItemModel.kind))
        return list((await self._session.execute(stmt)).scalars())

    async def item(self, item_id: str, user_id: str) -> ScamItemModel | None:
        stmt = select(ScamItemModel).where(ScamItemModel.id == item_id, ScamItemModel.user_id == user_id)
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def add_item(self, call_id: str, user_id: str, *, kind: str, role: str, value: str, origin: str,
                       quote: str | None = None) -> ScamItemModel | None:
        """Add an item unless the call already has it (same kind and value). Returns the new row or None."""
        stmt = select(ScamItemModel).where(ScamItemModel.call_id == call_id, ScamItemModel.user_id == user_id,
                                           ScamItemModel.kind == kind, ScamItemModel.value == value)
        if (await self._session.execute(stmt)).scalar_one_or_none() is not None:
            return None
        row = ScamItemModel(id=str(uuid4()), call_id=call_id, user_id=user_id, kind=kind, role=role, value=value,
                            origin=origin, quote=quote[:400] if quote else None, created_at=datetime.utcnow())
        self._session.add(row)
        await self._session.flush()
        return row

    async def delete_item(self, item_id: str, user_id: str) -> bool:
        row = await self.item(item_id, user_id)
        if row is None:
            return False
        await self._session.execute(delete(ScamLookupModel).where(
            ScamLookupModel.item_id == item_id, ScamLookupModel.user_id == user_id))
        await self._session.delete(row)
        return True

    # ---- lookups --------------------------------------------------------------------------

    async def lookups(self, item_ids: list[str], user_id: str) -> list[ScamLookupModel]:
        if not item_ids:
            return []
        stmt = (select(ScamLookupModel).where(ScamLookupModel.item_id.in_(item_ids), ScamLookupModel.user_id == user_id)
                .order_by(ScamLookupModel.created_at))
        return list((await self._session.execute(stmt)).scalars())

    async def lookup(self, lookup_id: str, user_id: str) -> ScamLookupModel | None:
        stmt = select(ScamLookupModel).where(ScamLookupModel.id == lookup_id, ScamLookupModel.user_id == user_id)
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def replace_lookup(self, item_id: str, user_id: str, *, provider: str, people: bool, status: str,
                             lines: list[str], data: dict, links: list[dict], cost_usd: float,
                             in_report: bool) -> ScamLookupModel:
        """Store a lookup's result, replacing an earlier result from the same provider for the item."""
        await self._session.execute(delete(ScamLookupModel).where(
            ScamLookupModel.item_id == item_id, ScamLookupModel.user_id == user_id,
            ScamLookupModel.provider == provider))
        row = ScamLookupModel(id=str(uuid4()), item_id=item_id, user_id=user_id, provider=provider, people=people,
                              status=status, lines=lines, data=data, links=links, cost_usd=cost_usd,
                              in_report=in_report, created_at=datetime.utcnow())
        self._session.add(row)
        await self._session.flush()
        return row

    # ---- the people-search log --------------------------------------------------------------

    async def log_people_search(self, user_id: str, *, call_id: str, number: str, role: str, provider: str,
                                status: str) -> None:
        self._session.add(ScamPeopleSearchLogModel(
            id=str(uuid4()), user_id=user_id, call_id=call_id, number=number, role=role, provider=provider,
            status=status, created_at=datetime.utcnow()))

    async def people_searches_since(self, user_id: str, since: datetime) -> int:
        stmt = select(func.count()).select_from(ScamPeopleSearchLogModel).where(
            ScamPeopleSearchLogModel.user_id == user_id, ScamPeopleSearchLogModel.created_at >= since,
            ScamPeopleSearchLogModel.status != "not_configured")
        return int((await self._session.execute(stmt)).scalar_one())

    async def people_search_log(self, user_id: str, limit: int = 100) -> list[ScamPeopleSearchLogModel]:
        stmt = (select(ScamPeopleSearchLogModel).where(ScamPeopleSearchLogModel.user_id == user_id)
                .order_by(ScamPeopleSearchLogModel.created_at.desc()).limit(limit))
        return list((await self._session.execute(stmt)).scalars())
