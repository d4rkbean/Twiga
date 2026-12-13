from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from backend import answers, crud, settings_hub, upcoming
from backend.budget_month import period_containing, period_of_month
from backend.database import get_db
from backend.dates import shift_month
from backend.formatting import format_amount
from backend.i18n import gettext as _t
from backend.models import Account, Category, PendingCheck, Transaction
from backend.templating import templates
from imports.common import ImportParseError, parse_decimal_amount

router = APIRouter(prefix="/checks", tags=["checks"])


def _list_context(db: Session) -> dict:
    outstanding = crud.get_outstanding_pending_checks(db)
    today = date.today()
    total = sum((abs(check.amount) for check in outstanding), Decimal("0"))
    return {
        "outstanding_checks": outstanding,
        "matched_checks": crud.get_matched_pending_checks(db),
        "forecasts": crud.get_forecasts(db),
        # Budget month and lateness of everything not debited yet.
        "upcoming_items": {item.check.id: item for item in upcoming.all_items(db, today)},
        "debit_candidates": {check.id: crud.find_debit_candidates(db, check) for check in outstanding},
        # The other way's sentence and the age of each payment; Classic ignores them.
        "answer": answers.checks_answer(
            len(outstanding), format_amount(total), settings_hub.oldest_outstanding_check(outstanding, today)
        ),
        "ages": {check.id: max((today - check.issued_date).days, 0) for check in outstanding},
    }


def _form_context(db: Session) -> dict:
    today = date.today()
    current = period_containing(today, crud.get_budget_start_day(db)).month
    return {
        "parent_categories": crud.get_top_level_categories(db),
        "accounts": crud.list_accounts(db),
        "payment_methods": crud.get_payment_methods_dict(db),
        "today": today.isoformat(),
        "next_month": shift_month(current, 1).strftime("%Y-%m"),
    }


def _content(request: Request, db: Session):
    context = {"request": request, **_list_context(db), **_form_context(db)}
    return templates.TemplateResponse("checks/_content.html", context)


def _get_open(db: Session, check_id: int) -> PendingCheck:
    pending_check = db.get(PendingCheck, check_id)
    if pending_check is None or pending_check.matched_transaction_id is not None:
        raise HTTPException(status_code=404, detail=_t("Chèque introuvable"))
    return pending_check


def _optional_date(raw: str) -> date | None:
    try:
        return date.fromisoformat(raw.strip())
    except ValueError:
        return None


def _month_start(db: Session, raw: str) -> date:
    """"2027-07" -> first day of that budget month; next month when unreadable."""
    start_day = crud.get_budget_start_day(db)
    named = _optional_date(f"{raw.strip()}-01")
    if named is None:
        named = shift_month(period_containing(date.today(), start_day).month, 1)
    return period_of_month(named.year, named.month, start_day).start


def _amount(raw: str) -> Decimal:
    try:
        return abs(parse_decimal_amount(raw))
    except ImportParseError:
        return Decimal("0")


def _anchor(db: Session, check_number: str, payment_method: str) -> tuple[str | None, str | None]:
    # Une ancre de rapprochement est obligatoire (voir crud.match_pending_checks) :
    # soit un numéro de chèque, soit un moyen de paiement valide (Wero,
    # PayPal...) pour les autres paiements — jamais aucun des deux, sinon le
    # rapprochement automatique n'aurait rien de fiable sur quoi s'ancrer.
    method = payment_method if payment_method in crud.get_payment_methods_dict(db) else None
    return check_number.strip() or None, method


@router.get("", response_class=HTMLResponse)
def checks_page(request: Request, db: Session = Depends(get_db)):
    context = {"request": request, **_list_context(db), **_form_context(db)}
    return templates.TemplateResponse("checks/index.html", context)


@router.get("/list", response_class=HTMLResponse)
def checks_list(request: Request, db: Session = Depends(get_db)):
    return _content(request, db)


