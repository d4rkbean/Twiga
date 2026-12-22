"""Simulateur d'impôt : le moteur (cas calculés à la main) et la page."""

from decimal import Decimal as D

import pytest

from backend import tax
from backend.tax import Household, compute_tax, parse_amount, parts_count, salary_deduction, simulate, tax_year
from tests.test_lot5c_settings import page_of, text_of  # noqa: F401  (helpers)


# --- le barème ---------------------------------------------------------------


def test_the_scale_of_2025_gives_the_known_amount():
    # 60 000 € pour 2 parts : quotient 30 000 -> 2 x (1 977,69 + 126,30) = 4 207,98
    result = compute_tax(Household(other_income=D(60000)), 2025)
    assert result.gross_tax == D(4208)
    assert result.marginal_rate == D("0.30")


def test_the_scale_of_2026_is_the_one_of_the_finance_law_for_2027():
    assert compute_tax(Household(other_income=D(60000)), 2026).gross_tax == D(3992)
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
    assert simulation.bracket_room == D(103500) - D(30230) * 2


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
    assert plan.bracket_room == D(103500) - D(30230) * 2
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
    assert result.net_tax == D(3992) - D(300) - D(100)
    assert simulate(household, 2026).baseline.net_tax == D(3992) - D(300) - D(100)  # saisis tels quels, hors scénario


def test_the_simulation_isolates_the_saving_of_donations():
    household = Household(other_income=D(60000), donations_other=D(1000))
    simulation = simulate(household, 2026)
    assert simulation.donation_saving == D(660)
    assert simulation.baseline.net_tax == D(3992)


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
    assert "Réduction pour dons" in body and "Crédit d'impôt garde d'enfant" in body


def test_the_page_survives_nonsense(clients):
    html = page_of(clients, "viewer", "/tax?calc=1&year=abc&s1=%3Cscript%3E&children=-4&hr=zzz&couple=x")
    assert 'value="<script>' not in html and "&lt;script&gt;" in html  # la saisie est échappée
    assert "Le calcul" in text_of(html)


# --- le suivi mensuel du prélèvement ------------------------------------------


def _paid(*rows):
    """rows : (mois, net, taux, cumul) -> saisie d'un déclarant."""
    return {m: tax.MonthInput(net=D(n), rate=None if r is None else D(r), cumul=None if c is None else D(c))
            for m, n, r, c in rows}


def test_each_month_is_withheld_at_its_own_rate():
    year = tax.person_year(_paid((1, 3000, "2.4", None), (2, 3000, None, None), (3, 3000, "7.2", None)), project=False)
    assert [line.withheld for line in year.lines[:3]] == [D("72.00"), D("72.00"), D("216.00")]
    assert year.withheld_actual == D("360.00")
    assert year.net_actual == D(9000)


def test_the_months_to_come_are_estimated_like_the_last_one():
    year = tax.person_year(_paid((1, 3000, "2.4", None), (2, 4000, "5", None)))
    assert year.last_entered == 2 and year.entered == 2
    assert [line.kind for line in year.lines[:3]] == ["actual", "actual", "estimate"]
    assert year.lines[11].net == D(4000) and year.lines[11].rate == D(5)
    assert year.net_total == D(7000) + 10 * D(4000)
    assert year.withheld_actual == D("272.00")
    assert year.withheld_total == D("272.00") + 10 * D("200.00")


def test_a_skipped_month_counts_for_nothing_and_is_reported():
    year = tax.person_year(_paid((1, 3000, "10", None), (3, 3000, "10", None)))
    assert year.missing == (2,)
    assert year.lines[1].kind == "missing" and year.lines[1].net == 0


def test_the_cumul_of_the_payslip_checks_the_entries():
    # 749,71 € cumulés à fin août au taux de 2,4 %, puis 7,2 % : le cas réel qui a motivé la fonction.
    rows = [(m, "3904.7", "2.4", None) for m in range(1, 8)] + [(8, "3904.9", "2.4", "749.71")]
    year = tax.person_year(_paid(*rows))
    month, declared, computed = year.check
    assert month == 8 and declared == D("749.71")
    assert abs(computed - declared) <= D("1.00")


def test_a_year_without_entries_is_empty():
    year = tax.person_year({})
    assert year.entered == 0 and year.last_entered is None and year.net_total == 0 and year.check is None


