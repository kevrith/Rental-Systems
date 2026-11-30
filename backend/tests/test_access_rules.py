"""How long an account can add and change data.

One date, one grace length and what granted them decide it. Everything else
(the write gate, banners, reminders, storage) reads the state computed here.
"""

from datetime import UTC, date, datetime, timedelta

import pytest

from app.core.access import (
    AccessSource,
    AccessState,
    access_state,
    grace_ends_on,
    last_day_of_a_year_from,
    nairobi_date,
)

D = date(2027, 3, 10)


@pytest.mark.parametrize(
    ("source", "until", "grace", "today", "state"),
    [
        (AccessSource.TRIAL, D, 0, D, AccessState.TRIAL),
        (AccessSource.TRIAL, D, 0, D + timedelta(1), AccessState.READ_ONLY),
        (AccessSource.PAYMENT, D, 7, D, AccessState.PAID),
        (AccessSource.PAYMENT, D, 7, D + timedelta(1), AccessState.GRACE),
        (AccessSource.PAYMENT, D, 7, D + timedelta(7), AccessState.GRACE),
        (AccessSource.PAYMENT, D, 7, D + timedelta(8), AccessState.READ_ONLY),
        (AccessSource.GIFT, None, 14, D, AccessState.GIFT),
        (AccessSource.GIFT, D, 14, D, AccessState.GIFT),
        (AccessSource.GIFT, D, 14, D + timedelta(14), AccessState.GRACE),
        (AccessSource.GIFT, D, 14, D + timedelta(15), AccessState.READ_ONLY),
        # No end date never expires, which is how such a trial behaves today.
        (AccessSource.TRIAL, None, 0, D, AccessState.TRIAL),
    ],
)
def test_access_state(source, until, grace, today, state) -> None:
    assert access_state(source, until, grace, today) == state


def test_the_nairobi_date_is_used_not_the_utc_one() -> None:
    assert nairobi_date(datetime(2027, 3, 10, 23, 30, tzinfo=UTC)) == date(2027, 3, 11)


def test_a_year_from_a_date() -> None:
    assert last_day_of_a_year_from(date(2027, 3, 10)) == date(2028, 3, 9)
    assert last_day_of_a_year_from(date(2028, 2, 29)) == date(2029, 2, 28)


def test_grace_end() -> None:
    assert grace_ends_on(D, 14) == D + timedelta(14)
    assert grace_ends_on(D, 0) is None
    assert grace_ends_on(None, 14) is None
