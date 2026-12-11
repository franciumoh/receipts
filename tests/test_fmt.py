"""fmt.py must write every number exactly as webapp/js/fmt.js does. Expected strings were produced by fmt.js itself."""
import pytest

from receipts import fmt

USD = [(0, "$0.00"), (0.004, "$0.00"), (0.015, "$0.02"), (1.005, "$1.01"), (2.675, "$2.68"), (9.12, "$9.12"), (19.07, "$19.07"),
       (99.995, "$100.00"), (100.5, "$101"), (412.4, "$412"), (1032.49, "$1,032"), (1762.2, "$1,762"), (-54.2, "−$54.20"),
       (-99.1136, "−$99.11"), (-99.994, "−$99.99"), (175.3, "$175"), (1240.2, "$1,240"), (0.05, "$0.05")]
PRICE = [(0, "$0"), (1e-09, "$0.000000001"), (8.1e-07, "$0.00000081"), (1.2e-06, "$0.0000012"), (0.00014, "$0.00014"),
         (0.0012556620989261434, "$0.00126"), (0.0001145910939, "$0.000115"), (3.782046979e-06, "$0.00000378"),
         (0.0009995, "$0.000999"), (1.005, "$1.01"), (57.85, "$57.85"), (1234.5, "$1,235")]
PCT = [(0, "0%"), (-0.04, "0%"), (-54.2, "−54%"), (-99.1136, "−99%"), (-99.5, "−99.50%"), (-99.994, "−99.99%"),
       (-99.9951, "−99.99%"), (99.4999, "+99%"), (175.3, "+175%"), (1240.2, "+1,240%"), (9.95, "+9.9%"), (9.94, "+9.9%")]
ROUND = [(918.41, "$920"), (14976.87, "$15,000"), (90201.7882, "$90,000"), (1600000, "$1.6 million"), (1649999, "$1.6 million"),
         (2.5e9, "$2.5 billion"), (55.5, "$55.50"), (155, "$160"), (9999, "$10,000")]
SPAN = [(0, "a minute"), (89, "a minute"), (90, "2 minutes"), (3599, "60 minutes"), (5399, "90 minutes"), (5400, "2 hours"),
        (72000, "20 hours"), (129599, "36 hours"), (129600, "2 days"), (1814399, "21 days"), (1814400, "3 weeks"),
        (6479999, "11 weeks"), (6480000, "2 months"), (47303999, "18 months"), (47304000, "2 years"), (1000000000, "32 years")]


@pytest.mark.parametrize("value,text", USD)
def test_usd(value, text):
    assert fmt.usd(value) == text


@pytest.mark.parametrize("value,text", PRICE)
def test_price(value, text):
    assert fmt.price(value) == text


@pytest.mark.parametrize("value,text", PCT)
def test_pct(value, text):
    assert fmt.pct(value) == text


@pytest.mark.parametrize("value,text", ROUND)
def test_usd_round(value, text):
    assert fmt.usd_round(value) == text


@pytest.mark.parametrize("seconds,text", SPAN)
def test_span(seconds, text):
    assert fmt.span(seconds) == text


def test_missing_values():
    assert fmt.usd(None) == fmt.price(None) == fmt.pct(float("nan")) == "—"
    assert fmt.plural(1, "tip", "tips") == "1 tip" and fmt.plural(1234, "tip", "tips") == "1,234 tips"