def test_the_amount_withheld_replaces_the_single_rate():
    base = Household(salary_1=D(45000), withholding_rate_1=D(10))
    assert compute_tax(base, 2026).withheld == D(4500)
    exact = Household(salary_1=D(45000), withholding_rate_1=D(10), withheld_1=D("1655.47"))
    assert compute_tax(exact, 2026).withheld == D(1655)
    assert compute_tax(exact, 2026).balance == compute_tax(exact, 2026).net_tax - D(1655)


# --- l'enregistrement par année -----------------------------------------------

from backend import crud  # noqa: E402
from backend.database import SessionLocal  # noqa: E402

_SAVE_FORM = {
    "year": "2025", "calc": "1", "couple": "couple", "children": "1", "pool": "1",
    "pc1": "17860", "pc2": "18741", "pp1": "2000", "hr": "50", "hc": "12000", "gn": "1",
    "n1_1": "3 905", "r1_1": "2,4", "n1_2": "3905", "n1_9": "3145", "r1_9": "7,2", "c1_9": "1202.59",
    "n2_1": "2800", "r2_1": "5", "w1": "7,2",
}


@pytest.fixture
def clean_tax_years(demo):
    def wipe():
        with SessionLocal() as db:
            for item in crud.list_tax_years(db):
                crud.delete_tax_year(db, item["year"])
    wipe()
    yield
    wipe()


def test_saving_a_year_keeps_the_settings_and_the_months(clients, clean_tax_years):
    response = clients["editor"].post("/tax/save", data=_SAVE_FORM)
    assert response.status_code == 303 and response.headers["location"] == "/tax?year=2025&saved=1"
    with SessionLocal() as db:
        params, months = crud.get_tax_year(db, 2025)
    assert params["children"] == "1" and params["pc1"] == "17860" and params["pool"] == "1"
    assert months[1][1].net == D("3905") and months[1][1].rate == D("2.4")
    assert months[1][9].cumul == D("1202.59")
    assert months[2][1].net == D(2800)
    assert 3 not in months[1]  # un mois laissé vide n'est pas enregistré


def test_saving_again_replaces_the_year(clients, clean_tax_years):
    clients["admin"].post("/tax/save", data=_SAVE_FORM)
    clients["admin"].post("/tax/save", data={"year": "2025", "calc": "1", "n1_5": "100"})
    with SessionLocal() as db:
        _params, months = crud.get_tax_year(db, 2025)
    assert list(months[1]) == [5] and months[2] == {}


def test_the_page_opens_on_what_was_saved(clients, clean_tax_years):
    clients["editor"].post("/tax/save", data=_SAVE_FORM)
    html = page_of(clients, "viewer", "/tax?year=2025")
    assert 'name="n1_9" value="3145"' in html
    assert 'name="r1_1" value="2.4"' in html
    assert 'name="pc1" value="17860"' in html
    text = text_of(html)
    assert "Prélèvement à la source, déclarant 1" in text
    # Mars à août ne sont pas saisis : le calcul ne retrouve pas le cumul de la fiche, et le dit.
    assert "Le cumul de la fiche (Septembre) est de" in text
    assert "Mois sautés avant le dernier mois saisi, comptés à 0 : Mars, Avril, Mai, Juin, Juillet, Août" in text


def test_the_address_wins_over_what_was_saved_to_try_a_scenario(clients, clean_tax_years):
    clients["editor"].post("/tax/save", data=_SAVE_FORM)
    html = page_of(clients, "viewer", "/tax?year=2025&calc=1&pc1=99")
    assert 'name="pc1" value="99"' in html and 'name="n1_9" value=""' in html


def test_each_year_has_its_own_data(clients, clean_tax_years):
    clients["editor"].post("/tax/save", data=_SAVE_FORM)
    html = page_of(clients, "viewer", "/tax?year=2026")
    assert 'name="n1_9" value=""' in html
    assert 'href="/tax?year=2025"' in html and "9 mois" not in html.replace("1 mois", "")


def test_only_editors_save_and_only_admins_delete(clients, clean_tax_years):
    assert clients["viewer"].post("/tax/save", data=_SAVE_FORM).status_code == 403
    assert clients["editor"].post("/tax/save", data=_SAVE_FORM).status_code == 303
    assert clients["editor"].post("/tax/2025/delete").status_code == 403
    assert clients["admin"].post("/tax/2025/delete").status_code == 303
    with SessionLocal() as db:
        assert crud.get_tax_year(db, 2025) is None


def test_saving_through_htmx_redirects_the_whole_page(clients, clean_tax_years):
    response = clients["editor"].post("/tax/save", data=_SAVE_FORM, headers={"HX-Request": "true"})
    assert response.status_code == 200 and response.headers["HX-Redirect"] == "/tax?year=2025&saved=1"


