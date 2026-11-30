"""Simulateur d'impôt : le moteur (cas calculés à la main) et la page."""

from decimal import Decimal as D

from backend import tax
from backend.tax import Household, compute_tax, parse_amount, parts_count, salary_deduction, simulate, tax_year
from tests.test_lot5c_settings import page_of, text_of  # noqa: F401  (helpers)


# --- le barème ---------------------------------------------------------------


def test_the_scale_of_2025_gives_the_known_amount():
    # 60 000 € pour 2 parts : quotient 30 000 -> 2 x (1 977,69 + 126,30) = 4 207,98
    result = compute_tax(Household(other_income=D(60000)), 2025)
    assert result.gross_tax == D(4208)
    assert result.marginal_rate == D("0.30")


def test_the_scale_of_2026_is_indexed_by_two_point_one_percent():
    assert compute_tax(Household(other_income=D(60000)), 2026).gross_tax == D(3994)
    assert tax_year(2026).provisional and not tax_year(2025).provisional


def test_nothing_is_due_under_the_first_threshold():
    result = compute_tax(Household(other_income=D(20000)), 2025)
    assert result.gross_tax == 0 and result.marginal_rate == 0


def test_the_decote_cancels_a_small_tax():
    result = compute_tax(Household(other_income=D(30000)), 2025)
    assert result.gross_tax == D(748) and result.decote == D(748) and result.tax_after_decote == 0


def test_an_unknown_year_falls_back_on_the_default():
    assert tax_year(1999).income_year == tax.DEFAULT_YEAR


# --- salaires et foyer ----------------------------------------------------------


def test_the_ten_percent_deduction_is_floored_and_capped():
    year = tax_year(2025)
    assert salary_deduction(D(40000), year) == D(4000)
    assert salary_deduction(D(2000), year) == D(509)
    assert salary_deduction(D(200), year) == D(200)  # jamais plus que le salaire
    assert salary_deduction(D(200000), year) == D(14555)
    assert salary_deduction(D(0), year) == 0


def test_the_parts_follow_the_family():
    assert parts_count(True, 0) == D(2)
    assert parts_count(False, 0) == D(1)
    assert parts_count(True, 2) == D(3)
    assert parts_count(True, 3) == D(4)  # le 3e enfant compte pour une part entière


def test_the_family_advantage_is_capped():
    # 120 000 €, 2 enfants : sans enfant 2 x 11 103,99 = 22 208 ; l'avantage de 2 demi-parts est limité à 2 x 1 807
    result = compute_tax(Household(other_income=D(120000), children=2), 2025)
    assert result.family_cap_applied
    assert result.gross_tax == D(22208) - 2 * D(1807)


def test_a_single_person_second_salary_is_ignored():
    alone = Household(couple=False, salary_1=D(40000), salary_2=D(40000))
    assert compute_tax(alone, 2025).salaries_after_deduction == D(36000)


# --- PER ----------------------------------------------------------------------------


def household_with_per(**changes) -> Household:
    base = dict(salary_1=D(60000), salary_2=D(55000), per_ceiling_1=D(10000), per_ceiling_2=D(2000))
    base.update(changes)
    return Household(**base)


def test_a_payment_within_the_ceiling_saves_the_marginal_rate():
    simulation = simulate(household_with_per(per_payment_1=D(5000)), 2026)
    assert simulation.result.marginal_rate == D("0.30")
    assert simulation.result.per_deduction == D(5000)
    assert simulation.per_saving == D(1500)


def test_ceilings_can_be_pooled_between_spouses():
    pooled = compute_tax(household_with_per(per_payment_1=D(11000), per_pooled=True), 2026)
    separate = compute_tax(household_with_per(per_payment_1=D(11000), per_pooled=False), 2026)
    assert pooled.per_deduction == D(11000) and pooled.per_unused == 0
    assert separate.per_deduction == D(10000) and separate.per_unused == D(1000)


def test_what_goes_over_the_ceiling_is_flagged_not_deducted():
    result = compute_tax(household_with_per(per_payment_1=D(20000), per_payment_2=D(0)), 2026)
    assert result.per_deduction == D(12000)  # plafonds mutualisés : 10 000 + 2 000
    assert result.per_unused == D(8000)


def test_the_full_ceiling_saving_and_the_room_in_the_bracket():
    simulation = simulate(household_with_per(), 2026)
    assert simulation.per_remaining == D(12000)
    assert simulation.full_ceiling_saving == D(3600)
    # revenu imposable 103 500 € pour 2 parts : la tranche à 30 % commence à 60 400 €
    assert simulation.bracket_room == D(103500) - D(30200) * 2


# --- salarié à domicile -----------------------------------------------------------


def test_the_home_help_credit_is_half_of_the_spending_up_to_the_ceiling():
    assert compute_tax(Household(other_income=D(60000), home_help_spent=D(5000)), 2026).home_help_credit == D(2500)
    assert compute_tax(Household(other_income=D(60000), home_help_spent=D(20000)), 2026).home_help_credit == D(6000)


def test_the_credit_is_refunded_when_it_exceeds_the_tax():
    result = compute_tax(Household(other_income=D(20000), home_help_spent=D(4000)), 2026)
    assert result.net_tax == D(-2000) and result.balance == D(-2000)


def test_the_rate_and_ceiling_can_be_changed():
    household = Household(other_income=D(60000), home_help_spent=D(5000), home_help_rate=D("0.40"), home_help_ceiling=D(3000))
    assert compute_tax(household, 2026).home_help_credit == D(1200)


# --- prélèvement à la source -------------------------------------------------------


def test_the_balance_is_the_tax_minus_what_was_withheld():
    household = Household(salary_1=D(60000), salary_2=D(55000), withholding_rate_1=D("7.2"), withholding_rate_2=D("9.9"))
    result = compute_tax(household, 2026)
    assert result.withheld == D(4320) + D("5445")  # 60 000 x 7,2 % + 55 000 x 9,9 %
    assert result.balance == result.net_tax - result.withheld


# --- saisie ------------------------------------------------------------------------------


def test_amounts_are_read_the_way_a_person_types_them():
    assert parse_amount("1 234,56") == D("1234.56")
    assert parse_amount("1234.5") == D("1234.5")
    assert parse_amount("7,2") == D("7.2")
    assert parse_amount("") == 0 and parse_amount(None) == 0
    assert parse_amount("abc") == 0
    assert parse_amount("1.234.56") == 0
    assert parse_amount("9" * 30) == 0


# --- la page -----------------------------------------------------------------------------


def test_the_page_asks_for_the_figures_before_calculating(clients):
    html = page_of(clients, "viewer", "/tax")
    body = text_of(html)
    assert "Simulateur d'impôt" in body and "Le résultat apparaît ici" in body
    assert "Barème provisoire" in body  # 2026 est le projet de loi de finances


def test_the_page_calculates_from_the_address(clients):
    html = page_of(clients, "viewer", "/tax?calc=1&year=2026&s1=60000&s2=55000&pp1=5000&pc1=10000&w1=7,2&w2=9,9")
    body = text_of(html)
    assert 'id="tax-result"' in html
    assert "Le calcul" in body and "Déduction PER" in body and "Tranche marginale" in body
    assert "à la rentrée" in body


def test_the_page_survives_nonsense(clients):
    html = page_of(clients, "viewer", "/tax?calc=1&year=abc&s1=%3Cscript%3E&children=-4&hr=zzz&couple=x")
    assert 'value="<script>' not in html and "&lt;script&gt;" in html  # la saisie est échappée
    assert "Le calcul" in text_of(html)
