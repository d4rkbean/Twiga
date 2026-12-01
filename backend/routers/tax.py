"""Simulateur d'impôt : une page, un formulaire GET, aucun enregistrement.

Les chiffres du foyer restent dans l'adresse de la page (pratique pour la
mettre en favori), jamais en base. Le calcul est dans `backend/tax.py`.
"""

from decimal import Decimal

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from backend import tax
from backend.templating import templates

router = APIRouter(prefix="/tax", tags=["tax"])

# Champs du formulaire et valeur affichée la première fois.
_DEFAULTS = {
    "year": str(tax.DEFAULT_YEAR),
    "couple": "couple",
    "children": "0",
    "s1": "", "s2": "", "oi": "",
    "pc1": "", "pc2": "", "pp1": "", "pp2": "",
    "hs": "", "hr": "50", "hc": "12000", "gj": "", "gb": "", "gi": "",
    "gk": "", "gn": "1",
    "d1": "", "d2": "", "ro": "", "co": "",
    "w1": "", "w2": "",
}


def _form_values(query) -> dict:
    values = {name: (query.get(name) or default).strip()[:20] for name, default in _DEFAULTS.items()}
    # Une case décochée n'envoie rien : tant que le formulaire n'a pas été
    # envoyé, la mutualisation des plafonds est cochée.
    values["pool"] = ("pool" in query) if "calc" in query else True
    values["calc"] = "calc" in query
    return values


def _household(values: dict) -> tax.Household:
    couple = values["couple"] != "single"
    children = int(tax.parse_amount(values["children"]))
    return tax.Household(
        couple=couple,
        children=max(0, min(children, 12)),
        salary_1=tax.parse_amount(values["s1"]),
        salary_2=tax.parse_amount(values["s2"]),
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
    )


@router.get("", response_class=HTMLResponse)
def tax_page(request: Request):
    values = _form_values(request.query_params)
    try:
        year = int(values["year"])
    except ValueError:
        year = tax.DEFAULT_YEAR
    if year not in tax.TAX_YEARS:
        year = tax.DEFAULT_YEAR
    values["year"] = str(year)
    simulation = tax.simulate(_household(values), year) if values["calc"] else None
    context = {
        "request": request,
        "form": values,
        "simulation": simulation,
        "years": sorted(tax.TAX_YEARS),
        "tax_year": tax.tax_year(year),
        "couple": values["couple"] != "single",
    }
    return templates.TemplateResponse("tax/index.html", context)
