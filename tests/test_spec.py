import copy

import pytest

from slogen.spec import SpecError, load_dir, parse

BASE = {
    "service": "checkout-api",
    "labels": {"team": "payments"},
    "slos": [
        {
            "name": "availability",
            "objective": 99.9,
            "sli": {
                "errors": 'sum(rate(x_total{code=~"5.."}[{{window}}]))',
                "total": "sum(rate(x_total[{{window}}]))",
            },
        }
    ],
}


def spec(**slo_overrides):
    data = copy.deepcopy(BASE)
    data["slos"][0].update(slo_overrides)
    return data


def test_valid_spec_defaults():
    (slo,) = parse(spec())
    assert slo.window == "30d"
    assert slo.budget == pytest.approx(0.001)
    assert slo.labels == {"team": "payments"}


def test_whitespace_in_queries_is_collapsed():
    (slo,) = parse(spec(sli={"errors": "sum(\n  rate(a[{{window}}]))", "total": "b[{{window}}]"}))
    assert slo.errors == "sum( rate(a[{{window}}]))"


def test_error_ratio_from_good_events():
    (slo,) = parse(spec(sli={"good": "g[{{window}}]", "total": "t[{{window}}]"}))
    expr = slo.error_ratio_expr("5m")
    assert expr.startswith("1 - (") and "g[5m]" in expr and "t[5m]" in expr


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"objective": 100}, "objective"),
        ({"objective": 99.9999}, "no usable budget"),
        ({"objective": "99.9"}, "objective"),
        ({"objective": 90}, "too loose"),
        ({"window": "90d"}, "window"),
        ({"name": "Bad_Name"}, "name"),
        ({"sli": {"total": "t[{{window}}]"}}, "exactly one"),
        (
            {"sli": {"good": "g[{{window}}]", "errors": "e[{{window}}]", "total": "t[{{window}}]"}},
            "exactly one",
        ),
        ({"sli": {"errors": "e[5m]", "total": "t[{{window}}]"}}, "{{window}}"),
        ({"sli": {"errors": "e[{{window}}]"}}, "total is required"),
        ({"sli": {"errors": "e[{{window}}]", "total": "t[{{window}}]", "bad": "x"}}, "unknown sli"),
        ({"extra": 1}, "unknown key"),
    ],
)
def test_invalid_slo_is_rejected(overrides, message):
    with pytest.raises(SpecError, match=message.replace("{", r"\{").replace("}", r"\}")):
        parse(spec(**overrides))


def test_reserved_label_is_rejected():
    data = spec()
    data["labels"] = {"severity": "x"}
    with pytest.raises(SpecError, match="may not set severity"):
        parse(data)


def test_duplicate_slo_names_are_rejected():
    data = spec()
    data["slos"].append(copy.deepcopy(data["slos"][0]))
    with pytest.raises(SpecError, match="duplicate"):
        parse(data)


def test_seven_day_window_allows_looser_objectives_than_thirty():
    parse(spec(objective=75, window="7d"))
    with pytest.raises(SpecError, match="too loose"):
        parse(spec(objective=75, window="30d"))


def test_load_dir_rejects_duplicate_services(tmp_path):
    body = (
        "service: a\nslos:\n- name: x\n  objective: 99\n  sli:\n"
        "    errors: e[{{window}}]\n    total: t[{{window}}]\n"
    )
    (tmp_path / "one.yaml").write_text(body)
    (tmp_path / "two.yaml").write_text(body)
    with pytest.raises(SpecError, match="more than one file"):
        load_dir(tmp_path)


def test_load_dir_requires_files(tmp_path):
    with pytest.raises(SpecError, match="no SLO files"):
        load_dir(tmp_path)
