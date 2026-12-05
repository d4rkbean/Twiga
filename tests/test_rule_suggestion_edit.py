"""Le crayon des règles en attente : modifier une proposition avant d'en faire une règle."""

import pytest

from backend.database import SessionLocal
from backend.models import Rule, RuleSuggestion
from tests.test_lot5c_settings import page_of, text_of  # noqa: F401  (helpers)

HX = {"HX-Request": "true"}


@pytest.fixture
def restore(demo):
    """La validation consomme une proposition de la démo partagée : on la remet après."""
    with SessionLocal() as db:
        rule_ids = {rule.id for rule in db.query(Rule).all()}
        before = [(s.id, s.keyword, s.category_id, s.occurrences, s.dismissed) for s in db.query(RuleSuggestion).all()]
    yield
    with SessionLocal() as db:
        for rule in db.query(Rule).filter(Rule.id.notin_(rule_ids)).all():
            db.delete(rule)
        db.query(RuleSuggestion).delete()
        for sid, keyword, category_id, occurrences, dismissed in before:
            db.add(RuleSuggestion(id=sid, keyword=keyword, category_id=category_id, occurrences=occurrences, dismissed=dismissed))
        db.commit()


def test_the_pencil_opens_the_proposal_in_a_form(clients, demo):
    sid = demo["suggestion_id"]
    page = page_of(clients, "admin", "/rules")
    assert f"/rules/suggestions/{sid}/edit" in page

    form = clients["admin"].get(f"/rules/suggestions/{sid}/edit", headers=HX).text
    assert 'value="PHARMACY"' in form and f"/rules/suggestions/{sid}/validate" in form

    # « Annuler » ramène la ligne d'origine
    row = clients["admin"].get(f"/rules/suggestions/{sid}/row", headers=HX).text
    assert "PHARMACY" in row and f"/rules/suggestions/{sid}/edit" in row


def test_validating_an_edited_proposal_creates_the_edited_rule(clients, demo, restore):
    sid = demo["suggestion_id"]
    with SessionLocal() as db:
        category_id = db.get(RuleSuggestion, sid).category_id

    response = clients["admin"].post(
        f"/rules/suggestions/{sid}/validate",
        data={"keyword": "PHARMACIE DU CENTRE", "category_id": str(category_id), "payment_method": "", "receipt_family": ""},
        headers=HX,
    )
    assert response.status_code == 200

    with SessionLocal() as db:
        assert db.query(Rule).filter(Rule.keyword == "PHARMACIE DU CENTRE").count() == 1
        # la proposition d'origine est close même si son mot-clé a changé
        original = db.get(RuleSuggestion, sid)
        assert original is None or original.dismissed


def test_a_viewer_cannot_validate(clients, demo):
    response = clients["viewer"].post(
        f"/rules/suggestions/{demo['suggestion_id']}/validate",
        data={"keyword": "X", "category_id": "1"},
        headers=HX,
    )
    assert response.status_code == 403
