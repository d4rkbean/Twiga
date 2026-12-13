"""Expenses to come: committed (paid, not debited) and forecast (not paid yet)."""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from backend import crud, upcoming
from backend.budget_month import period_containing
from backend.database import SessionLocal
from backend.dates import shift_month
from backend.models import PendingCheck, Transaction

HX = {"HX-Request": "true"}


@pytest.fixture
def db(demo):
    """A session whose payments and operations created by the test are removed after it."""
    with SessionLocal() as session:
        checks = {row.id for row in session.query(PendingCheck.id)}
        operations = {row.id for row in session.query(Transaction.id)}
        yield session
        session.rollback()
        session.query(PendingCheck).filter(PendingCheck.id.not_in(checks)).delete(synchronize_session=False)
        session.query(Transaction).filter(Transaction.id.not_in(operations)).delete(synchronize_session=False)
        session.commit()


def add(db, demo, **fields):
    from backend.models import Account, Category

    values = {
        "amount": Decimal("60"),
        "issued_date": date.today(),
        "category": db.get(Category, demo["category_id"]),
        "account": db.get(Account, demo["account_id"]),
        "payment_method": "wero",
        "recipient": "Upcoming test",
    }
    values.update(fields)
    return crud.create_pending_check(db, **values)


def operation(db, demo, when, amount="-60", label="VIR WERO XYZ"):
    transaction = Transaction(
        date=when, label=label, raw_label=label, amount=Decimal(amount), account_id=demo["account_id"], validated=False
    )
    db.add(transaction)
    db.commit()
    return transaction


def current_month(db):
    return period_containing(date.today(), crud.get_budget_start_day(db)).month


def test_a_payment_planned_later_still_matches_when_it_is_debited(db, demo):
    expected = date.today() + timedelta(days=60)
    check = add(db, demo, planned_date=expected)

    assert crud.match_pending_checks(db, [operation(db, demo, date.today() + timedelta(days=2))]) == []
    assert len(crud.match_pending_checks(db, [operation(db, demo, expected + timedelta(days=3))])) == 1
    assert check.matched_transaction_id is not None


def test_a_forecast_is_never_matched_and_does_not_count_as_waiting(db, demo):
    add(db, demo, is_forecast=True, account=None, payment_method=None, planned_date=date.today())

    assert crud.match_pending_checks(db, [operation(db, demo, date.today())]) == []
    assert all(not check.is_forecast for check in crud.get_outstanding_pending_checks(db))


def test_the_month_counts_what_is_due_and_what_is_late_but_not_an_old_forecast(db, demo):
    before = upcoming.build_month(db)
    last_month = shift_month(current_month(db), -1).replace(day=20)
    next_month = shift_month(current_month(db), 1).replace(day=20)

    add(db, demo, amount=Decimal("10"), issued_date=last_month)
    add(db, demo, amount=Decimal("20"), planned_date=next_month)
    add(db, demo, amount=Decimal("40"), is_forecast=True, account=None, planned_date=date.today())
    add(db, demo, amount=Decimal("80"), is_forecast=True, account=None, planned_date=last_month)

    after = upcoming.build_month(db)
    assert after.committed - before.committed == Decimal("10")
    assert after.forecast - before.forecast == Decimal("40")
    assert sorted(item.amount for item in after.late if item.check.recipient == "Upcoming test") == [10, 80]


def test_a_forecast_is_created_postponed_then_engaged(db, demo, clients):
    month = shift_month(current_month(db), 2)
    response = clients["admin"].post("/checks/create", headers=HX, data={
        "kind": "forecast", "amount": "150,00", "planned_month": month.strftime("%Y-%m"),
        "category_id": demo["category_id"], "recipient": "Birthday test",
    })
    assert response.status_code == 200 and "Birthday test" in response.text
    check = db.query(PendingCheck).filter_by(recipient="Birthday test").one()
    assert check.is_forecast and check.account_id is None and check.amount == Decimal("-150")

    clients["admin"].post(f"/checks/{check.id}/postpone", headers=HX)
    db.refresh(check)
    assert check.planned_date.replace(day=1) == shift_month(month, 1)

    clients["admin"].post(f"/checks/{check.id}/engage", headers=HX, data={
        "amount": "140", "account_id": demo["account_id"], "check_number": "0009999",
    })
    db.refresh(check)
    assert not check.is_forecast and check.amount == Decimal("-140") and check.planned_date is None


def test_the_user_can_point_at_the_debit_the_import_missed(db, demo, clients):
    check = add(db, demo, amount=Decimal("61.50"))
    debit = operation(db, demo, date.today(), amount="-61.50", label="UNREADABLE")

    assert f"/checks/{check.id}/link/{debit.id}" in clients["admin"].get("/checks").text
    assert clients["admin"].post(f"/checks/{check.id}/link/{debit.id}", headers=HX).status_code == 200
    db.refresh(check)
    db.refresh(debit)
    assert check.matched_transaction_id == debit.id and debit.validated and debit.category_id == check.category_id


def test_a_reader_cannot_act_on_them(db, demo, clients):
    check = add(db, demo)
    for path in (f"/checks/{check.id}/postpone", f"/checks/{check.id}/link/1"):
        assert clients["viewer"].post(path, headers=HX).status_code == 403


def test_my_month_shows_them_in_both_interfaces(db, demo, clients, variant):
    add(db, demo, recipient="Club test")
    add(db, demo, recipient="Cinema test", is_forecast=True, account=None, planned_date=date.today())
    add(db, demo, recipient="Old test", issued_date=shift_month(current_month(db), -1))

    page = clients["admin"].get("/cap/mid").text
    for text in ("Club test", "Cinema test", "gauge-committed", "gauge-forecast", "Old test"):
        assert text in page, text
    assert "Upcoming" not in clients["admin"].get("/checks").text.split("<body")[0]


def test_the_backup_keeps_forecasts_and_planned_dates(db, demo):
    from backend.export import build_full_export
    from backend.restore import _pending_check_fields

    check = add(db, demo, is_forecast=True, account=None, planned_date=date.today())
    row = next(r for r in build_full_export(db)["pending_checks"] if r["id"] == check.id)
    fields = _pending_check_fields(row)
    assert fields["is_forecast"] and fields["account_id"] is None and fields["planned_date"] == date.today()
