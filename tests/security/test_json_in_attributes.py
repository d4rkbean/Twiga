"""JSON put in HTML attributes by the tojson filter cannot end the attribute."""

from datetime import date
from decimal import Decimal

import pytest

from backend.database import SessionLocal
from backend.models import ReceiptItem, Transaction
from backend.templating import tojson_filter

PAYLOAD = "'x-init=alert(1) x='"


def test_tojson_escapes_every_character_that_ends_an_attribute_or_a_script():
    rendered = str(tojson_filter({"label": "a'b<c>d&e"}))
    for character in "'<>&":
        assert character not in rendered.split(":", 1)[1]
    assert rendered == '{"label": "a\\u0027b\\u003cc\\u003ed\\u0026e"}'


@pytest.fixture
def stored_payload(security_data):
    """A shelf code written straight in the database (e.g. by an old backup)."""
    with SessionLocal() as db:
        transaction = Transaction(
            date=date.today(),
            label="Hypermarket",
            raw_label="HYPERMARKET",
            amount=Decimal("-30.00"),
            account_id=security_data["account_id"],
            validated=True,
        )
        db.add(transaction)
        db.commit()
        db.add(ReceiptItem(transaction_id=transaction.id, label="Milk", amount=Decimal("-30.00"),
                           family=PAYLOAD, sort_order=0))
        db.commit()
        created = transaction.id
    yield
    with SessionLocal() as db:
        db.query(ReceiptItem).filter(ReceiptItem.transaction_id == created).delete()
        db.query(Transaction).filter(Transaction.id == created).delete()
        db.commit()


def test_a_stored_shelf_code_cannot_add_attributes_to_the_reports_chart(signed_in, stored_payload):
    response = signed_in["admin"].get("/reports")

    assert response.status_code == 200
    assert "\\u0027x-init=alert(1) x=\\u0027" in response.text
    assert PAYLOAD not in response.text
