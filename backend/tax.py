"""Simulateur d'impôt sur le revenu (France) : calcul pur, sans base de données.

Tout est en `Decimal` (jamais de float) et rien ne sort de la machine : les
règles fiscales sont dans ce fichier, les chiffres du foyer arrivent par le
formulaire (ce qui est enregistré par année vit dans `crud.py`, pas ici).

Ce que le calcul couvre : abattement de 10 % sur les salaires, déduction des
versements PER dans la limite du plafond disponible (avec mutualisation entre
conjoints), quotient familial et son plafonnement, barème progressif, décote,
réductions d'impôt (dons), crédits d'impôt (services à la personne, garde
d'enfant hors domicile), puis comparaison avec ce que le prélèvement à la
source a déjà prélevé.

Ordre fiscal : impôt du barème, décote, RÉDUCTIONS (jamais au-delà de l'impôt
dû : l'excédent est perdu), puis CRÉDITS (remboursés quand ils dépassent
l'impôt).

Ce qu'il ne couvre pas : frais réels, revenus fonciers ou de capitaux
détaillés, parent isolé, enfants en garde alternée, réductions d'investissement,
contribution sur les hauts revenus, report sur 5 ans des dons au-delà de la
limite de 20 % du revenu imposable. Les « autres revenus » se saisissent déjà nets ; les autres
réductions et crédits (frais de scolarité, EHPAD, cotisations syndicales...)
se saisissent déjà calculés.

Les paramètres d'une année vivent dans `TAX_YEARS`, clés par ANNÉE DES REVENUS
(2026 = impôt payé en 2027). Quand une loi de finances change un chiffre, on ne
touche qu'à cette table.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal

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
    # Services à la personne : sous-plafonds par activité (compris DANS le plafond global).
    gardening_ceiling: Decimal
    diy_ceiling: Decimal
    it_help_ceiling: Decimal
    # Garde d'un enfant de moins de 6 ans hors domicile : taux et plafond PAR ENFANT.
    childcare_rate: Decimal
    childcare_ceiling_per_child: Decimal
    # Dons : taux majoré (aide aux personnes en difficulté) et son plafond de dons,
    # taux courant, et limite en part du revenu imposable.
    donation_rate_high: Decimal
    donation_high_ceiling: Decimal
    donation_rate: Decimal
    donation_income_share: Decimal
    # Vrai tant que la loi de finances n'est pas promulguée ou qu'un paramètre est estimé.
    provisional: bool
    # La loi qui fixe ce barème et où elle en est, montrées avec le résultat.
    law: str
    status: str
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
        gardening_ceiling=_d(5000),
        diy_ceiling=_d(500),
        it_help_ceiling=_d(3000),
        childcare_rate=_d("0.50"),
        childcare_ceiling_per_child=_d(3500),
        donation_rate_high=_d("0.75"),
        donation_rate=_d("0.66"),
        donation_income_share=_d("0.20"),
        # 1 000 € jusqu'au 13 octobre 2025, 2 000 € ensuite : on garde le plus prudent.
        donation_high_ceiling=_d(1000),
        provisional=False,
        law=lazy_gettext("loi de finances 2026"),
        status=lazy_gettext("en vigueur"),
    ),
    # Revenus 2026, impôt payé en 2027 : loi de finances 2027 adoptée le 18/12/2026, pas encore promulguée.
    # L'abattement de 10 % reste estimé.
    2026: TaxYear(
        income_year=2026,
        brackets=_brackets((11855, "0"), (30230, "0.11"), (86438, "0.30"), (185919, "0.41"), (None, "0.45")),
        half_part_cap=_d(1847),
        decote_single=_d(915),
        decote_couple=_d(1513),
        deduction_min=_d(520),
        deduction_max=_d(14861),
        home_help_rate=_d("0.50"),
        home_help_ceiling=_d(12000),
        gardening_ceiling=_d(5000),
        diy_ceiling=_d(500),
        it_help_ceiling=_d(3000),
        childcare_rate=_d("0.50"),
        childcare_ceiling_per_child=_d(3500),
        donation_rate_high=_d("0.75"),
        donation_rate=_d("0.66"),
        donation_income_share=_d("0.20"),
        donation_high_ceiling=_d(2000),
        provisional=True,
        law=lazy_gettext("loi de finances 2027"),
        status=lazy_gettext("adopté, non promulgué"),
        estimated=(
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
    # IJSS (indemnités journalières de la Sécurité sociale) imposables de chaque déclarant, en
    # complément du salaire : imposées comme un salaire (même abattement de 10 %), mais hors du
    # prélèvement à la source de l'employeur. `ijss_withheld_*` : ce que la caisse a pu prélever.
    ijss_1: Decimal = ZERO
    ijss_2: Decimal = ZERO
    ijss_withheld_1: Decimal = ZERO
    ijss_withheld_2: Decimal = ZERO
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
    # Autres services à la personne (même crédit, sous-plafonds par activité).
    gardening_spent: Decimal = ZERO
    diy_spent: Decimal = ZERO
    it_help_spent: Decimal = ZERO
    # Garde d'enfant(s) de moins de 6 ans hors domicile : dépenses et nombre d'enfants concernés.
    childcare_spent: Decimal = ZERO
    childcare_children: int = 1
    # Dons : à 75 % (aide aux personnes en difficulté) et à 66 % (autres organismes d'intérêt général).
    donations_high: Decimal = ZERO
    donations_other: Decimal = ZERO
    # Autres réductions (limitées à l'impôt) et crédits (remboursables), déjà calculés.
    other_reductions: Decimal = ZERO
    other_credits: Decimal = ZERO
    # Prélèvement à la source : taux de chaque déclarant, en pourcentage (7,2 = 7,2 %).
    withholding_rate_1: Decimal = ZERO
    withholding_rate_2: Decimal = ZERO
    # Montant déjà prélevé sur l'année (somme des mois, voir `person_year`) : quand il
    # est connu, il remplace « salaire × taux », qui suppose un taux unique sur douze mois.
    withheld_1: Decimal | None = None
    withheld_2: Decimal | None = None
    # Acompte de crédit d'impôt déjà versé en janvier (emploi à domicile, garde d'enfant) :
    # une avance sur le crédit de l'année, à retirer du solde.
    advance_credit: Decimal = ZERO


# Part du crédit de l'année précédente versée en acompte en janvier.
ADVANCE_RATE = Decimal("0.6")


def advance_estimate(previous: "TaxResult") -> Decimal:
    """Acompte attendu en janvier d'après le calcul de l'année précédente (60 % des crédits
    emploi à domicile et garde d'enfant). Une estimation : seul l'avis d'impôt fait foi."""
    return _round_euro((previous.home_help_credit + previous.childcare_credit) * ADVANCE_RATE)


@dataclass(frozen=True)
class PersonIncome:
    """Les revenus d'activité d'un déclarant : salaire, IJSS, abattement de 10 % et net retenu."""

    salary: Decimal
    ijss: Decimal
    deduction: Decimal
    net: Decimal  # salaire + IJSS - abattement

    @property
    def total(self) -> Decimal:
        return self.salary + self.ijss


@dataclass(frozen=True)
class TaxResult:
    year: TaxYear
    parts: Decimal
    salaries_after_deduction: Decimal
    persons: tuple[PersonIncome, ...]  # un par déclarant (un seul pour une personne seule)
    per_deduction: Decimal
    per_ceiling_total: Decimal
    per_unused: Decimal  # versement saisi au-delà du plafond : sans effet fiscal
    taxable_income: Decimal
    gross_tax: Decimal  # barème + plafonnement du quotient familial
    family_cap_applied: bool
    decote: Decimal
    tax_after_decote: Decimal
    donation_reduction: Decimal  # réduction obtenue (limitée à l'impôt dû)
    donation_lost: Decimal  # réduction non utilisable faute d'impôt : perdue
    donation_over_cap: Decimal  # dons au-delà de 20 % du revenu imposable : non pris en compte
    other_reduction: Decimal
    home_help_credit: Decimal  # services à la personne (emploi à domicile, jardinage, bricolage, informatique)
    childcare_credit: Decimal
    other_credit: Decimal
    net_tax: Decimal  # peut être négatif : les crédits d'impôt sont remboursés
    withheld: Decimal
    advance: Decimal  # acompte de crédit déjà reçu, compté dans ce qui est déjà versé
    ijss_tax: Decimal  # impôt supplémentaire dû aux IJSS, hors tout prélèvement de l'employeur
    balance: Decimal  # > 0 : à payer à la rentrée ; < 0 : à recevoir
    marginal_rate: Decimal
    average_rate: Decimal


def _round_euro(value: Decimal) -> Decimal:
    return value.quantize(Decimal("1"), rounding=ROUND_HALF_UP)


def _round_cents(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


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
    raw = _round_euro(salary * Decimal("0.10"))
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
    ceil_1 = max(household.per_ceiling_1, ZERO)
    # Une personne seule n'a pas de second déclarant.
    pay_2 = max(household.per_payment_2, ZERO) if household.couple else ZERO
    ceil_2 = max(household.per_ceiling_2, ZERO) if household.couple else ZERO
    paid = pay_1 + pay_2
    if household.couple and household.per_pooled:
        deductible = min(paid, ceil_1 + ceil_2)
    else:
        deductible = min(pay_1, ceil_1) + min(pay_2, ceil_2)
    return deductible, paid - deductible


def _gross_tax(taxable: Decimal, parts: Decimal, base_parts: Decimal, year: TaxYear) -> tuple[Decimal, bool]:
    """Barème avec quotient familial, puis plafonnement de l'avantage des demi-parts en plus."""
    with_children = bracket_tax(taxable / parts, year) * parts
    if parts > base_parts:
        without_children = bracket_tax(taxable / base_parts, year) * base_parts
        max_advantage = year.half_part_cap * (parts - base_parts) * 2
        if without_children - with_children > max_advantage:
            return without_children - max_advantage, True
    return with_children, False


def _marginal(taxable: Decimal, parts: Decimal, base_parts: Decimal, cap_applied: bool, year: TaxYear) -> Decimal:
    """Taux de l'euro suivant. Quand le plafonnement joue, l'impôt suit le barème SANS les
    demi-parts en plus : c'est la tranche de ce calcul-là, pas celle du quotient familial."""
    return marginal_rate(taxable / (base_parts if cap_applied else parts), year)


def bracket_room(taxable: Decimal, parts: Decimal, base_parts: Decimal, year: TaxYear) -> Decimal | None:
    """Baisse du revenu imposable possible avant que l'euro suivant soit moins économisé
    (fin de la tranche ou fin du plafonnement du quotient familial) ; None hors impôt."""
    _gross, capped = _gross_tax(taxable, parts, base_parts, year)
    divisor = base_parts if capped else parts
    if marginal_rate(taxable / divisor, year) <= 0:
        return None
    lower = ZERO
    for limit, _rate in year.brackets:
        if limit is None or taxable / divisor <= limit:
            break
        lower = limit
    room = max(taxable - lower * divisor, ZERO)
    if capped:
        # Le plafonnement s'arrête dès que l'avantage des demi-parts passe sous le plafond.
        low, high = 0, int(taxable)
        while high - low > 1:
            middle = (low + high) // 2
            if _gross_tax(taxable - middle, parts, base_parts, year)[1]:
                low = middle
            else:
                high = middle
        room = min(room, Decimal(high))
    return room


# Les montants que la déclaration demande, arrondis à l'euro avant tout calcul.
_DECLARED = (
    "salary_1", "salary_2", "ijss_1", "ijss_2", "ijss_withheld_1", "ijss_withheld_2", "other_income",
    "per_payment_1", "per_payment_2", "home_help_spent", "gardening_spent", "diy_spent", "it_help_spent",
    "childcare_spent", "donations_high", "donations_other", "other_reductions", "other_credits", "advance_credit",
)


def _round_declared(household: Household) -> Household:
    return _with(household, **{name: _round_euro(getattr(household, name)) for name in _DECLARED})


def compute_tax(household: Household, income_year: int = DEFAULT_YEAR) -> TaxResult:
    household = _round_declared(household)
    year = tax_year(income_year)
    parts = parts_count(household.couple, household.children)
    base_parts = Decimal("2") if household.couple else Decimal("1")

    salary_1 = max(household.salary_1, ZERO)
    salary_2 = max(household.salary_2, ZERO) if household.couple else ZERO
    ijss_1 = max(household.ijss_1, ZERO)
    ijss_2 = max(household.ijss_2, ZERO) if household.couple else ZERO
    # L'abattement de 10 % porte sur le total salaire + IJSS de chaque déclarant.
    taxed_1, taxed_2 = salary_1 + ijss_1, salary_2 + ijss_2
    deduction_1, deduction_2 = salary_deduction(taxed_1, year), salary_deduction(taxed_2, year)
    salaries = taxed_1 - deduction_1 + taxed_2 - deduction_2
    persons = [PersonIncome(salary_1, ijss_1, deduction_1, taxed_1 - deduction_1)]
    if household.couple:
        persons.append(PersonIncome(salary_2, ijss_2, deduction_2, taxed_2 - deduction_2))
    gross_income = salaries + max(household.other_income, ZERO)

    deductible, unused = per_deduction_allowed(household)
    per_deduction = min(deductible, gross_income)
    taxable = max(gross_income - per_deduction, ZERO)

    gross_tax, cap_applied = _gross_tax(taxable, parts, base_parts, year)
    gross_tax = _round_euro(gross_tax)

    decote_base = year.decote_couple if household.couple else year.decote_single
    decote = ZERO
    if gross_tax < decote_base / DECOTE_RATE:
        decote = min(gross_tax, max(decote_base - DECOTE_RATE * gross_tax, ZERO))
        decote = _round_euro(decote)
    tax_after_decote = gross_tax - decote

    # --- réductions d'impôt : jamais au-delà de l'impôt dû -------------------------------
    high = max(household.donations_high, ZERO)
    other = max(household.donations_other, ZERO)
    donation_base = high + other
    # Le taux majoré joue d'abord, dans la limite de son plafond de dons. Tout le reste
    # (dons courants et part des dons « aide aux personnes » au-delà du plafond) est au
    # taux courant et limité à 20 % du revenu imposable (exemple du BOFIP : 13 000 € de
    # dons pour 50 000 € de revenu = 75 % x 2 000 + 66 % x 10 000 = 8 100 €).
    at_high = min(high, year.donation_high_ceiling)
    ordinary = donation_base - at_high
    at_other = min(ordinary, taxable * year.donation_income_share)
    donation_over_cap = ordinary - at_other
    donation_total = _round_euro(at_high * year.donation_rate_high + at_other * year.donation_rate)
    other_reduction_wanted = _round_euro(max(household.other_reductions, ZERO))
    reductions_wanted = donation_total + other_reduction_wanted
    reductions_used = min(reductions_wanted, tax_after_decote)
    # La part des dons est servie en premier ; ce qui manque d'impôt est perdu.
    donation_used = min(donation_total, reductions_used)
    other_used = reductions_used - donation_used
    tax_after_reductions = tax_after_decote - reductions_used

    # --- crédits d'impôt : remboursés quand ils dépassent l'impôt ----------------------
    rate = household.home_help_rate if household.home_help_rate is not None else year.home_help_rate
    ceiling = household.home_help_ceiling if household.home_help_ceiling is not None else year.home_help_ceiling
    services_spent = (
        max(household.home_help_spent, ZERO)
        + min(max(household.gardening_spent, ZERO), year.gardening_ceiling)
        + min(max(household.diy_spent, ZERO), year.diy_ceiling)
        + min(max(household.it_help_spent, ZERO), year.it_help_ceiling)
    )
    credit = _round_euro(min(services_spent, max(ceiling, ZERO)) * max(rate, ZERO))

    childcare_spent = max(household.childcare_spent, ZERO)
    # Plafond par enfant : sans nombre d'enfants indiqué, on compte un enfant.
    children_under_six = max(int(household.childcare_children), 1) if childcare_spent > 0 else 0
    childcare_credit = _round_euro(
        min(childcare_spent, year.childcare_ceiling_per_child * children_under_six) * year.childcare_rate
    )
    other_credit = _round_euro(max(household.other_credits, ZERO))

    net_tax = tax_after_reductions - credit - childcare_credit - other_credit

    withheld_1 = (
        max(household.withheld_1, ZERO)
        if household.withheld_1 is not None
        else salary_1 * max(household.withholding_rate_1, ZERO) / HUNDRED
    )
    withheld_2 = (
        max(household.withheld_2, ZERO)
        if household.withheld_2 is not None
        else salary_2 * max(household.withholding_rate_2, ZERO) / HUNDRED
    )
    withheld = _round_euro(
        withheld_1 + withheld_2
        + max(household.ijss_withheld_1, ZERO)
        + (max(household.ijss_withheld_2, ZERO) if household.couple else ZERO)
    )
    ijss_tax = ZERO
    if ijss_1 > 0 or ijss_2 > 0:
        without = compute_tax(_with(household, ijss_1=ZERO, ijss_2=ZERO), income_year)
        ijss_tax = net_tax - without.net_tax
    advance = _round_euro(max(household.advance_credit, ZERO))
    balance = net_tax - withheld - advance
    total_income = salaries + max(household.other_income, ZERO)
    average = (tax_after_decote / total_income) if total_income > 0 else ZERO

    return TaxResult(
        year=year,
        parts=parts,
        salaries_after_deduction=salaries,
        persons=tuple(persons),
        per_deduction=per_deduction,
        per_ceiling_total=max(household.per_ceiling_1, ZERO)
        + (max(household.per_ceiling_2, ZERO) if household.couple else ZERO),
        per_unused=unused,
        taxable_income=taxable,
        gross_tax=gross_tax,
        family_cap_applied=cap_applied,
        decote=decote,
        tax_after_decote=tax_after_decote,
        donation_reduction=donation_used,
        donation_lost=donation_total - donation_used,
        donation_over_cap=donation_over_cap,
        other_reduction=other_used,
        home_help_credit=credit,
        childcare_credit=childcare_credit,
        other_credit=other_credit,
        net_tax=net_tax,
        withheld=withheld,
        advance=advance,
        ijss_tax=ijss_tax,
        balance=balance,
        marginal_rate=_marginal(taxable, parts, base_parts, cap_applied, year),
        average_rate=average,
    )


@dataclass(frozen=True)
class PerStep:
    """Un versement PER possible et ce qu'il change."""

    payment: Decimal
    saving: Decimal  # impôt économisé par rapport à « aucun versement »
    cost: Decimal  # coût réel : versement moins économie
    net_tax: Decimal
    balance: Decimal
    marginal_rate: Decimal
    tag: str | None  # "plafond", "tranche", "solde" ou "choix" ; None pour un palier simple


@dataclass(frozen=True)
class PerPlan:
    """« Combien verser au PER » : des paliers et les montants remarquables."""

    steps: tuple[PerStep, ...]
    ceiling_total: Decimal
    bracket_room: Decimal | None  # versement au-delà duquel on change de tranche
    zero_balance: Decimal | None  # versement qui ramène le solde à zéro, s'il existe
    base_marginal_rate: Decimal  # tranche sans aucun versement
    base_balance: Decimal  # solde sans aucun versement


@dataclass(frozen=True)
class Simulation:
    """Le résultat du scénario saisi, comparé au même foyer sans PER ni salarié."""

    result: TaxResult
    baseline: TaxResult
    per_saving: Decimal  # impôt économisé grâce au PER envisagé
    home_help_saving: Decimal  # crédit d'impôt « services à la personne » obtenu
    donation_saving: Decimal  # impôt économisé grâce aux dons
    per_remaining: Decimal  # plafond disponible non utilisé
    full_ceiling_saving: Decimal  # économie si tout le plafond était versé
    bracket_room: Decimal | None  # versement possible avant de changer de tranche, None si hors tranche haute
    per_plan: PerPlan


def _with(household: Household, **changes) -> Household:
    values = {name: getattr(household, name) for name in Household.__dataclass_fields__}
    values.update(changes)
    return Household(**values)


def _per_split(household: Household, amount: Decimal) -> dict:
    """Répartit un versement total entre les deux déclarants (sans effet si les plafonds sont mutualisés)."""
    if household.couple and household.per_pooled:
        return {"per_payment_1": amount, "per_payment_2": ZERO}
    first = min(amount, max(household.per_ceiling_1, ZERO))
    return {"per_payment_1": first, "per_payment_2": amount - first if household.couple else ZERO}


def _round_to_fifty(value: Decimal) -> Decimal:
    return (value / 50).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * 50


def per_plan(household: Household, income_year: int = DEFAULT_YEAR) -> PerPlan:
    """Quels versements PER valent le coup : paliers du plafond, fin de tranche, solde à zéro."""
    base = _with(household, per_payment_1=ZERO, per_payment_2=ZERO)
    none = compute_tax(base, income_year)
    ceiling = none.per_ceiling_total
    if ceiling <= 0:
        return PerPlan((), ZERO, None, None, none.marginal_rate, none.balance)

    def at(amount: Decimal) -> TaxResult:
        return compute_tax(_with(base, **_per_split(base, amount)), income_year)

    base_parts = Decimal("2") if household.couple else Decimal("1")
    room = bracket_room(none.taxable_income, none.parts, base_parts, none.year)

    zero_balance: Decimal | None = None
    if none.balance > 0 and at(ceiling).balance <= 0:
        low, high = ZERO, ceiling
        while high - low > 1:
            middle = ((low + high) / 2).to_integral_value(rounding=ROUND_FLOOR)
            if at(middle).balance > 0:
                low = middle
            else:
                high = middle
        zero_balance = high

    whole = lambda value: value.to_integral_value(rounding=ROUND_FLOOR)  # noqa: E731
    wanted: dict[Decimal, str | None] = {}
    for share in (Decimal("0.25"), Decimal("0.5"), Decimal("0.75")):
        wanted[min(_round_to_fifty(ceiling * share), ceiling)] = None
    wanted[whole(ceiling)] = "plafond"
    if room is not None and 0 < room < ceiling:
        wanted[whole(room)] = "tranche"
    if zero_balance is not None:
        wanted[zero_balance] = "solde"
    chosen = max(household.per_payment_1, ZERO) + (max(household.per_payment_2, ZERO) if household.couple else ZERO)
    if 0 < chosen <= ceiling:
        wanted[whole(chosen)] = wanted.get(whole(chosen)) or "choix"

    steps = []
    for amount in sorted(a for a in wanted if a > 0):
        result = at(amount)
        saving = none.net_tax - result.net_tax
        steps.append(
            PerStep(
                payment=amount,
                saving=saving,
                cost=amount - saving,
                net_tax=result.net_tax,
                balance=result.balance,
                marginal_rate=result.marginal_rate,
                tag=wanted[amount],
            )
        )
    return PerPlan(
        steps=tuple(steps),
        ceiling_total=ceiling,
        bracket_room=room,
        zero_balance=zero_balance,
        base_marginal_rate=none.marginal_rate,
        base_balance=none.balance,
    )


def simulate(household: Household, income_year: int = DEFAULT_YEAR) -> Simulation:
    result = compute_tax(household, income_year)
    baseline = compute_tax(
        _with(
            household,
            per_payment_1=ZERO, per_payment_2=ZERO,
            home_help_spent=ZERO, gardening_spent=ZERO, diy_spent=ZERO, it_help_spent=ZERO,
            childcare_spent=ZERO, donations_high=ZERO, donations_other=ZERO,
        ),
        income_year,
    )
    # Le PER seul : même foyer sans PER, pour isoler son effet.
    without_per = compute_tax(_with(household, per_payment_1=ZERO, per_payment_2=ZERO), income_year)
    per_saving = without_per.net_tax - result.net_tax
    without_donations = compute_tax(_with(household, donations_high=ZERO, donations_other=ZERO), income_year)
    donation_saving = without_donations.net_tax - result.net_tax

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
    base_parts = Decimal("2") if household.couple else Decimal("1")
    room = bracket_room(result.taxable_income, result.parts, base_parts, result.year)

    return Simulation(
        result=result,
        baseline=baseline,
        per_saving=per_saving,
        home_help_saving=result.home_help_credit + result.childcare_credit,
        donation_saving=donation_saving,
        per_remaining=per_remaining,
        full_ceiling_saving=full_saving,
        bracket_room=room,
        per_plan=per_plan(household, income_year),
    )


# --- Suivi mensuel du prélèvement à la source -------------------------------

MONTHS = range(1, 13)


@dataclass(frozen=True)
class MonthInput:
    """Ce qui est saisi pour un mois : net imposable, taux (en %) et cumul de la fiche de paie."""

    net: Decimal | None = None
    rate: Decimal | None = None
    cumul: Decimal | None = None


@dataclass(frozen=True)
class MonthLine:
    month: int
    net: Decimal
    rate: Decimal
    withheld: Decimal
    cumul_withheld: Decimal
    # "actual" : saisi · "estimate" : recopié du dernier mois saisi · "missing" : trou, compté à 0
    kind: str
    cumul_declared: Decimal | None = None


@dataclass(frozen=True)
class PersonYear:
    lines: tuple[MonthLine, ...]
    net_total: Decimal
    withheld_total: Decimal
    # Total des mois réellement saisis, sans la projection.
    net_actual: Decimal
    withheld_actual: Decimal
    entered: int
    last_entered: int | None
    missing: tuple[int, ...]
    # Dernier mois où la fiche indique un cumul : (mois, cumul de la fiche, cumul calculé).
    check: tuple[int, Decimal, Decimal] | None


def person_year(months: dict[int, MonthInput], project: bool = True) -> PersonYear:
    """Un déclarant sur l'année : douze lignes, le prélevé de chaque mois et les totaux.

    Un mois sans taux reprend celui du mois précédent. Les mois après le dernier mois saisi
    sont estimés comme lui (`project`) ; un mois sauté avant lui compte 0 et est signalé.
    """
    entered = [m for m in MONTHS if months.get(m) is not None and months[m].net is not None]
    last = max(entered) if entered else None
    lines: list[MonthLine] = []
    rate = ZERO
    last_net = last_rate = ZERO
    running_all = running_actual = ZERO
    missing: list[int] = []
    check = None
    for month in MONTHS:
        entry = months.get(month) or MonthInput()
        if entry.net is not None:
            if entry.rate is not None:
                rate = max(entry.rate, ZERO)
            net, kind = max(entry.net, ZERO), "actual"
            last_net, last_rate = net, rate
        elif last is not None and month > last and project:
            net, rate, kind = last_net, last_rate, "estimate"
        else:
            net, kind = ZERO, "missing"
            if last is not None and month < last:
                missing.append(month)
        withheld = _round_cents(net * rate / HUNDRED)
        running_all += withheld
        if kind == "actual":
            running_actual += withheld
        lines.append(
            MonthLine(
                month=month,
                net=net,
                rate=rate,
                withheld=withheld,
                cumul_withheld=running_all,
                kind=kind,
                cumul_declared=entry.cumul,
            )
        )
        if entry.cumul is not None and kind == "actual":
            check = (month, entry.cumul, running_actual)
    actual = [line for line in lines if line.kind == "actual"]
    return PersonYear(
        lines=tuple(lines),
        net_total=sum((line.net for line in lines), ZERO),
        withheld_total=sum((line.withheld for line in lines), ZERO),
        net_actual=sum((line.net for line in actual), ZERO),
        withheld_actual=sum((line.withheld for line in actual), ZERO),
        entered=len(entered),
        last_entered=last,
        missing=tuple(missing),
        check=check,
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
