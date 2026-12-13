"""Expenses that are coming: paid but not debited yet ("committed"), or only
planned ("forecast"), and the budget month each one weighs on.

A committed payment that was expected in an earlier month keeps counting in the
current one until it is matched or cancelled: the money is still going to leave.
A forecast whose month has passed does not: it is only listed, to be postponed
or dropped.

Pure data, used by both "Mon mois" screens and by the pending payments screen.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import crud
from backend.budget_month import period_containing
from backend.dates import month_label
from backend.models import Category, PendingCheck

ZERO = Decimal("0.00")


@dataclass
class Item:
    check: PendingCheck
    month: date  # budget month the expense was expected in
    late: bool  # that month is over

    @property
    def amount(self) -> Decimal:
        return -self.check.amount

    @property
    def forecast(self) -> bool:
        return self.check.is_forecast

    @property
    def month_label(self) -> str:
        return month_label(self.month.year, self.month.month)


@dataclass
class Totals:
    committed: Decimal = ZERO
    forecast: Decimal = ZERO

    def add(self, item: Item) -> None:
        if item.forecast:
            self.forecast += item.amount
        else:
            self.committed += item.amount


@dataclass
class PillarUpcoming(Totals):
    items: list[Item] = field(default_factory=list)
    # By budgeted category (the one that carries the envelope).
    categories: dict[int, Totals] = field(default_factory=dict)


@dataclass
class Upcoming:
    pillars: dict[str, PillarUpcoming]
    committed: Decimal
    forecast: Decimal
    late: list[Item]

    @property
    def items(self) -> list[Item]:
        return [item for pillar in self.pillars.values() for item in pillar.items]


def all_items(db: Session, today: date | None = None) -> list[Item]:
    today = today or date.today()
    start_day = crud.get_budget_start_day(db)
    current = period_containing(today, start_day).month
    items = []
    for check in crud.get_outstanding_pending_checks(db) + crud.get_forecasts(db):
        month = period_containing(check.planned_date or check.issued_date, start_day).month
        items.append(Item(check, month, month < current))
    items.sort(key=lambda item: (item.check.planned_date or item.check.issued_date, item.check.id))
    return items


def build_month(db: Session, today: date | None = None) -> Upcoming:
    """What the current budget month has to expect, pillar by pillar."""
    today = today or date.today()
    period = period_containing(today, crud.get_budget_start_day(db))
    budgeted = {
        item["category"].id: item["category"]
        for item in crud.get_budget_envelopes(db, period.start, period.last_day)
    }
    children: dict[int, list[Category]] = {}
    for category in db.execute(select(Category)).scalars().all():
        if category.parent_id is not None:
            children.setdefault(category.parent_id, []).append(category)

    pillars = {code: PillarUpcoming() for code in ("essentiel", "choix", "imprevu")}
    total = Totals()
    late = []
    for item in all_items(db, today):
        if item.late:
            late.append(item)
        if not (item.month == period.month or (item.late and not item.forecast)):
            continue
        category = item.check.category
        code = crud.resolve_category_pillar(category)
        pillar = pillars[code]
        pillar.items.append(item)
        pillar.add(item)
        total.add(item)
        # Same rule as the operations waiting in La Savane: the envelope of the
        # category or of its parent, only if it belongs to the same pillar.
        owner = budgeted.get(category.id) or budgeted.get(category.parent_id)
        if owner is not None and crud.resolve_budget_pillar(owner, children.get(owner.id, [])) == code:
            pillar.categories.setdefault(owner.id, Totals()).add(item)
    return Upcoming(pillars, total.committed, total.forecast, late)


def widths(planned: Decimal | None, used: Decimal, committed: Decimal, forecast: Decimal) -> tuple[float, float]:
    """Widths (%) of the committed and forecast segments, after what is already used."""
    if not planned:
        return 0.0, 0.0
    start = min(100.0, float(used / planned * 100))
    middle = min(100.0, float((used + committed) / planned * 100))
    end = min(100.0, float((used + committed + forecast) / planned * 100))
    return max(0.0, middle - start), max(0.0, end - middle)
