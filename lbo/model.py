"""Core LBO engine: sources & uses, operating model, debt schedule, returns.

Conventions
-----------
* All currency in $ millions; the transaction closes at the end of Year 0 (LTM).
* Projections run annually. Index 0 of every series is the closing / LTM year.
* Cash flow waterfall each year:
    levered FCF -> mandatory term loan amortization -> revolver paydown
    -> optional term loan sweep -> cash build. Shortfalls draw on the revolver.
* With ``average_balance_interest`` on, interest is charged on the average of
  beginning and ending balances. That creates the classic LBO circular
  reference (interest -> FCF -> paydown -> interest), solved here by
  fixed-point iteration, just as Excel's iterative calculation would.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .assumptions import Assumptions
from .returns import irr, moic

ITER_TOL = 1e-9
ITER_MAX = 200


@dataclass
class SourcesAndUses:
    sources: dict[str, float]
    uses: dict[str, float]

    @property
    def total_sources(self) -> float:
        return sum(self.sources.values())

    @property
    def total_uses(self) -> float:
        return sum(self.uses.values())


@dataclass
class ReturnsSummary:
    exit_year: int
    exit_ebitda: float
    exit_multiple: float
    exit_ev: float
    exit_net_debt: float
    exit_equity: float
    sponsor_equity: float
    moic: float
    irr: float
    value_bridge: dict[str, float]


@dataclass
class LBOResult:
    assumptions: Assumptions
    entry_ev: float
    sources_uses: SourcesAndUses
    years: list[int]
    income: dict[str, list[float]] = field(default_factory=dict)
    cash_flow: dict[str, list[float]] = field(default_factory=dict)
    debt: dict[str, list[float]] = field(default_factory=dict)
    credit: dict[str, list[float]] = field(default_factory=dict)
    returns: ReturnsSummary | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def sponsor_equity(self) -> float:
        return self.sources_uses.sources["Sponsor Equity"]


def _rate(sofr: float, spread: float, floor: float) -> float:
    return max(sofr, floor) + spread


def build_sources_uses(a: Assumptions) -> tuple[float, SourcesAndUses]:
    t, fin = a.transaction, a.financing
    entry_ev = t.ltm_ebitda * t.entry_multiple
    equity_purchase = entry_ev - (t.existing_debt - t.existing_cash)

    term_loan = fin.term_loan.ebitda_multiple * t.ltm_ebitda
    notes = fin.senior_notes.ebitda_multiple * t.ltm_ebitda
    revolver = fin.revolver.drawn_at_close
    new_debt = term_loan + notes + revolver

    uses = {
        "Purchase of Equity": equity_purchase,
        "Refinance Existing Debt": t.existing_debt,
        "Transaction Fees": t.transaction_fee_pct * entry_ev,
        "Financing Fees": t.financing_fee_pct * new_debt,
        "Cash to Balance Sheet": t.min_cash,
    }
    non_equity_sources = {
        "Revolver": revolver,
        "Term Loan B": term_loan,
        "Senior Notes": notes,
        "Existing Cash": t.existing_cash,
    }
    sponsor_equity = sum(uses.values()) - sum(non_equity_sources.values())
    if sponsor_equity <= 0:
        raise ValueError("Debt and existing cash exceed total uses; sponsor equity would be <= 0")
    sources = {**non_equity_sources, "Sponsor Equity": sponsor_equity}
    return entry_ev, SourcesAndUses(sources=sources, uses=uses)


def run_lbo(a: Assumptions) -> LBOResult:
    """Run the full LBO for the configured holding period."""
    t, op, fin = a.transaction, a.operating, a.financing
    n = t.holding_period
    entry_ev, su = build_sources_uses(a)
    res = LBOResult(assumptions=a, entry_ev=entry_ev, sources_uses=su, years=list(range(n + 1)))

    # ---------------- Operating model ----------------
    rev = [t.ltm_revenue]
    for g in op.revenue_growth[:n]:
        rev.append(rev[-1] * (1 + g))
    ebitda = [t.ltm_ebitda] + [rev[i] * op.ebitda_margin[i - 1] for i in range(1, n + 1)]
    da = [r * op.da_pct_revenue for r in rev]
    capex = [r * op.capex_pct_revenue for r in rev]
    nwc = [r * op.nwc_pct_revenue for r in rev]
    d_nwc = [0.0] + [nwc[i] - nwc[i - 1] for i in range(1, n + 1)]
    fin_fees = su.uses["Financing Fees"]
    fee_amort = [0.0] + [
        fin_fees / t.financing_fee_amort_years if i <= t.financing_fee_amort_years else 0.0
        for i in range(1, n + 1)
    ]

    # ---------------- Debt schedule ----------------
    rv, tl, sn = fin.revolver, fin.term_loan, fin.senior_notes
    tl_orig = su.sources["Term Loan B"]
    R, T, N, C = [su.sources["Revolver"]], [tl_orig], [su.sources["Senior Notes"]], [t.min_cash]

    keys_is = ["Revenue", "EBITDA", "D&A", "EBIT", "Interest Expense", "Financing Fee Amortization",
               "Pre-Tax Income", "Taxes", "Net Income"]
    keys_cf = ["Net Income", "D&A", "Financing Fee Amortization", "(Increase) in NWC", "Capex",
               "Levered Free Cash Flow", "Mandatory Amortization", "Revolver Draw / (Repayment)",
               "Optional Term Loan Prepayment", "Net Change in Cash"]
    keys_debt = ["Revolver", "Term Loan B", "Senior Notes", "Total Debt", "Cash", "Net Debt",
                 "Revolver Rate", "Term Loan Rate", "Notes Coupon",
                 "Revolver Interest", "Undrawn Fee", "Term Loan Interest", "Notes Interest"]
    inc = {k: [0.0] * (n + 1) for k in keys_is}
    cf = {k: [0.0] * (n + 1) for k in keys_cf}
    dbt = {k: [0.0] * (n + 1) for k in keys_debt}

    for i in range(1, n + 1):
        sofr = fin.sofr[i - 1]
        r_rate = _rate(sofr, rv.spread, rv.sofr_floor)
        t_rate = _rate(sofr, tl.spread, tl.sofr_floor)
        r0, t0, n0, c0 = R[-1], T[-1], N[-1], C[-1]
        mandatory = min(tl.amortization_pct * tl_orig, t0)

        r1, t1 = r0, t0 - mandatory  # initial guess: no sweep / no draw
        for _ in range(ITER_MAX):
            avg = (lambda b, e: (b + e) / 2) if fin.average_balance_interest else (lambda b, e: b)
            r_int = r_rate * avg(r0, r1)
            undrawn = rv.undrawn_fee * max(rv.commitment - avg(r0, r1), 0.0)
            t_int = t_rate * avg(t0, t1)
            n_int = sn.coupon * n0  # bullet, no paydown during the hold
            interest = r_int + undrawn + t_int + n_int

            ebit = ebitda[i] - da[i]
            pretax = ebit - interest - fee_amort[i]
            taxes = max(pretax, 0.0) * op.tax_rate  # simplification: no NOL carryforward
            ni = pretax - taxes
            lfcf = ni + da[i] + fee_amort[i] - d_nwc[i] - capex[i]

            cash_avail = c0 - t.min_cash + lfcf - mandatory
            if cash_avail < 0:
                draw = min(-cash_avail, rv.commitment - r0)
                repay, sweep = 0.0, 0.0
            else:
                draw = 0.0
                repay = min(cash_avail, r0)
                sweep = min((cash_avail - repay) * tl.cash_sweep_pct, t0 - mandatory)
            new_r1 = r0 + draw - repay
            new_t1 = t0 - mandatory - sweep
            converged = abs(new_r1 - r1) < ITER_TOL and abs(new_t1 - t1) < ITER_TOL
            r1, t1 = new_r1, new_t1
            if converged:
                break
        else:  # pragma: no cover - defensive
            res.warnings.append(f"Year {i}: interest circularity did not converge")

        c1 = c0 + lfcf - mandatory + draw - repay - sweep
        if c1 < t.min_cash - 1e-6:
            res.warnings.append(
                f"Year {i}: revolver fully drawn; cash falls to {c1:,.1f} (below minimum {t.min_cash:,.1f})"
            )
        R.append(r1); T.append(t1); N.append(n0); C.append(c1)

        for k, v in zip(keys_is, [rev[i], ebitda[i], da[i], ebit, interest, fee_amort[i], pretax, taxes, ni]):
            inc[k][i] = v
        for k, v in zip(keys_cf, [ni, da[i], fee_amort[i], -d_nwc[i], -capex[i], lfcf, -mandatory,
                                  draw - repay, -sweep, c1 - c0]):
            cf[k][i] = v
        for k, v in zip(["Revolver Rate", "Term Loan Rate", "Notes Coupon", "Revolver Interest",
                         "Undrawn Fee", "Term Loan Interest", "Notes Interest"],
                        [r_rate, t_rate, sn.coupon, r_int, undrawn, t_int, n_int]):
            dbt[k][i] = v

    inc["Revenue"][0], inc["EBITDA"][0], inc["D&A"][0] = rev[0], ebitda[0], da[0]
    inc["EBIT"][0] = ebitda[0] - da[0]
    dbt["Revolver"], dbt["Term Loan B"], dbt["Senior Notes"], dbt["Cash"] = R, T, N, C
    dbt["Total Debt"] = [R[i] + T[i] + N[i] for i in range(n + 1)]
    dbt["Net Debt"] = [dbt["Total Debt"][i] - C[i] for i in range(n + 1)]

    res.income, res.cash_flow, res.debt = inc, cf, dbt
    res.credit = {
        "Total Debt / EBITDA": [dbt["Total Debt"][i] / ebitda[i] for i in range(n + 1)],
        "Net Debt / EBITDA": [dbt["Net Debt"][i] / ebitda[i] for i in range(n + 1)],
        "EBITDA / Interest": [None] + [ebitda[i] / inc["Interest Expense"][i] if inc["Interest Expense"][i] else None
                                       for i in range(1, n + 1)],
        "Cumulative Debt Paydown %": [1 - dbt["Total Debt"][i] / dbt["Total Debt"][0] for i in range(n + 1)],
    }
    res.returns = _returns(res)
    return res


def _returns(res: LBOResult) -> ReturnsSummary:
    a = res.assumptions
    n = a.transaction.holding_period
    exit_ebitda = res.income["EBITDA"][n]
    exit_mult = a.transaction.exit_multiple
    exit_ev = exit_ebitda * exit_mult
    exit_nd = res.debt["Net Debt"][n]
    exit_eq = exit_ev - exit_nd
    eq0 = res.sponsor_equity

    # Value creation bridge: reconciles sponsor equity -> exit equity exactly.
    entry_mult, ltm_ebitda = a.transaction.entry_multiple, a.transaction.ltm_ebitda
    uses = res.sources_uses.uses
    bridge = {
        "Sponsor Equity Invested": eq0,
        "EBITDA Growth": (exit_ebitda - ltm_ebitda) * entry_mult,
        "Multiple Expansion / (Contraction)": (exit_mult - entry_mult) * exit_ebitda,
        "Debt Paydown & Cash Build": res.debt["Net Debt"][0] - exit_nd,
        "Transaction & Financing Fees": -(uses["Transaction Fees"] + uses["Financing Fees"]),
    }
    bridge["Exit Equity Value"] = sum(bridge.values())

    flows = [-eq0] + [0.0] * (n - 1) + [exit_eq]
    return ReturnsSummary(
        exit_year=n, exit_ebitda=exit_ebitda, exit_multiple=exit_mult, exit_ev=exit_ev,
        exit_net_debt=exit_nd, exit_equity=exit_eq, sponsor_equity=eq0,
        moic=moic(eq0, exit_eq), irr=irr(flows), value_bridge=bridge,
    )
