"""One-off: correct invoices that billed unpaid months twice.

Run once per environment, after the code that stops carrying arrears into new
invoices is deployed and its migration has run. It also applies overpayments
that were recorded before then.

Usage (from `backend/`, with the venv active and `DATABASE_URL` pointing at the
target environment):

    python -m scripts.fix_carried_forward_balances            # preview only
    python -m scripts.fix_carried_forward_balances --apply    # write the changes

The preview rolls everything back. `--apply` also re-issues the changed invoice
PDFs, so against a remote database the R2 settings must be present too —
otherwise the new files would land on this machine and the app could not open
them. No message is sent to any tenant. Safe to run more than once.
"""

import argparse
import asyncio
import logging
import sys

from app.core.config import settings
from app.core.database import AsyncSessionLocal, engine
from app.services import balance_correction_service
from app.services.pdf_service import format_kes

LOCAL_HOSTS = {"localhost", "127.0.0.1", "postgres", "db"}


def report(corrections: list[balance_correction_service.TenancyCorrection]) -> None:
    for row in corrections:
        print(f"\n{row.tenant_name} - unit {row.unit_number} ({row.tenancy_reference})")
        print(f"  owes      KES {format_kes(row.owed_before)}  ->  KES {format_kes(row.owed_after)}")
        if row.credit_before or row.credit_after:
            print(f"  advance   KES {format_kes(row.credit_before)}  ->  KES {format_kes(row.credit_after)}")
        for change in row.invoices:
            print(
                f"  {change.reference}  total {format_kes(change.total_before)} -> "
                f"{format_kes(change.total_after)}, paid {format_kes(change.paid_before)} -> "
                f"{format_kes(change.paid_after)}"
            )
        for note in row.notes:
            print(f"  CHECK: {note}")

    before = sum(row.owed_before for row in corrections)
    after = sum(row.owed_after for row in corrections)
    print(f"\n{len(corrections)} tenancy(ies) affected")
    print(f"Owed across them: KES {format_kes(before)} -> KES {format_kes(after)}")


async def main(apply: bool) -> None:
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
    host = engine.url.host or "localhost"
    print(f"Database: {engine.url.database} on {host}")

    if apply and host not in LOCAL_HOSTS and not settings.r2_configured:
        sys.exit("Refusing to apply: this is a remote database but R2 storage is not configured.")

    async with AsyncSessionLocal() as db:
        corrections = await balance_correction_service.run(db, apply=apply)
    await engine.dispose()

    report(corrections)
    print("\nChanges saved." if apply else "\nPreview only - nothing was changed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="write the changes")
    asyncio.run(main(parser.parse_args().apply))
