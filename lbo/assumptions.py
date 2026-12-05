"""Typed assumptions for the LBO model, loaded from a YAML config."""
from __future__ import annotations

import copy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass
class Transaction:
    ltm_revenue: float
    ltm_ebitda: float
    entry_multiple: float
    existing_debt: float
    existing_cash: float
    min_cash: float
    transaction_fee_pct: float
    financing_fee_pct: float
    financing_fee_amort_years: int
    holding_period: int
    exit_multiple: float


@dataclass
class Operating:
    revenue_growth: list[float]
    ebitda_margin: list[float]
    da_pct_revenue: float
    capex_pct_revenue: float
    nwc_pct_revenue: float
    tax_rate: float


@dataclass
class Revolver:
    commitment: float
    drawn_at_close: float
    spread: float
    sofr_floor: float
    undrawn_fee: float


@dataclass
class TermLoan:
    ebitda_multiple: float
    spread: float
    sofr_floor: float
    amortization_pct: float
    cash_sweep_pct: float


@dataclass
class SeniorNotes:
    ebitda_multiple: float
    coupon: float


@dataclass
class Financing:
    sofr: list[float]
    revolver: Revolver
    term_loan: TermLoan
    senior_notes: SeniorNotes
    average_balance_interest: bool = True


@dataclass
class Assumptions:
    company: str
    transaction: Transaction
    operating: Operating
    financing: Financing

    def __post_init__(self) -> None:
        self.validate()

    @property
    def projection_years(self) -> int:
        """Number of years the per-year assumption lists cover."""
        return min(
            len(self.operating.revenue_growth),
            len(self.operating.ebitda_margin),
            len(self.financing.sofr),
        )

    def validate(self) -> None:
        t, o = self.transaction, self.operating
        if t.ltm_ebitda <= 0:
            raise ValueError("LTM EBITDA must be positive")
        if not 1 <= t.holding_period <= self.projection_years:
            raise ValueError(
                f"holding_period ({t.holding_period}) must be between 1 and the "
                f"number of projection years ({self.projection_years})"
            )
        if not 0 <= o.tax_rate < 1:
            raise ValueError("tax_rate must be in [0, 1)")
        if not 0 <= self.financing.term_loan.cash_sweep_pct <= 1:
            raise ValueError("cash_sweep_pct must be in [0, 1]")

    def with_overrides(self, **overrides: Any) -> "Assumptions":
        """Return a copy with dotted-path overrides, e.g.
        ``a.with_overrides(**{"transaction.exit_multiple": 11.0})``."""
        new = copy.deepcopy(self)
        for path, value in overrides.items():
            obj = new
            *parents, leaf = path.split(".")
            for p in parents:
                obj = getattr(obj, p)
            if not hasattr(obj, leaf):
                raise AttributeError(f"Unknown assumption: {path}")
            setattr(obj, leaf, value)
        new.validate()
        return new

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Assumptions":
        f = d["financing"]
        return cls(
            company=d.get("company", "Target Co."),
            transaction=Transaction(**d["transaction"]),
            operating=Operating(**d["operating"]),
            financing=Financing(
                sofr=f["sofr"],
                revolver=Revolver(**f["revolver"]),
                term_loan=TermLoan(**f["term_loan"]),
                senior_notes=SeniorNotes(**f["senior_notes"]),
                average_balance_interest=f.get("average_balance_interest", True),
            ),
        )

    @classmethod
    def from_yaml(cls, path: str | Path) -> "Assumptions":
        with open(path, encoding="utf-8") as fh:
            return cls.from_dict(yaml.safe_load(fh))
