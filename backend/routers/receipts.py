from decimal import Decimal, InvalidOperation

from starlette.concurrency import run_in_threadpool
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from backend import crud, receipts_storage, uploads
from backend.database import get_db
from backend.models import ReceiptItem, Transaction
from backend.receipt_families import RECEIPT_FAMILIES, RECEIPT_FAMILY_LABELS, group_items_by_family
from backend.templating import templates
from backend.i18n import gettext as _t

# Préfixe /transactions/receipts (pas /receipts) : reste sous le préfixe déjà
# whitelisté "écriture éditeur" dans backend.auth._EDITOR_WRITE_PREFIXES,
# sans avoir à y toucher — un éditeur peut ajouter/modifier une ligne de
# ticket comme il peut modifier n'importe quelle autre opération ; les
# routes contenant "delete" restent réservées à l'admin par la même règle
# générique que partout ailleurs dans l'app.
router = APIRouter(prefix="/transactions/receipts", tags=["receipts"])

# Same limit as the statement imports.
MAX_RECEIPT_BYTES = 5 * uploads.MEGABYTE
# Une photo de téléphone pèse plus qu'une facture PDF.
MAX_RECEIPT_IMAGE_BYTES = 15 * uploads.MEGABYTE


def _parse_amount(raw: str | None) -> Decimal:
    if not raw:
        return Decimal("0.00")
    try:
        return Decimal(raw.strip().replace(",", "."))
    except InvalidOperation:
        return Decimal("0.00")


def _family_code(raw: str | None) -> str | None:
    """Only a known shelf code is stored: anything else means "no shelf"."""
    return raw if raw in RECEIPT_FAMILY_LABELS else None


def _get_transaction_or_404(db: Session, transaction_id: int) -> Transaction:
    transaction = db.get(Transaction, transaction_id)
    if transaction is None:
        raise HTTPException(status_code=404, detail=_t("Transaction introuvable"))
    return transaction


def _render_section(
    request: Request, db: Session, transaction: Transaction, raw_extracted_text: str | None = None
):
    receipt_items = crud.get_receipt_items(db, transaction.id)
    context = {
        "request": request,
        "transaction": transaction,
        "receipt_items": receipt_items,
        "receipt_groups": group_items_by_family(receipt_items),
        "receipt_families": RECEIPT_FAMILIES,
        # Affiché UNE FOIS, juste après un upload (jamais persisté, jamais
        # ressorti sur un rechargement normal de la fiche) : le fichier
        # source n'est pas conservé, donc c'est la seule occasion de voir ce
        # que pypdf en a réellement tiré si l'extraction automatique des
        # lignes rate des articles — sert à corriger à la main ou à me
        # transmettre un extrait pour ajuster l'heuristique.
        "raw_extracted_text": raw_extracted_text,
    }
    # La liste des opérations est hors de ce fragment : l'événement lui fait
    # recharger ses lignes (badge ticket, voir transactions/index.html).
    return templates.TemplateResponse(
        "transactions/_receipt.html", context, headers={"HX-Trigger": "receipts-changed"}
    )


@router.get("/{transaction_id}/section", response_class=HTMLResponse)
def receipt_section(request: Request, transaction_id: int, db: Session = Depends(get_db)):
    transaction = _get_transaction_or_404(db, transaction_id)
    return _render_section(request, db, transaction)


@router.post("/{transaction_id}/upload", response_class=HTMLResponse)
async def upload_receipt(
    request: Request,
    transaction_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    transaction = _get_transaction_or_404(db, transaction_id)

    # Le fichier n'est jamais conservé : lu en mémoire le temps d'en
    # extraire le texte, puis jeté avec la fin de la requête — seules les
    # lignes qui en sont tirées sont enregistrées (voir receipts_storage).
    # PDF : texte extrait directement (pypdf). Photo : OCR Tesseract local,
    # moins fiable — le texte brut reste affiché pour vérification.
    raw_text = None
    name = (file.filename or "").lower()
    is_pdf = name.endswith(".pdf")
    is_image = (file.content_type or "").startswith("image/") or name.endswith(
        (".jpg", ".jpeg", ".png", ".webp")
    )
    if is_pdf or is_image:
        content = await uploads.read_limited(
            file, MAX_RECEIPT_BYTES if is_pdf else MAX_RECEIPT_IMAGE_BYTES
        )
        if content is None:
            # The section stays as it is: the message is put just above it.
            limit = 5 if is_pdf else 15
            return HTMLResponse(
                f'<p class="text-sm text-danger py-2">{_t("Fichier trop volumineux (%(size)s Mo maximum).") % {"size": limit}}</p>',
                status_code=413,
                headers={"HX-Retarget": f"#receipt-section-{transaction.id}", "HX-Reswap": "beforebegin"},
            )
        try:
            if is_pdf:
                raw_text = receipts_storage.extract_pdf_text(content)
            else:
                raw_text = await run_in_threadpool(receipts_storage.extract_image_text, content)
        except Exception:
            raw_text = ""
        suggested = receipts_storage.parse_receipt_lines(raw_text)
        if suggested:
            # Remplace le détail précédent au lieu de s'y ajouter : ré-importer
            # la même facture (typiquement après un premier essai raté) ne doit
            # pas doubler toutes les lignes.
            crud.delete_receipt_items_for_transaction(db, transaction.id)
            crud.bulk_add_receipt_items(db, transaction.id, suggested)

    return _render_section(request, db, transaction, raw_extracted_text=raw_text)


@router.post("/{transaction_id}/items/add", response_class=HTMLResponse)
def add_receipt_item_route(
    request: Request,
    transaction_id: int,
    label: str = Form(""),
    amount: str = Form(""),
    family: str = Form(""),
    db: Session = Depends(get_db),
):
    transaction = _get_transaction_or_404(db, transaction_id)
    crud.add_receipt_item(
        db,
        transaction_id,
        label=label.strip() or _t("Article"),
        amount=_parse_amount(amount),
        family=_family_code(family),
    )
    return _render_section(request, db, transaction)


@router.post("/items/{item_id}/update", response_class=HTMLResponse)
def update_receipt_item_route(
    request: Request,
    item_id: int,
    label: str = Form(""),
    amount: str = Form(""),
    family: str = Form(""),
    db: Session = Depends(get_db),
):
    item = db.get(ReceiptItem, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail=_t("Ligne introuvable"))
    crud.update_receipt_item(
        db,
        item,
        label=label.strip() or _t("Article"),
        amount=_parse_amount(amount),
        family=_family_code(family),
    )
    return _render_section(request, db, item.transaction)


@router.post("/{transaction_id}/clear", response_class=HTMLResponse)
def clear_receipt_route(request: Request, transaction_id: int, db: Session = Depends(get_db)):
    """"Remove the detail": every line of the ticket goes, the operation stays."""
    transaction = _get_transaction_or_404(db, transaction_id)
    crud.delete_receipt_items_for_transaction(db, transaction_id)
    return _render_section(request, db, transaction)


@router.post("/items/{item_id}/delete", response_class=HTMLResponse)
def delete_receipt_item_route(request: Request, item_id: int, db: Session = Depends(get_db)):
    item = db.get(ReceiptItem, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail=_t("Ligne introuvable"))
    transaction = item.transaction
    crud.delete_receipt_item(db, item)
    return _render_section(request, db, transaction)