@router.post("/create", response_class=HTMLResponse)
def create_check(
    request: Request,
    kind: str = Form("committed"),
    check_number: str = Form(""),
    payment_method: str = Form(""),
    amount: str = Form(...),
    issued_date: str = Form(""),
    planned_date: str = Form(""),
    planned_month: str = Form(""),
    category_id: str = Form(...),
    account_id: str = Form(""),
    recipient: str = Form(""),
    db: Session = Depends(get_db),
):
    category = db.get(Category, int(category_id)) if category_id else None
    if category is None:
        raise HTTPException(status_code=404, detail=_t("Catégorie introuvable"))

    if kind == "forecast":
        # Une prévision : un montant, un mois, une catégorie. Pas de compte ni
        # d'ancre tant qu'elle n'est pas payée.
        if _amount(amount) > 0:
            crud.create_pending_check(
                db,
                amount=_amount(amount),
                issued_date=date.today(),
                planned_date=_month_start(db, planned_month),
                category=category,
                recipient=recipient or None,
                is_forecast=True,
            )
        return _content(request, db)

    account = db.get(Account, int(account_id)) if account_id else None
    if account is None:
        raise HTTPException(status_code=404, detail=_t("Compte introuvable"))
    issued = _optional_date(issued_date)
    if issued is None:
        raise HTTPException(status_code=422, detail=_t("Date d'émission manquante"))
    number, method = _anchor(db, check_number, payment_method)
    if number or method:
        crud.create_pending_check(
            db,
            check_number=number,
            payment_method=method,
            amount=_amount(amount),
            issued_date=issued,
            planned_date=_optional_date(planned_date),
            category=category,
            account=account,
            recipient=recipient or None,
        )
    return _content(request, db)


@router.post("/{check_id}/postpone", response_class=HTMLResponse)
def postpone_check(request: Request, check_id: int, db: Session = Depends(get_db)):
    """To the budget month after the one it sits in (or after the current one)."""
    pending_check = _get_open(db, check_id)
    start_day = crud.get_budget_start_day(db)
    current = period_containing(date.today(), start_day).month
    own = period_containing(pending_check.planned_date or pending_check.issued_date, start_day).month
    target = shift_month(max(own, current), 1)
    pending_check.planned_date = period_of_month(target.year, target.month, start_day).start
    db.commit()
    return _content(request, db)


@router.post("/{check_id}/engage", response_class=HTMLResponse)
def engage_forecast(
    request: Request,
    check_id: int,
    amount: str = Form(...),
    account_id: str = Form(""),
    check_number: str = Form(""),
    payment_method: str = Form(""),
    planned_date: str = Form(""),
    db: Session = Depends(get_db),
):
    """A forecast that has just been paid: it now waits for its debit."""
    pending_check = _get_open(db, check_id)
    account = db.get(Account, int(account_id)) if account_id else None
    number, method = _anchor(db, check_number, payment_method)
    if pending_check.is_forecast and account and (number or method) and _amount(amount) > 0:
        pending_check.is_forecast = False
        pending_check.amount = -_amount(amount)
        pending_check.account_id = account.id
        pending_check.check_number = number
        pending_check.payment_method = method
        pending_check.issued_date = date.today()
        pending_check.planned_date = _optional_date(planned_date)
        db.commit()
    return _content(request, db)


@router.post("/{check_id}/link/{transaction_id}", response_class=HTMLResponse)
def link_check(request: Request, check_id: int, transaction_id: int, db: Session = Depends(get_db)):
    pending_check = _get_open(db, check_id)
    transaction = db.get(Transaction, transaction_id)
    if transaction is None or transaction not in crud.find_debit_candidates(db, pending_check):
        raise HTTPException(status_code=404, detail=_t("Opération introuvable"))
    crud.link_pending_check(db, pending_check, transaction)
    return _content(request, db)


@router.post("/{check_id}/delete", response_class=HTMLResponse)
def delete_check(request: Request, check_id: int, db: Session = Depends(get_db)):
    pending_check = db.get(PendingCheck, check_id)
    if pending_check is None:
        raise HTTPException(status_code=404, detail=_t("Chèque introuvable"))
    crud.delete_pending_check(db, pending_check)
    return _content(request, db)
