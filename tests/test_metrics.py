import pytest

from api_sentinel.experiments.error_analysis import error_type
from api_sentinel.experiments.metrics import ABSTAIN, bootstrap_ci, classification_metrics

LABELS = ["BREAKING", "POTENTIALLY_BREAKING", "NON_BREAKING"]


def test_known_values():
    gold = ["BREAKING", "BREAKING", "NON_BREAKING", "POTENTIALLY_BREAKING"]
    pred = ["BREAKING", "NON_BREAKING", "NON_BREAKING", "BREAKING"]
    m = classification_metrics(gold, pred, LABELS, "BREAKING")
    assert m["accuracy"] == pytest.approx(0.5)
    b = m["per_class"]["BREAKING"]
    assert (b["precision"], b["recall"], b["support"]) == (pytest.approx(0.5), pytest.approx(0.5), 2)
    assert m["per_class"]["NON_BREAKING"]["precision"] == pytest.approx(0.5)
    assert m["per_class"]["NON_BREAKING"]["recall"] == pytest.approx(1.0)
    assert m["per_class"]["POTENTIALLY_BREAKING"]["f1"] == 0.0
    assert m["binary"]["tp"] == 1 and m["binary"]["fp"] == 1 and m["binary"]["fn"] == 1


def test_abstentions_count_as_wrong_without_false_positives():
    m = classification_metrics(["BREAKING", "NON_BREAKING"], [None, "NON_BREAKING"], LABELS, "BREAKING")
    assert m["n_abstained"] == 1
    assert m["accuracy"] == pytest.approx(0.5)
    assert m["per_class"]["BREAKING"]["recall"] == 0.0
    assert m["per_class"]["NON_BREAKING"]["precision"] == 1.0
    assert m["confusion_matrix"]["cols_predicted"][-1] == ABSTAIN
    assert m["confusion_matrix"]["matrix"][0][-1] == 1


def test_bootstrap_is_seeded():
    gold = ["BREAKING", "NON_BREAKING"] * 10
    pred = ["BREAKING", "BREAKING"] * 10
    a = bootstrap_ci(gold, pred, LABELS, "BREAKING", 200, 0.95, seed=1)
    b = bootstrap_ci(gold, pred, LABELS, "BREAKING", 200, 0.95, seed=1)
    c = bootstrap_ci(gold, pred, LABELS, "BREAKING", 200, 0.95, seed=2)
    assert a == b
    assert a != c
    lo, hi = a["intervals"]["accuracy"]
    assert lo <= 0.5 <= hi


@pytest.mark.parametrize("gold,pred,expected", [
    ("BREAKING", None, "abstained"),
    ("BREAKING", "NON_BREAKING", "missed_breaking"),
    ("NON_BREAKING", "BREAKING", "false_breaking"),
    ("NON_BREAKING", "POTENTIALLY_BREAKING", "severity_confusion"),
])
def test_error_types(gold, pred, expected):
    assert error_type(gold, pred, "BREAKING") == expected
