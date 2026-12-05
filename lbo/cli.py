"""Command-line interface: ``python -m lbo``."""
from __future__ import annotations

import argparse
import math
from pathlib import Path

import yaml

from .assumptions import Assumptions
from .excel import export_excel
from .model import LBOResult, run_lbo
from .sensitivity import default_tables, label

DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / "configs" / "base_case.yaml"


def _parse_override(s: str) -> tuple[str, object]:
    if "=" not in s:
        raise argparse.ArgumentTypeError(f"--set expects key=value, got {s!r}")
    k, v = s.split("=", 1)
    return k.strip(), yaml.safe_load(v)  # "11" -> 11, "0.05" -> 0.05, "[...]" -> list


def _fmt_row(name: str, values, fmt: str, width: int = 10) -> str:
    cells = ["" if v is None else format(v, fmt) for v in values]
    return f"{name:<30}" + "".join(f"{c:>{width}}" for c in cells)


def print_report(res: LBOResult) -> None:
    a, su, ret = res.assumptions, res.sources_uses, res.returns
    line = "=" * 92
    print(line)
    print(f"{a.company}  |  LBO Summary ($mm)")
    print(line)
    print(f"Entry EV {res.entry_ev:,.1f} ({a.transaction.entry_multiple:.1f}x LTM EBITDA of "
          f"{a.transaction.ltm_ebitda:,.1f})")
    print(f"\n{'SOURCES':<30}{'$mm':>10}     {'USES':<30}{'$mm':>10}")
    s, u = list(su.sources.items()), list(su.uses.items())
    for i in range(max(len(s), len(u))):
        left = f"{s[i][0]:<30}{s[i][1]:>10,.1f}" if i < len(s) else " " * 40
        right = f"{u[i][0]:<30}{u[i][1]:>10,.1f}" if i < len(u) else ""
        print(f"{left}     {right}")
    print(f"{'Total':<30}{su.total_sources:>10,.1f}     {'Total':<30}{su.total_uses:>10,.1f}")

    hdr = ["Close"] + [f"Yr {y}" for y in res.years[1:]]
    print("\n" + f"{'':<30}" + "".join(f"{h:>10}" for h in hdr))
    print(_fmt_row("Revenue", res.income["Revenue"], ",.1f"))
    print(_fmt_row("EBITDA", res.income["EBITDA"], ",.1f"))
    print(_fmt_row("Levered FCF", [None] + res.cash_flow["Levered Free Cash Flow"][1:], ",.1f"))
    print(_fmt_row("Total Debt", res.debt["Total Debt"], ",.1f"))
    print(_fmt_row("Total Debt / EBITDA", res.credit["Total Debt / EBITDA"], ".1f"))
    print(_fmt_row("EBITDA / Interest", res.credit["EBITDA / Interest"], ".1f"))

    print(f"\nExit (Year {ret.exit_year}): EV {ret.exit_ev:,.1f} at {ret.exit_multiple:.1f}x, "
          f"net debt {ret.exit_net_debt:,.1f}, equity {ret.exit_equity:,.1f}")
    print(f"Sponsor equity {ret.sponsor_equity:,.1f}  ->  MOIC {ret.moic:.2f}x  |  IRR {ret.irr:.1%}")
    print("\nValue creation bridge:")
    for k, v in ret.value_bridge.items():
        print(f"  {k:<36}{v:>10,.1f}")
    for w in res.warnings:
        print(f"WARNING: {w}")


def print_table(tbl) -> None:
    fmt = (lambda v: "n/a" if math.isnan(v) else f"{v:.1%}") if tbl.metric == "irr" else \
          (lambda v: "n/a" if math.isnan(v) else f"{v:.2f}x")
    print(f"\n{tbl.title}")
    print(f"{label(tbl.row_driver) + ' \\ ' + label(tbl.col_driver):<44}"
          + "".join(f"{c:>9.1f}x" for c in tbl.col_values))
    for rv, row in zip(tbl.row_values, tbl.values):
        print(f"{rv:<44}" + "".join(f"{fmt(v):>10}" for v in row))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="lbo", description="Run a leveraged buyout model.")
    p.add_argument("-c", "--config", default=str(DEFAULT_CONFIG), help="YAML assumptions file")
    p.add_argument("-o", "--excel", help="write a formatted Excel workbook to this path")
    p.add_argument("--set", dest="overrides", action="append", default=[], type=_parse_override,
                   metavar="KEY=VALUE", help="override an assumption, e.g. --set transaction.exit_multiple=11")
    p.add_argument("--no-sensitivity", action="store_true", help="skip sensitivity tables")
    args = p.parse_args(argv)

    a = Assumptions.from_yaml(args.config)
    if args.overrides:
        a = a.with_overrides(**dict(args.overrides))
    res = run_lbo(a)
    print_report(res)

    tables = [] if args.no_sensitivity else default_tables(a)
    for t in tables:
        print_table(t)
    if args.excel:
        out = export_excel(res, args.excel, tables)
        print(f"\nExcel workbook written to {out}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
