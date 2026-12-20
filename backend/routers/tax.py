"""Simulateur d'impôt : une page, un formulaire, des données rangées par année.

Le calcul est dans `backend/tax.py`. « Calculer » ne modifie rien : les chiffres
saisis voyagent dans l'adresse de la page (pratique pour tester un scénario).
« Enregistrer » garde, pour l'année affichée, les réglages du foyer et la paie
mois par mois (voir `TaxYearSettings` et `TaxMonthEntry`) : en ouvrant la page
sans rien préciser, on retrouve ce qui a été enregistré, à compléter chaque mois.
"""

from decimal import Decimal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from backend import crud, tax
from backend.database import get_db
from backend.dates import month_names
from backend.templating import templates

router = APIRouter(prefix="/tax", tags=["tax"])

PEOPLE = (1, 2)

# Champs du formulaire (hors paie mensuelle) et valeur affichée la première fois.
_DEFAULTS = {
    "couple": "couple",
    "children": "0",
    "s1": "", "s2": "", "oi": "",
    "i1": "", "i2": "", "iw1": "", "iw2": "",
    "pc1": "", "pc2": "", "pp1": "", "pp2": "",
    "hs": "", "hr": "50", "hc": "12000", "gj": "", "gb": "", "gi": "",
    "gk": "", "gn": "1",
    "d1": "", "d2": "", "ro": "", "co": "",
    "w1": "", "w2": "", "ac": "",
}


def _month_field(kind: str, person: int, month: int) -> str:
    """n = net imposable, r = taux, c = cumul impôt de la fiche."""
    return f"{kind}{person}_{month}"


_MONTH_FIELDS = [
    _month_field(kind, person, month) for person in PEOPLE for month in tax.MONTHS for kind in "nrc"
]


def _clean(value) -> str:
    return str(value or "").strip()[:20]


def _form_values(source) -> dict:
    """Les valeurs du formulaire à partir d'une adresse (`query_params`) ou d'un POST."""
    values = {name: _clean(source.get(name)) or default for name, default in _DEFAULTS.items()}
    for name in _MONTH_FIELDS:
        values[name] = _clean(source.get(name))
    # Une case décochée n'envoie rien : tant que le formulaire n'a pas été
    # envoyé, la mutualisation des plafonds est cochée.
    values["pool"] = ("pool" in source) if "calc" in source else True
    values["calc"] = "calc" in source
    return values


def _year_from(source) -> int:
    try:
        year = int(source.get("year"))
    except (TypeError, ValueError):
        return tax.DEFAULT_YEAR
    return year if year in tax.TAX_YEARS else tax.DEFAULT_YEAR


def _plain(value: Decimal | None) -> str:
    """Un montant enregistré, remis en texte pour le formulaire (« 3145 », « 7.2 »)."""
    if value is None:
        return ""
    return format(value.normalize(), "f")


def _saved_values(params: dict, months: dict) -> dict:
    values = {name: _clean(params.get(name)) or default for name, default in _DEFAULTS.items()}
    values["pool"] = params.get("pool", "1") != "0"
    for name in _MONTH_FIELDS:
        values[name] = ""
    for person, by_month in months.items():
        for month, entry in by_month.items():
            if person in PEOPLE and month in tax.MONTHS:
                values[_month_field("n", person, month)] = _plain(entry.net)
                values[_month_field("r", person, month)] = _plain(entry.rate)
                values[_month_field("c", person, month)] = _plain(entry.cumul)
    values["calc"] = True
    return values


def _optional_amount(text: str) -> Decimal | None:
    return tax.parse_amount(text) if text.strip() else None


def _month_inputs(values: dict, person: int) -> dict[int, tax.MonthInput]:
    inputs = {}
    for month in tax.MONTHS:
        entry = tax.MonthInput(
            net=_optional_amount(values[_month_field("n", person, month)]),
            rate=_optional_amount(values[_month_field("r", person, month)]),
            cumul=_optional_amount(values[_month_field("c", person, month)]),
        )
        if entry.net is not None or entry.rate is not None or entry.cumul is not None:
            inputs[month] = entry
    return inputs


