"""Simulateur d'impôt sur le revenu (France) : calcul pur, sans base de données.

Tout est en `Decimal` (jamais de float) et rien ne sort de la machine : les
règles fiscales sont dans ce fichier, les chiffres du foyer arrivent par le
formulaire et ne sont jamais enregistrés.

Ce que le calcul couvre : abattement de 10 % sur les salaires, déduction des
versements PER dans la limite du plafond disponible (avec mutualisation entre
conjoints), quotient familial et son plafonnement, barème progressif, décote,
crédit d'impôt pour l'emploi d'un salarié à domicile, puis comparaison avec ce
que le prélèvement à la source a déjà prélevé.

Ce qu'il ne couvre pas (hors périmètre de cette première version) : frais
réels, revenus fonciers ou de capitaux détaillés, parent isolé, enfants en
garde alternée, réductions d'impôt (dons, investissements), contribution sur
les hauts revenus. Les « autres revenus » se saisissent déjà nets.

Les paramètres d'une année vivent dans `TAX_YEARS`, clés par ANNÉE DES REVENUS
(2026 = impôt payé en 2027). Quand une loi de finances change un chiffre, on ne
touche qu'à cette table.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from backend.i18n import lazy_gettext

ZERO = Decimal("0")
HUNDRED = Decimal("100")
DECOTE_RATE = Decimal("0.4525")


def _d(value) -> Decimal:
    return Decimal(str(value))


@dataclass(frozen=True)
class TaxYear:
    """Les paramètres d'un barème, pour une année de revenus."""

    income_year: int
    # (limite haute de la tranche PAR PART, taux) ; None = pas de limite.
    brackets: tuple[tuple[Decimal | None, Decimal], ...]
    # Avantage maximal d'une demi-part supplémentaire (plafonnement du quotient familial).
    half_part_cap: Decimal
    decote_single: Decimal
    decote_couple: Decimal
    # Abattement de 10 % sur les salaires : plancher et plafond par déclarant.
    deduction_min: Decimal
    deduction_max: Decimal
    # Emploi à domicile : taux du crédit d'impôt et plafond de dépenses par défaut.
    home_help_rate: Decimal
    home_help_ceiling: Decimal
    # Vrai tant que la loi de finances n'est pas promulguée ou qu'un paramètre est estimé.
    provisional: bool
    # Libellés des paramètres estimés (traduits à l'affichage), montrés tels quels à l'écran.
    estimated: tuple[str, ...] = field(default_factory=tuple)


def _brackets(*rows) -> tuple[tuple[Decimal | None, Decimal], ...]:
    return tuple((None if limit is None else _d(limit), _d(rate)) for limit, rate in rows)


TAX_YEARS: dict[int, TaxYear] = {
    # Revenus 2025, impôt payé en 2026 : barème en vigueur (loi de finances 2026, +0,9 %).
    2025: TaxYear(
        income_year=2025,
        brackets=_brackets((11600, "0"), (29579, "0.11"), (84577, "0.30"), (181917, "0.41"), (None, "0.45")),
        half_part_cap=_d(1807),
        decote_single=_d(897),
        decote_couple=_d(1483),
        deduction_min=_d(509),
        deduction_max=_d(14555),
        home_help_rate=_d("0.50"),
        home_help_ceiling=_d(12000),
        provisional=False,
    ),
    # Revenus 2026, impôt payé en 2027 : projet de loi de finances 2027 (+2,1 %), non voté.
    2026: TaxYear(
        income_year=2026,
        brackets=_brackets((11844, "0"), (30200, "0.11"), (86353, "0.30"), (185737, "0.41"), (None, "0.45")),
        half_part_cap=_d(1845),
        decote_single=_d(915),
        decote_couple=_d(1513),
        deduction_min=_d(520),
        deduction_max=_d(14861),
        home_help_rate=_d("0.50"),
        home_help_ceiling=_d(12000),
        provisional=True,
        estimated=(
            lazy_gettext("Plafonnement du quotient familial par demi-part"),
            lazy_gettext("Plancher et plafond de l'abattement de 10 %"),
        ),
    ),
}

DEFAULT_YEAR = 2026


def tax_year(income_year: int) -> TaxYear:
    return TAX_YEARS.get(income_year, TAX_YEARS[DEFAULT_YEAR])


@dataclass(frozen=True)
class Household:
    """Tout ce que l'utilisateur saisit. Montants annuels, en euros."""

    couple: bool = True
    children: int = 0
    # Salaires nets imposables (avant abattement de 10 %) des deux déclarants.
    salary_1: Decimal = ZERO
    salary_2: Decimal = ZERO
    # Autres revenus du foyer, déjà nets et imposables au barème.
    other_income: Decimal = ZERO
    # PER : plafond de déduction disponible (avis d'impôt) et versement envisagé, par déclarant.
    per_ceiling_1: Decimal = ZERO
    per_ceiling_2: Decimal = ZERO
    per_payment_1: Decimal = ZERO
    per_payment_2: Decimal = ZERO
    # Mutualisation des plafonds entre conjoints (mariés ou pacsés, imposition commune).
    per_pooled: bool = True
    # Emploi à domicile : dépenses de l'année (salaire + cotisations), taux et plafond.
    home_help_spent: Decimal = ZERO
    home_help_rate: Decimal | None = None
    home_help_ceiling: Decimal | None = None
    # Prélèvement à la source : taux de chaque déclarant, en pourcentage (7,2 = 7,2 %).
    withholding_rate_1: Decimal = ZERO
    withholding_rate_2: Decimal = ZERO


