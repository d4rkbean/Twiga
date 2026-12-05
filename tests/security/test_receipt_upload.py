"""Receipt PDFs: a size limit read in chunks, and pypdf 6 still reads a ticket."""

import io
from datetime import date
from decimal import Decimal

import pytest

from backend import crud
from backend.database import SessionLocal
from backend.models import ReceiptItem, Transaction


@pytest.fixture
def transaction_id(security_data):
    with SessionLocal() as db:
        transaction = Transaction(
            date=date.today(),
            label="Hypermarket",
            raw_label="HYPERMARKET",
            amount=Decimal("-12.50"),
            account_id=security_data["account_id"],
            validated=True,
        )
        db.add(transaction)
        db.commit()
        db.add(ReceiptItem(transaction_id=transaction.id, label="Milk", amount=Decimal("-1.20"), sort_order=0))
        db.commit()
        created = transaction.id
    yield created
    with SessionLocal() as db:
        db.query(ReceiptItem).filter(ReceiptItem.transaction_id == created).delete()
        db.query(Transaction).filter(Transaction.id == created).delete()
        db.commit()


def _blank_pdf() -> bytes:
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def test_a_receipt_pdf_over_5_mb_is_refused_and_the_detail_is_kept(signed_in, transaction_id):
    oversized = b"%PDF-1.4\n" + b"0" * (5 * 1024 * 1024)

    response = signed_in["editor"].post(
        f"/transactions/receipts/{transaction_id}/upload",
        files={"file": ("ticket.pdf", oversized, "application/pdf")},
        headers={"HX-Request": "true"},
    )

    assert response.status_code == 413
    assert "5 Mo" in response.text
    assert response.headers["HX-Reswap"] == "beforebegin"
    with SessionLocal() as db:
        assert [item.label for item in crud.get_receipt_items(db, transaction_id)] == ["Milk"]


def test_a_small_receipt_pdf_is_still_read(signed_in, transaction_id):
    response = signed_in["editor"].post(
        f"/transactions/receipts/{transaction_id}/upload",
        files={"file": ("ticket.pdf", _blank_pdf(), "application/pdf")},
    )

    assert response.status_code == 200
    assert f"receipt-section-{transaction_id}" in response.text


def _png(width: int, height: int) -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (255, 255, 255)).save(buffer, "PNG")
    return buffer.getvalue()


def test_a_very_narrow_receipt_photo_stays_under_the_pixel_ceiling():
    from backend import receipts_storage

    # 126 bytes, 2 × 4000 px: enlarged to 1800 px wide it would need
    # 1800 × 3 600 000 pixels and get the application killed for lack of memory.
    width, height = next(receipts_storage._ocr_variants(_png(2, 4000))).size
    assert width * height <= receipts_storage.MAX_OCR_PIXELS


def test_an_ordinary_receipt_photo_is_still_enlarged_for_the_ocr():
    from backend import receipts_storage

    assert next(receipts_storage._ocr_variants(_png(1000, 1500))).size == (1800, 2700)
    # A long, narrow ticket is enlarged as far as the ceiling allows.
    width, height = next(receipts_storage._ocr_variants(_png(600, 3000))).size
    assert width > 1600 and width * height <= receipts_storage.MAX_OCR_PIXELS


def test_a_receipt_line_keeps_only_a_known_shelf_code(signed_in, transaction_id):
    for family, stored in (("fruits_legumes", "fruits_legumes"), ("'x-init=alert(1) x='", None)):
        response = signed_in["editor"].post(
            f"/transactions/receipts/{transaction_id}/items/add",
            data={"label": "Item", "amount": "1,00", "family": family},
        )
        assert response.status_code == 200
        with SessionLocal() as db:
            assert crud.get_receipt_items(db, transaction_id)[-1].family == stored
