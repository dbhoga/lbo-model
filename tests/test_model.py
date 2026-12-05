import math

import pytest

from lbo import irr, moic, run_lbo
from lbo.sensitivity import default_tables, sensitivity_table

TOL = 1e-6


def test_sources_equal_uses(result):
    su = result.sources_uses
    assert su.total_sources == pytest.approx(su.total_uses)


def test_entry_valuation(base, result):
    assert result.entry_ev == pytest.approx(base.transaction.ltm_ebitda * base.transaction.entry_multiple)


def test_irr_known_value():
    # 100 -> 248.832 over 5 years is exactly 20%
    assert irr([-100, 0, 0, 0, 0, 248.832]) == pytest.approx(0.20, abs=1e-8)
    assert math.isnan(irr([-100, -5]))


def test_moic_and_irr_consistent(result):
    r = result.returns
    assert r.moic == pytest.approx(moic(r.sponsor_equity, r.exit_equity))
    assert (1 + r.irr) ** r.exit_year == pytest.approx(r.moic, rel=1e-8)


def test_value_bridge_reconciles(result):
    b = result.returns.value_bridge
    assert b["Exit Equity Value"] == pytest.approx(result.returns.exit_equity)


def test_cash_ties_out_each_year(result):
    n = len(result.years)
    for i in range(1, n):
        cf = result.cash_flow
        flows = (cf["Levered Free Cash Flow"][i] + cf["Mandatory Amortization"][i]
                 + cf["Revolver Draw / (Repayment)"][i] + cf["Optional Term Loan Prepayment"][i])
        assert flows == pytest.approx(cf["Net Change in Cash"][i], abs=TOL)
        assert result.debt["Cash"][i] - result.debt["Cash"][i - 1] == pytest.approx(flows, abs=TOL)


def test_debt_rolls_forward(result):
    d, cf = result.debt, result.cash_flow
    for i in range(1, len(result.years)):
        expected_tl = d["Term Loan B"][i - 1] + cf["Mandatory Amortization"][i] + cf["Optional Term Loan Prepayment"][i]
        assert d["Term Loan B"][i] == pytest.approx(expected_tl, abs=TOL)
        assert d["Revolver"][i] == pytest.approx(d["Revolver"][i - 1] + cf["Revolver Draw / (Repayment)"][i], abs=TOL)
        assert min(d["Revolver"][i], d["Term Loan B"][i]) >= -TOL


def test_interest_circularity_solved(base, result):
    """Reported interest must equal rate x average balance using the *final* balances."""
    d = result.debt
    for i in range(1, len(result.years)):
        avg_tl = (d["Term Loan B"][i - 1] + d["Term Loan B"][i]) / 2
        assert d["Term Loan Interest"][i] == pytest.approx(d["Term Loan Rate"][i] * avg_tl, abs=1e-6)


def test_min_cash_respected_and_no_warnings(base, result):
    assert all(c >= base.transaction.min_cash - TOL for c in result.debt["Cash"])
    assert result.warnings == []


def test_beginning_balance_interest_is_higher(base, result):
    # With paydown, interest on beginning balances > interest on average balances
    alt = run_lbo(base.with_overrides(**{"financing.average_balance_interest": False}))
    assert sum(alt.income["Interest Expense"]) > sum(result.income["Interest Expense"])
    assert alt.returns.irr < result.returns.irr


def test_revolver_draws_in_downside(base):
    downside = base.with_overrides(**{
        "operating.revenue_growth": [-0.15, -0.05, 0.0, 0.02, 0.02, 0.02, 0.02],
        "operating.ebitda_margin": [0.12, 0.12, 0.14, 0.16, 0.17, 0.17, 0.17],
    })
    res = run_lbo(downside)
    assert max(res.debt["Revolver"]) > 0
    assert res.returns.irr < run_lbo(base).returns.irr


def test_sensitivity_base_cell_matches(base, result):
    t = sensitivity_table(base, "transaction.entry_multiple", [10.0], "transaction.exit_multiple", [9.0, 10.0, 11.0])
    assert t.values[0][1] == pytest.approx(result.returns.irr)
    assert t.values[0][0] < t.values[0][1] < t.values[0][2]  # higher exit multiple -> higher IRR


def test_default_tables_shape(base):
    tables = default_tables(base)
    assert len(tables) == 4
    for t in tables:
        assert len(t.values) == len(t.row_values)
        assert all(len(row) == len(t.col_values) for row in t.values)


def test_validation(base):
    with pytest.raises(ValueError):
        base.with_overrides(**{"transaction.holding_period": 99})
    with pytest.raises(AttributeError):
        base.with_overrides(**{"transaction.not_a_field": 1})
    with pytest.raises(ValueError):
        run_lbo(base.with_overrides(**{"financing.term_loan.ebitda_multiple": 20.0}))
