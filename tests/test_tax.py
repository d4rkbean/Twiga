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


# --- combien verser au PER ---------------------------------------------------------------------


def test_the_plan_lists_steps_up_to_the_full_ceiling():
    plan = simulate(household_with_per(), 2026).per_plan
    payments = [step.payment for step in plan.steps]
    assert payments == sorted(payments) and payments[-1] == D(12000)
    assert plan.steps[-1].tag == "plafond"
    assert all(step.saving >= 0 and step.cost <= step.payment for step in plan.steps)


def test_the_plan_marks_where_the_bracket_ends():
    plan = simulate(household_with_per(per_ceiling_1=D(40000), per_ceiling_2=D(40000)), 2026).per_plan
    assert plan.bracket_room == D(103500) - D(30200) * 2
    tagged = [step for step in plan.steps if step.tag == "tranche"]
    assert tagged and tagged[0].payment == plan.bracket_room
    # jusqu'à cette limite, chaque euro économise 30 % ; au-delà, 11 %
    assert tagged[0].saving == tagged[0].payment * D("0.30")


def test_the_plan_finds_the_payment_that_cancels_the_balance():
    household = household_with_per(withholding_rate_1=D("5"), withholding_rate_2=D("5"), per_ceiling_1=D(40000), per_ceiling_2=D(40000))
    plan = simulate(household, 2026).per_plan
    assert plan.base_balance > 0 and plan.zero_balance is not None
    paid = compute_tax(_per(household, plan.zero_balance), 2026)
    just_under = compute_tax(_per(household, plan.zero_balance - 1), 2026)
    assert paid.balance <= 0 < just_under.balance


def test_the_plan_says_when_no_payment_can_cancel_the_balance():
    household = household_with_per(per_ceiling_1=D(1000), per_ceiling_2=D(0))
    plan = simulate(household, 2026).per_plan
    assert plan.zero_balance is None and plan.base_balance > 0


def test_the_plan_is_empty_without_a_ceiling():
    plan = simulate(Household(salary_1=D(40000), salary_2=D(40000)), 2026).per_plan
    assert plan.steps == () and plan.ceiling_total == 0


def test_the_chosen_payment_appears_in_the_plan():
    plan = simulate(household_with_per(per_payment_1=D(5000)), 2026).per_plan
    assert any(step.payment == D(5000) and step.tag == "choix" for step in plan.steps)


def test_a_single_person_ignores_the_second_ceiling():
    household = Household(couple=False, salary_1=D(60000), per_ceiling_1=D(3000), per_ceiling_2=D(9000), per_payment_1=D(5000), per_payment_2=D(5000))
    result = compute_tax(household, 2026)
    assert result.per_deduction == D(3000) and result.per_ceiling_total == D(3000)


def _per(household: Household, amount: D) -> Household:
    """Le même foyer avec un versement total donné (plafonds mutualisés)."""
    values = {name: getattr(household, name) for name in Household.__dataclass_fields__}
    values.update(per_payment_1=amount, per_payment_2=D(0), per_pooled=True)
    return Household(**values)


# --- autres services à la personne, garde d'enfant ------------------------------------


def test_each_personal_service_has_its_own_sub_ceiling_inside_the_global_one():
    household = Household(other_income=D(60000), gardening_spent=D(7000), diy_spent=D(900), it_help_spent=D(4000))
    # jardinage 5 000 + bricolage 500 + informatique 3 000 = 8 500, à 50 %
    assert compute_tax(household, 2026).home_help_credit == D(4250)
    # le plafond global joue en dernier
    capped = Household(other_income=D(60000), home_help_spent=D(10000), gardening_spent=D(5000), home_help_ceiling=D(12000))
    assert compute_tax(capped, 2026).home_help_credit == D(6000)


def test_childcare_outside_the_home_is_capped_per_child():
    one = compute_tax(Household(other_income=D(60000), childcare_spent=D(5000), childcare_children=1), 2026)
    two = compute_tax(Household(other_income=D(60000), childcare_spent=D(5000), childcare_children=2), 2026)
    assert one.childcare_credit == D(1750) and two.childcare_credit == D(2500)


# --- dons -------------------------------------------------------------------------------------


def test_donations_follow_the_official_example():
    # BOFIP : 13 000 € de dons, 50 000 € de revenu imposable -> 75 % x 2 000 + 66 % x 10 000 = 8 100
    result = compute_tax(Household(other_income=D(50000), donations_high=D(2000), donations_other=D(11000)), 2026)
    assert result.donation_reduction + result.donation_lost == D(8100)
    assert result.donation_over_cap == D(1000)


def test_a_donation_reduction_cannot_exceed_the_tax_and_the_rest_is_lost():
    result = compute_tax(Household(other_income=D(50000), donations_other=D(5000)), 2026)
    assert result.decote > 0  # la décote passe avant les réductions
    assert result.donation_reduction == result.tax_after_decote
    assert result.donation_lost == D(3300) - result.tax_after_decote
    assert result.net_tax == 0  # une réduction ne fait jamais passer l'impôt sous zéro


def test_the_high_rate_stops_at_its_ceiling():
    result = compute_tax(Household(other_income=D(200000), donations_high=D(3000)), 2026)
    assert result.donation_reduction == D(2000) * D("0.75") + D(1000) * D("0.66")


def test_reductions_come_before_credits_and_credits_are_refunded():
    household = Household(other_income=D(50000), donations_other=D(5000), home_help_spent=D(4000))
    result = compute_tax(household, 2026)
    assert result.net_tax == -D(2000)  # impôt annulé par les dons, crédit remboursé en entier


def test_other_reductions_and_credits_are_taken_as_entered():
    household = Household(other_income=D(60000), other_reductions=D(300), other_credits=D(100))
    result = compute_tax(household, 2026)
    assert result.net_tax == D(3994) - D(300) - D(100)
    assert simulate(household, 2026).baseline.net_tax == D(3994) - D(300) - D(100)  # saisis tels quels, hors scénario


def test_the_simulation_isolates_the_saving_of_donations():
    household = Household(other_income=D(60000), donations_other=D(1000))
    simulation = simulate(household, 2026)
    assert simulation.donation_saving == D(660)
    assert simulation.baseline.net_tax == D(3994)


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
    html = page_of(clients, "viewer", "/tax?calc=1&year=2026&s1=60000&s2=55000&pp1=5000&pc1=10000&w1=7,2&w2=9,9&d2=500&gj=1000&gk=2000")
    body = text_of(html)
    assert 'id="tax-result"' in html
    assert "Le calcul" in body and "Déduction PER" in body and "Tranche marginale" in body
    assert "Combien verser au PER" in body and "Plafond disponible" in body
    assert "à la rentrée" in body
    assert "Réductions d'impôt (dons et autres)" in body and "Crédit d'impôt garde d'enfant" in body


def test_the_page_survives_nonsense(clients):
    html = page_of(clients, "viewer", "/tax?calc=1&year=abc&s1=%3Cscript%3E&children=-4&hr=zzz&couple=x")
    assert 'value="<script>' not in html and "&lt;script&gt;" in html  # la saisie est échappée
    assert "Le calcul" in text_of(html)