def test_the_monthly_figures_replace_the_annual_salary(clients, clean_tax_years):
    clients["editor"].post("/tax/save", data=_SAVE_FORM)
    html = page_of(clients, "viewer", "/tax?year=2025")
    # 10 mois à 3 905 puis 3 145 : les salaires annuels et le taux unique ne servent plus.
    assert "Net imposable de la paie sur l'année" in text_of(html)


def test_the_tax_data_survives_a_backup_and_a_restore(clients, clean_tax_years):
    from backend.export import build_full_export
    from backend.restore import restore_from_export

    clients["editor"].post("/tax/save", data=_SAVE_FORM)
    with SessionLocal() as db:
        backup = build_full_export(db)
    assert {row["year"] for row in backup["tax_year_settings"]} == {2025}
    assert len(backup["tax_month_entries"]) == 4
    with SessionLocal() as db:
        crud.delete_tax_year(db, 2025)
    with SessionLocal() as db:
        restore_from_export(db, backup, {})
    with SessionLocal() as db:
        params, months = crud.get_tax_year(db, 2025)
    assert params["pc1"] == "17860" and months[1][9].rate == D("7.2") and months[1][9].cumul == D("1202.59")


# --- IJSS : imposées, mais pas prélevées par l'employeur ---------------------------------


def test_ijss_are_taxed_like_a_salary_but_not_withheld():
    base = Household(salary_1=D(40000), salary_2=D(20000), withholding_rate_1=D(5), withholding_rate_2=D(4))
    with_ijss = Household(**{**base.__dict__, "ijss_2": D(6000)})
    plain, result = compute_tax(base, 2026), compute_tax(with_ijss, 2026)
    assert result.withheld == plain.withheld  # rien de plus prélevé sur les IJSS
    assert result.net_tax > plain.net_tax
    assert result.ijss_tax == result.net_tax - plain.net_tax
    assert result.balance == plain.balance + result.ijss_tax


def test_the_ten_percent_deduction_covers_salary_and_ijss_together():
    year = tax_year(2026)
    result = compute_tax(Household(couple=False, salary_1=D(20000), ijss_1=D(5000)), 2026)
    assert result.salaries_after_deduction == D(25000) - salary_deduction(D(25000), year)


def test_what_the_fund_withheld_on_ijss_is_deducted():
    household = Household(salary_1=D(30000), ijss_1=D(4000), ijss_withheld_1=D(300))
    assert compute_tax(household, 2026).withheld == D(300)


def test_no_ijss_means_no_extra_line():
    assert compute_tax(Household(salary_1=D(30000)), 2026).ijss_tax == 0


def test_a_single_person_ignores_the_second_ijss():
    household = Household(couple=False, salary_1=D(30000), ijss_2=D(9000), ijss_withheld_2=D(500))
    result = compute_tax(household, 2026)
    assert result.ijss_tax == 0 and result.withheld == 0


def test_the_page_shows_the_tax_due_to_ijss(clients):
    html = page_of(clients, "viewer", "/tax?calc=1&year=2026&s1=30000&s2=20000&w1=5&w2=4&i2=6000")
    assert "dus aux IJSS" in text_of(html)
    html = page_of(clients, "viewer", "/tax?calc=1&year=2026&s1=30000&s2=20000&w1=5&w2=4")
    assert "dus aux IJSS" not in text_of(html)


# --- acompte de crédit d'impôt de janvier ------------------------------------------------


def test_the_january_advance_is_taken_off_the_balance():
    base = Household(salary_1=D(40000), home_help_spent=D(4000), withholding_rate_1=D(5))
    plain = compute_tax(base, 2026)
    advanced = compute_tax(Household(**{**base.__dict__, "advance_credit": D(1200)}), 2026)
    assert advanced.net_tax == plain.net_tax and advanced.withheld == plain.withheld
    assert advanced.advance == 1200 and advanced.balance == plain.balance - 1200


def test_no_advance_changes_nothing():
    assert compute_tax(Household(salary_1=D(40000)), 2026).advance == 0


def test_the_advance_estimate_is_sixty_percent_of_last_years_credits():
    previous = compute_tax(Household(salary_1=D(40000), home_help_spent=D(3000), childcare_spent=D(1000)), 2025)
    assert tax.advance_estimate(previous) == (previous.home_help_credit + previous.childcare_credit) * D("0.6")


