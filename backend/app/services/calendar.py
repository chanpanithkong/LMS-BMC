"""Business-day calendar helpers (FR-ORG-005, BR-CALC-004). Holidays come from the database, never code."""
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Iterable, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.org import HolidayCalendar


@dataclass
class BusinessCalendar:
    code: str = "NONE"
    weekend_days: set[int] = field(default_factory=lambda: {6, 7})
    holidays: dict[date, str] = field(default_factory=dict)
    confirmed_years: set[int] = field(default_factory=set)

    def is_business_day(self, d: date) -> bool:
        return d.isoweekday() not in self.weekend_days and d not in self.holidays

    def roll(self, d: date, convention: str = "FOLLOWING") -> date:
        """FOLLOWING / PRECEDING / MODIFIED_FOLLOWING / NONE."""
        if convention == "NONE" or self.is_business_day(d):
            return d
        if convention == "PRECEDING":
            step = -1
        else:
            step = 1
        cur = d
        while not self.is_business_day(cur):
            cur += timedelta(days=step)
        if convention == "MODIFIED_FOLLOWING" and cur.month != d.month:
            cur = d
            while not self.is_business_day(cur):
                cur -= timedelta(days=1)
        return cur

    def missing_years(self, dates: Iterable[date]) -> list[int]:
        """AT-ORG-01: years a schedule touches whose holiday list has not been confirmed."""
        return sorted({d.year for d in dates} - self.confirmed_years)


async def load_calendar(db: AsyncSession, code: Optional[str]) -> BusinessCalendar:
    if not code:
        code = "KH-DEFAULT"
    cal = (
        await db.execute(select(HolidayCalendar).options(selectinload(HolidayCalendar.holidays)).where(HolidayCalendar.code == code))
    ).scalar_one_or_none()
    if cal is None:
        return BusinessCalendar(code=code)
    return BusinessCalendar(
        code=cal.code,
        weekend_days=set(cal.weekend_days or []),
        holidays={h.holiday_date: h.name_en for h in cal.holidays},
        confirmed_years=set(cal.confirmed_years or []),
    )
