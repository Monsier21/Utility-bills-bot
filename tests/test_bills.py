import copy
from decimal import Decimal as D
from pathlib import Path

import pytest

from utilities.calc import calculate
from utilities.models import BillError, Charge
from utilities.parsers import parse_file, parse_gas

SAMPLES = Path(__file__).parent / "fixtures"
RENT, INTERCOM = D("9000.00"), D("65.00")


@pytest.fixture(scope="module")
def parsed():
    return [parse_file((SAMPLES / n).read_bytes()) for n in ("erc.pdf", "power.pdf", "gas.html")]


@pytest.fixture
def bills(parsed):
    return copy.deepcopy(parsed)


def run(bills):
    return calculate(bills, RENT, INTERCOM)


def gas_html():
    return (SAMPLES / "gas.html").read_text(encoding="utf-8")


def test_october_samples(bills):
    r = run(bills)
    assert {k: str(v) for k, v in r.amounts.items()} == {
        "heat": "0.00", "heat_fee": "46.28", "water": "252.23", "power": "756.00",
        "house": "311.17", "intercom": "65.00", "gas": "2.14"}
    assert (r.utilities, r.total, r.debt) == (D("1432.82"), D("10432.82"), D("0"))
    assert (r.bill_month, r.pay_month, r.pay_year) == (10, 11, 2026)
    assert len(r.warnings) == 1 and "Газ" in r.warnings[0]


def test_december_goes_to_next_year(bills):
    for b in bills:
        b.month = 12
    r = run(bills)
    assert (r.pay_month, r.pay_year) == (1, 2027)


def set_gas(bills, opening, accrued, paid, due):
    bills[2].charges = [Charge("gas", "Газ", D(opening), D(accrued), D(0), D(paid), D(due))]


def test_debt_inside_due_is_hidden_from_tenant(bills):
    set_gas(bills, "100.00", "10.00", "40.00", "70.00")
    r = run(bills)
    assert (r.amounts["gas"], r.debt) == (D("10.00"), D("60.00"))
    assert any("вычтен" in w for w in r.warnings)


def test_unclear_debt_is_not_subtracted(bills):
    set_gas(bills, "100.00", "10.00", "40.00", "10.00")
    r = run(bills)
    assert (r.amounts["gas"], r.debt) == (D("10.00"), D("60.00"))
    assert any("вручную" in w for w in r.warnings)


def test_overpayment_warns(bills):
    set_gas(bills, "10.00", "30.00", "20.00", "20.00")
    assert any("переплату" in w for w in run(bills).warnings)


def test_missing_bill(bills):
    with pytest.raises(BillError, match="газ"):
        run(bills[:2])


def test_duplicate_bill(bills):
    with pytest.raises(BillError, match="дважды"):
        run(bills + [bills[0]])


def test_different_months(bills):
    bills[2].month = 9
    with pytest.raises(BillError, match="разные месяцы"):
        run(bills)


def test_unknown_file():
    with pytest.raises(BillError):
        parse_file(b"<html>hello</html>")


def test_broken_pdf():
    with pytest.raises(BillError):
        parse_file(b"%PDF-1.4 broken")


@pytest.mark.parametrize("old,new", [("До сплати, грн", "Разом, грн"), ("2.14", "—")])
def test_changed_gas_layout_stops(old, new):
    with pytest.raises(BillError):
        parse_gas(gas_html().replace(old, new))


def test_gas_overpayment_label():
    bill = parse_gas(gas_html().replace(">Борг</span>", ">Переплата</span>"))
    assert bill.charges[0].opening == D("-3.98")