def test_the_page_proposes_the_advance_from_the_saved_previous_year(clients, clean_tax_years):
    clients["admin"].post("/tax/save", data={"year": "2025", "calc": "1", "s1": "40000", "hs": "3000", "hr": "50", "hc": "12000"})
    html = page_of(clients, "viewer", "/tax?year=2026")
    assert "l'acompte attendu est d'environ" in text_of(html)
    html = page_of(clients, "viewer", "/tax?calc=1&year=2026&s1=40000&hs=3000&ac=900")
    assert "Acompte de crédit d'impôt reçu en janvier" in text_of(html)


# --- tranche marginale quand le plafonnement du quotient familial joue --------------------


def _capped_household(**extra):
    # Couple, 2 enfants, 73 582 € imposables : le plafonnement des demi-parts s'applique (2025).
    return Household(couple=True, children=2, other_income=D(73582), per_ceiling_1=D(35601), **extra)


def test_the_gross_tax_is_capped_at_the_family_advantage():
    result = compute_tax(_capped_household(), 2025)
    assert result.family_cap_applied and result.gross_tax == D(4669)  # 8 282,62 - 2 x 1 807


def test_the_marginal_rate_is_the_one_of_the_capped_calculation():
    with_per = compute_tax(_capped_household(per_payment_1=D(1000)), 2025)
    plain = compute_tax(_capped_household(), 2025)
    assert plain.marginal_rate == D("0.30")  # et non 11 % : 1 000 € de PER économisent 300 €
    assert plain.gross_tax - with_per.gross_tax == D(300)


def test_the_marginal_rate_falls_back_once_the_cap_stops_applying():
    result = compute_tax(_capped_household(per_payment_1=D(3000)), 2025)
    assert not result.family_cap_applied and result.marginal_rate == D("0.11")


def test_the_room_ends_where_the_cap_stops_applying():
    room = simulate(_capped_household(), 2025).bracket_room
    assert room is not None and 2000 < room < 2200
    assert compute_tax(_capped_household(per_payment_1=room - 1), 2025).family_cap_applied
    assert not compute_tax(_capped_household(per_payment_1=room), 2025).family_cap_applied


def test_year_buttons_say_which_income_year_they_are(clients):
    body = text_of(page_of(clients, "viewer", "/tax?year=2026"))
    assert "Revenus 2025" in body and "Revenus 2026" in body
    assert "impôt payé en 2027" in body and "barème « 2027 » des textes officiels" in body


def test_each_filer_has_their_own_total_with_ijss():
    result = compute_tax(Household(salary_1=D(40000), salary_2=D(20000), ijss_2=D(6000)), 2026)
    first, second = result.persons
    assert first.total == D(40000) and first.ijss == 0
    assert second.total == D(26000) and second.ijss == D(6000)
    assert second.net == second.total - second.deduction
    assert first.net + second.net == result.salaries_after_deduction


def test_a_single_person_has_a_single_total():
    assert len(compute_tax(Household(couple=False, salary_1=D(30000), ijss_2=D(500)), 2026).persons) == 1


def test_the_page_shows_the_total_of_each_filer(clients):
    body = text_of(page_of(clients, "viewer", "/tax?calc=1&year=2026&s1=40000&s2=20000&i2=6000"))
    assert "Déclarant 1 : salaire et IJSS" in body and "Déclarant 2 : salaire et IJSS" in body
    assert "dont salaire" in body and "Net imposable, déclarant 2" in body


# --- cas de référence : couple, 2 enfants, dons 7UD et emploi à domicile ------------------


def _reference(second_salary):
    return Household(
        couple=True, children=2, salary_1=D(45339), salary_2=D(second_salary),
        donations_high=D(175), home_help_spent=D(3530), withheld_1=D(4244), withheld_2=D(0),
    )


@pytest.mark.parametrize(
    "year, salary, taxable, gross, donation, credit, net, refund",
    [(2025, 37529, 74581, 4968, 131, 1765, 3072, 1172), (2026, 37530, 74582, 4585, 131, 1765, 2689, 1555)],
)
def test_the_reference_household(year, salary, taxable, gross, donation, credit, net, refund):
    r = compute_tax(_reference(salary), year)
    assert (r.taxable_income, r.tax_after_decote, r.donation_reduction, r.home_help_credit, r.net_tax, -r.balance) == (
        taxable, gross, donation, credit, net, refund)


def test_declared_amounts_and_deductions_are_rounded_to_the_euro():
    r = compute_tax(Household(couple=False, salary_1=D("45339.40")), 2025)
    assert r.persons[0].salary == 45339 and r.persons[0].deduction == 4534
