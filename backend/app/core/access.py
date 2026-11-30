"""How long an account can add and change data.

An account has a paid-until date, a grace length and what granted them. Every
reader (the write gate, banners, reminders, storage) asks `access_state` rather
than working it out again, so they cannot disagree about one account.

No database imports: these are the rules on their own.
"""

import enum
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

# The business day, whatever timezone the server runs in.
NAIROBI = ZoneInfo("Africa/Nairobi")

GRACE_NONE = 0
GRACE_AFTER_PAYMENT = 7
GRACE_AFTER_GIFT = 14


class AccessSource(str, enum.Enum):
    """What granted the current date."""

    TRIAL = "trial"
    PAYMENT = "payment"
    GIFT = "gift"


class AccessState(str, enum.Enum):
    TRIAL = "trial"
    PAID = "paid"
    GIFT = "gift"
    GRACE = "grace"
    READ_ONLY = "read_only"


_RUNNING = {
    AccessSource.TRIAL: AccessState.TRIAL,
    AccessSource.PAYMENT: AccessState.PAID,
    AccessSource.GIFT: AccessState.GIFT,
}


def nairobi_date(moment: datetime) -> date:
    return moment.astimezone(NAIROBI).date()


def today_nairobi() -> date:
    return datetime.now(NAIROBI).date()


def access_state(source: AccessSource, until: date | None, grace_days: int, today: date) -> AccessState:
    """`until` is the last working day; None means there is no end."""
    if until is None or today <= until:
        return _RUNNING[source]
    if today <= until + timedelta(days=grace_days):
        return AccessState.GRACE
    return AccessState.READ_ONLY


def grace_ends_on(until: date | None, grace_days: int) -> date | None:
    """The last day of grace, when there is one."""
    if until is None or grace_days <= 0:
        return None
    return until + timedelta(days=grace_days)


def last_day_of_a_year_from(start: date) -> date:
    """The last day of the year that begins on `start`."""
    try:
        return start.replace(year=start.year + 1) - timedelta(days=1)
    except ValueError:  # 29 February
        return start.replace(year=start.year + 1, day=28)
