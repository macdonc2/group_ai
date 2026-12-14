"""Monthly count of paid web searches.

Imported from `persistence/__init__.py` so `Base.metadata.create_all` at startup creates the
table; there is no migration tool in this project, so this is a new table.

The paid search key is shared with another service, so chat may only use a fixed number of
searches a month (`SERPAPI_MONTHLY_CAP`). A search is counted before it is sent, in one
statement that refuses to pass the cap, so two turns at once cannot both take the last one.
"""

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Any

from sqlalchemy import Integer, String, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from agent_system.adapters.outbound.persistence.database import Base


class SearchUsageModel(Base):
    __tablename__ = "search_usage"

    month: Mapped[str] = mapped_column(String(7), primary_key=True)      # "2026-12", UTC
    provider: Mapped[str] = mapped_column(String(20), primary_key=True)  # "serpapi"
    count: Mapped[int] = mapped_column(Integer, default=0)


async def reserve_search(
    session_factory: Callable[[], AbstractAsyncContextManager[Any]], provider: str, month: str, cap: int,
) -> int | None:
    """Count one search against the month. Returns the new count, or None when the cap is reached."""
    if cap <= 0:
        return None
    under_cap = (
        update(SearchUsageModel)
        .where(SearchUsageModel.month == month, SearchUsageModel.provider == provider, SearchUsageModel.count < cap)
        .values(count=SearchUsageModel.count + 1)
    )
    current = select(SearchUsageModel.count).where(SearchUsageModel.month == month, SearchUsageModel.provider == provider)
    async with session_factory() as session:
        for _ in range(2):
            if (await session.execute(under_cap)).rowcount == 1:
                count = (await session.execute(current)).scalar_one()
                await session.commit()
                return count
            if (await session.execute(current)).scalar_one_or_none() is not None:
                await session.rollback()
                return None  # the row exists and is at the cap
            session.add(SearchUsageModel(month=month, provider=provider, count=1))
            try:
                await session.commit()
                return 1
            except IntegrityError:  # another turn made the month's row first; count against it
                await session.rollback()
    return None