@dataclass(frozen=True)
class TaxResult:
    year: TaxYear
    parts: Decimal
    salaries_after_deduction: Decimal
    per_deduction: Decimal
    per_ceiling_total: Decimal
    per_unused: Decimal  # versement saisi au-delà du plafond : sans effet fiscal
    taxable_income: Decimal
    gross_tax: Decimal  # barème + plafonnement du quotient familial
    family_cap_applied: bool
    decote: Decimal
    tax_after_decote: Decimal
    home_help_credit: Decimal
    net_tax: Decimal  # peut être négatif : le crédit d'impôt est remboursé
    withheld: Decimal
    balance: Decimal  # > 0 : à payer à la rentrée ; < 0 : à recevoir
    marginal_rate: Decimal
    average_rate: Decimal


def _round_euro(value: Decimal) -> Decimal:
    return value.quantize(Decimal("1"), rounding=ROUND_HALF_UP)


def parts_count(couple: bool, children: int) -> Decimal:
    """Parts de quotient familial : 2 (couple) ou 1, +0,5 par enfant jusqu'à 2, +1 à partir du 3e."""
    children = max(0, int(children))
    base = Decimal("2") if couple else Decimal("1")
    first_two = min(children, 2)
    from_third = max(children - 2, 0)
    return base + Decimal("0.5") * first_two + Decimal("1") * from_third


