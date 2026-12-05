"""Return metrics: IRR and MOIC."""
from __future__ import annotations

from collections.abc import Sequence


def npv(rate: float, cash_flows: Sequence[float]) -> float:
    return sum(cf / (1 + rate) ** t for t, cf in enumerate(cash_flows))


def irr(cash_flows: Sequence[float], lo: float = -0.9999, hi: float = 10.0, tol: float = 1e-10) -> float:
    """Internal rate of return for annual cash flows (index = year), by bisection.

    Bisection is slower than Newton's method but cannot diverge, which matters
    when sensitivity tables push the model into deep-loss scenarios.
    Returns ``nan`` if the cash flows never change sign.
    """
    if not (any(cf < 0 for cf in cash_flows) and any(cf > 0 for cf in cash_flows)):
        return float("nan")
    f_lo, f_hi = npv(lo, cash_flows), npv(hi, cash_flows)
    if f_lo * f_hi > 0:
        return float("nan")
    for _ in range(500):
        mid = (lo + hi) / 2
        f_mid = npv(mid, cash_flows)
        if abs(f_mid) < tol or (hi - lo) / 2 < tol:
            return mid
        if f_lo * f_mid < 0:
            hi, f_hi = mid, f_mid
        else:
            lo, f_lo = mid, f_mid
    return (lo + hi) / 2


def moic(equity_in: float, equity_out: float) -> float:
    """Multiple on invested capital (gross, before carry/fees)."""
    return equity_out / equity_in