def _household(values: dict, years: dict[int, tax.PersonYear]) -> tax.Household:
    couple = values["couple"] != "single"
    children = int(tax.parse_amount(values["children"]))
    # Quand la paie d'un déclarant est saisie mois par mois, elle remplace le
    # salaire annuel et le taux unique de cette personne.
    paid = {person: years[person].entered > 0 and (couple or person == 1) for person in PEOPLE}
    salary = {
        person: years[person].net_total if paid[person] else tax.parse_amount(values[f"s{person}"])
        for person in PEOPLE
    }
    withheld = {person: years[person].withheld_total if paid[person] else None for person in PEOPLE}
    return tax.Household(
        couple=couple,
        children=max(0, min(children, 12)),
        salary_1=salary[1],
        salary_2=salary[2],
        ijss_1=tax.parse_amount(values["i1"]),
        ijss_2=tax.parse_amount(values["i2"]),
        ijss_withheld_1=tax.parse_amount(values["iw1"]),
        ijss_withheld_2=tax.parse_amount(values["iw2"]),
        other_income=tax.parse_amount(values["oi"]),
        per_ceiling_1=tax.parse_amount(values["pc1"]),
        per_ceiling_2=tax.parse_amount(values["pc2"]),
        per_payment_1=tax.parse_amount(values["pp1"]),
        per_payment_2=tax.parse_amount(values["pp2"]),
        per_pooled=values["pool"],
        home_help_spent=tax.parse_amount(values["hs"]),
        home_help_rate=tax.parse_amount(values["hr"]) / Decimal(100),
        home_help_ceiling=tax.parse_amount(values["hc"]),
        gardening_spent=tax.parse_amount(values["gj"]),
        diy_spent=tax.parse_amount(values["gb"]),
        it_help_spent=tax.parse_amount(values["gi"]),
        childcare_spent=tax.parse_amount(values["gk"]),
        childcare_children=max(1, min(int(tax.parse_amount(values["gn"])), 12)),
        donations_high=tax.parse_amount(values["d1"]),
        donations_other=tax.parse_amount(values["d2"]),
        other_reductions=tax.parse_amount(values["ro"]),
        other_credits=tax.parse_amount(values["co"]),
        withholding_rate_1=tax.parse_amount(values["w1"]),
        withholding_rate_2=tax.parse_amount(values["w2"]),
        withheld_1=withheld[1],
        withheld_2=withheld[2],
        advance_credit=tax.parse_amount(values["ac"]),
    )


def _advance_estimate(db: Session, year: int) -> Decimal | None:
    """L'acompte de janvier d'après l'année précédente, si elle est enregistrée et ouvre droit à crédit."""
    saved = crud.get_tax_year(db, year - 1)
    if saved is None:
        return None
    values = _saved_values(*saved)
    previous = {person: tax.person_year(_month_inputs(values, person)) for person in PEOPLE}
    estimate = tax.advance_estimate(tax.compute_tax(_household(values, previous), year - 1))
    return estimate if estimate > 0 else None


@router.get("", response_class=HTMLResponse)
def tax_page(request: Request, db: Session = Depends(get_db)):
    query = request.query_params
    year = _year_from(query)
    saved = crud.get_tax_year(db, year)
    if "calc" in query or saved is None:
        values = _form_values(query)
    else:
        values = _saved_values(*saved)
    values["year"] = str(year)
    couple = values["couple"] != "single"

    years = {person: tax.person_year(_month_inputs(values, person)) for person in PEOPLE}
    simulation = tax.simulate(_household(values, years), year) if values["calc"] else None
    context = {
        "request": request,
        "form": values,
        "simulation": simulation,
        "years": sorted(tax.TAX_YEARS),
        "saved_years": {item["year"]: item for item in crud.list_tax_years(db)},
        "tax_year": tax.tax_year(year),
        "year": year,
        "couple": couple,
        "people": PEOPLE if couple else PEOPLE[:1],
        "month_years": years,
        "is_saved": saved is not None,
        "just_saved": "saved" in query,
        "month_names": month_names(),
        "advance_estimate": _advance_estimate(db, year),
    }
    return templates.TemplateResponse("tax/index.html", context)


def _redirect(request: Request, url: str) -> Response:
    # Demandé par HTMX : HX-Redirect recharge la page entière (une redirection HTTP serait suivie par le XHR).
    if request.headers.get("HX-Request") == "true":
        return Response(status_code=200, headers={"HX-Redirect": url})
    return RedirectResponse(url, status_code=303)


@router.post("/save")
async def tax_save(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    year = _year_from(form)
    values = _form_values(form)
    params = {name: values[name] for name in _DEFAULTS}
    params["pool"] = "1" if values["pool"] else "0"
    months = {person: _month_inputs(values, person) for person in PEOPLE}
    crud.save_tax_year(db, year, params, months)
    return _redirect(request, f"/tax?year={year}&saved=1")


@router.post("/{year}/delete")
def tax_delete(year: int, request: Request, db: Session = Depends(get_db)):
    crud.delete_tax_year(db, year)
    return _redirect(request, f"/tax?year={year}")
