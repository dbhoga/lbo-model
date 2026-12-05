"""Two-way sensitivity tables (the IB "data table")."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .assumptions import Assumptions
from .model import run_lbo

# Virtual driver: total debt / EBITDA, keeping the term loan vs. notes mix constant.
TOTAL_LEVERAGE = "total_leverage"

LABELS = {
    "transaction.entry_multiple": "Entry Multiple",
    "transaction.exit_multiple": "Exit Multiple",
    "transaction.holding_period": "Exit Year",
    TOTAL_LEVERAGE: "Total Leverage (x EBITDA)",
}


@dataclass
class SensitivityTable:
    row_driver: str
    col_driver: str
    row_values: list[float]
    col_values: list[float]
    metric: str
    values: list[list[float]]  # values[row][col]

    @property
    def title(self) -> str:
        return f"{self.metric.upper()}: {label(self.row_driver)} vs. {label(self.col_driver)}"


def label(driver: str) -> str:
    return LABELS.get(driver, driver)


def _apply(a: Assumptions, driver: str, value: float) -> Assumptions:
    if driver == TOTAL_LEVERAGE:
        tl, sn = a.financing.term_loan, a.financing.senior_notes
        base = tl.ebitda_multiple + sn.ebitda_multiple
        scale = value / base
        return a.with_overrides(**{
            "financing.term_loan.ebitda_multiple": tl.ebitda_multiple * scale,
            "financing.senior_notes.ebitda_multiple": sn.ebitda_multiple * scale,
        })
    if driver == "transaction.holding_period":
        value = int(value)
    return a.with_overrides(**{driver: value})


def sensitivity_table(
    a: Assumptions,
    row_driver: str,
    row_values: Sequence[float],
    col_driver: str,
    col_values: Sequence[float],
    metric: str = "irr",
) -> SensitivityTable:
    """Re-run the full model for every (row, col) pair and record IRR or MOIC."""
    if metric not in ("irr", "moic"):
        raise ValueError("metric must be 'irr' or 'moic'")
    grid = []
    for rv in row_values:
        row = []
        for cv in col_values:
            try:
                r = run_lbo(_apply(_apply(a, row_driver, rv), col_driver, cv)).returns
                row.append(getattr(r, metric))
            except ValueError:
                row.append(float("nan"))  # infeasible combination (e.g. negative equity check)
        grid.append(row)
    return SensitivityTable(row_driver, col_driver, list(row_values), list(col_values), metric, grid)


def default_tables(a: Assumptions) -> list[SensitivityTable]:
    """Standard set of tables shown in the Excel output and CLI."""
    t = a.transaction
    lev = a.financing.term_loan.ebitda_multiple + a.financing.senior_notes.ebitda_multiple
    entry = [t.entry_multiple + d for d in (-1.0, -0.5, 0.0, 0.5, 1.0)]
    exit_ = [t.exit_multiple + d for d in (-1.0, -0.5, 0.0, 0.5, 1.0)]
    levs = [lev + d for d in (-1.0, -0.5, 0.0, 0.5, 1.0)]
    years = list(range(max(1, t.holding_period - 2), min(a.projection_years, t.holding_period + 2) + 1))
    return [
        sensitivity_table(a, "transaction.entry_multiple", entry, "transaction.exit_multiple", exit_, "irr"),
        sensitivity_table(a, "transaction.entry_multiple", entry, "transaction.exit_multiple", exit_, "moic"),
        sensitivity_table(a, TOTAL_LEVERAGE, levs, "transaction.exit_multiple", exit_, "irr"),
        sensitivity_table(a, "transaction.holding_period", years, "transaction.exit_multiple", exit_, "irr"),
    ]