def salary_deduction(salary: Decimal, year: TaxYear) -> Decimal:
    """Abattement de 10 % : borné par un plancher et un plafond, jamais au-delà du salaire."""
    if salary <= 0:
        return ZERO
    raw = (salary * Decimal("0.10")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return min(salary, max(year.deduction_min, min(raw, year.deduction_max)))


def bracket_tax(quotient: Decimal, year: TaxYear) -> Decimal:
    """Impôt sur UNE part : le barème progressif appliqué au quotient."""
    if quotient <= 0:
        return ZERO
    total = ZERO
    lower = ZERO
    for limit, rate in year.brackets:
        upper = quotient if limit is None else min(quotient, limit)
        if upper > lower:
            total += (upper - lower) * rate
        if limit is None or quotient <= limit:
            break
        lower = limit
    return total


def marginal_rate(quotient: Decimal, year: TaxYear) -> Decimal:
    """Taux de la tranche dans laquelle tombe le quotient (la « TMI »)."""
    if quotient <= 0:
        return ZERO
    for limit, rate in year.brackets:
        if limit is None or quotient <= limit:
            return rate
    return year.brackets[-1][1]


def per_deduction_allowed(household: Household) -> tuple[Decimal, Decimal]:
    """(montant déductible, montant saisi mais sans effet) selon les plafonds disponibles."""
    pay_1 = max(household.per_payment_1, ZERO)
    pay_2 = max(household.per_payment_2, ZERO)
    ceil_1 = max(household.per_ceiling_1, ZERO)
    ceil_2 = max(household.per_ceiling_2, ZERO)
    paid = pay_1 + pay_2
    if household.couple and household.per_pooled:
        deductible = min(paid, ceil_1 + ceil_2)
    else:
        deductible = min(pay_1, ceil_1) + min(pay_2, ceil_2)
    return deductible, paid - deductible


def compute_tax(household: Household, income_year: int = DEFAULT_YEAR) -> TaxResult:
    year = tax_year(income_year)
    parts = parts_count(household.couple, household.children)
    base_parts = Decimal("2") if household.couple else Decimal("1")

    salary_1 = max(household.salary_1, ZERO)
    salary_2 = max(household.salary_2, ZERO) if household.couple else ZERO
    salaries = (
        salary_1 - salary_deduction(salary_1, year)
        + salary_2 - salary_deduction(salary_2, year)
    )
    gross_income = salaries + max(household.other_income, ZERO)

    deductible, unused = per_deduction_allowed(household)
    per_deduction = min(deductible, gross_income)
    taxable = max(gross_income - per_deduction, ZERO)

    tax_with_children = bracket_tax(taxable / parts, year) * parts
    gross_tax = tax_with_children
    cap_applied = False
    if parts > base_parts:
        tax_without_children = bracket_tax(taxable / base_parts, year) * base_parts
        extra_half_parts = (parts - base_parts) * 2
        max_advantage = year.half_part_cap * extra_half_parts
        if tax_without_children - tax_with_children > max_advantage:
            gross_tax = tax_without_children - max_advantage
            cap_applied = True
    gross_tax = _round_euro(gross_tax)

    decote_base = year.decote_couple if household.couple else year.decote_single
    decote = ZERO
    if gross_tax < decote_base / DECOTE_RATE:
        decote = min(gross_tax, max(decote_base - DECOTE_RATE * gross_tax, ZERO))
        decote = _round_euro(decote)
    tax_after_decote = gross_tax - decote

    rate = household.home_help_rate if household.home_help_rate is not None else year.home_help_rate
    ceiling = household.home_help_ceiling if household.home_help_ceiling is not None else year.home_help_ceiling
    credit = _round_euro(min(max(household.home_help_spent, ZERO), max(ceiling, ZERO)) * max(rate, ZERO))

    net_tax = tax_after_decote - credit

    withheld = _round_euro(
        salary_1 * max(household.withholding_rate_1, ZERO) / HUNDRED
        + salary_2 * max(household.withholding_rate_2, ZERO) / HUNDRED
    )
    balance = net_tax - withheld
    total_income = salaries + max(household.other_income, ZERO)
    average = (tax_after_decote / total_income) if total_income > 0 else ZERO

    return TaxResult(
        year=year,
        parts=parts,
        salaries_after_deduction=salaries,
        per_deduction=per_deduction,
        per_ceiling_total=max(household.per_ceiling_1, ZERO) + max(household.per_ceiling_2, ZERO),
        per_unused=unused,
        taxable_income=taxable,
        gross_tax=gross_tax,
        family_cap_applied=cap_applied,
        decote=decote,
        tax_after_decote=tax_after_decote,
        home_help_credit=credit,
        net_tax=net_tax,
        withheld=withheld,
        balance=balance,
        marginal_rate=marginal_rate(taxable / parts, year),
        average_rate=average,
    )


@dataclass(frozen=True)
class Simulation:
    """Le résultat du scénario saisi, comparé au même foyer sans PER ni salarié."""

    result: TaxResult
    baseline: TaxResult
    per_saving: Decimal  # impôt économisé grâce au PER envisagé
    home_help_saving: Decimal  # crédit d'impôt obtenu
    per_remaining: Decimal  # plafond disponible non utilisé
    full_ceiling_saving: Decimal  # économie si tout le plafond était versé
    bracket_room: Decimal | None  # versement possible avant de changer de tranche, None si hors tranche haute


def _with(household: Household, **changes) -> Household:
    values = {name: getattr(household, name) for name in Household.__dataclass_fields__}
    values.update(changes)
    return Household(**values)


def simulate(household: Household, income_year: int = DEFAULT_YEAR) -> Simulation:
    result = compute_tax(household, income_year)
    baseline = compute_tax(
        _with(household, per_payment_1=ZERO, per_payment_2=ZERO, home_help_spent=ZERO),
        income_year,
    )
    # Le PER seul : même foyer sans salarié, pour isoler son effet.
    without_per = compute_tax(_with(household, per_payment_1=ZERO, per_payment_2=ZERO), income_year)
    per_saving = without_per.net_tax - result.net_tax

    ceiling_total = result.per_ceiling_total
    per_remaining = max(ceiling_total - result.per_deduction, ZERO)
    full = compute_tax(
        _with(
            household,
            per_payment_1=max(household.per_ceiling_1, ZERO),
            per_payment_2=max(household.per_ceiling_2, ZERO) if household.couple else ZERO,
            per_pooled=household.per_pooled,
        ),
        income_year,
    )
    full_saving = without_per.net_tax - full.net_tax

    # Jusqu'où descendre avant de quitter la tranche actuelle : au-delà, chaque
    # euro versé économise moins.
    year = result.year
    room: Decimal | None = None
    taxable = result.taxable_income
    if result.marginal_rate > 0:
        lower = ZERO
        for limit, _rate in year.brackets:
            if limit is None or taxable / result.parts <= limit:
                break
            lower = limit
        room = max(taxable - lower * result.parts, ZERO)

    return Simulation(
        result=result,
        baseline=baseline,
        per_saving=per_saving,
        home_help_saving=result.home_help_credit,
        per_remaining=per_remaining,
        full_ceiling_saving=full_saving,
        bracket_room=room,
    )


def parse_amount(text: str | None) -> Decimal:
    """« 1 234,56 », « 1234.56 » ou vide → Decimal ; tout ce qui n'est pas un nombre vaut 0."""
    if not text:
        return ZERO
    cleaned = "".join(ch for ch in str(text) if ch.isdigit() or ch in ",.-")
    cleaned = cleaned.replace(",", ".")
    # Un seul point décimal : « 1.234.56 » ne veut rien dire, on le traite comme 0.
    if cleaned.count(".") > 1 or cleaned in ("", "-", "."):
        return ZERO
    try:
        value = Decimal(cleaned)
    except Exception:
        return ZERO
    if not value.is_finite() or abs(value) > Decimal("100000000"):
        return ZERO
    return value
