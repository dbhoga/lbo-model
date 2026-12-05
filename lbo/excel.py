"""Export an LBO result to a formatted, banker-style Excel workbook.

Formatting follows common IB conventions: blue font = hard-coded inputs,
black = calculations, numbers in $mm with negatives in parentheses,
multiples shown as 0.0x, gridlines off, panes frozen on the year header.
"""
from __future__ import annotations

import math
from pathlib import Path

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.formatting.rule import ColorScaleRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .model import LBOResult
from .sensitivity import SensitivityTable, default_tables, label

NAVY = "1F3864"
LIGHT = "D9E1F2"
INPUT_BLUE = "0000FF"
FMT_MM = '#,##0.0_);(#,##0.0);"–"_)'
FMT_PCT = '0.0%_);(0.0%);"–"_)'
FMT_RATE = '0.00%'
FMT_X = '0.0"x"'
FMT_X2 = '0.00"x"'

TITLE = Font(name="Calibri", size=14, bold=True, color=NAVY)
HDR_FONT = Font(name="Calibri", bold=True, color="FFFFFF")
HDR_FILL = PatternFill("solid", fgColor=NAVY)
SUB_FILL = PatternFill("solid", fgColor=LIGHT)
BOLD = Font(name="Calibri", bold=True)
REG = Font(name="Calibri")
INPUT = Font(name="Calibri", color=INPUT_BLUE)
TOP = Border(top=Side(style="thin"))
CENTER = Alignment(horizontal="center")


def _header(ws, row: int, labels: list[str], start_col: int = 1) -> None:
    for j, text in enumerate(labels):
        c = ws.cell(row=row, column=start_col + j, value=text)
        c.font, c.fill = HDR_FONT, HDR_FILL
        if j:
            c.alignment = CENTER


def _section(ws, row: int, text: str, width: int) -> None:
    for j in range(width):
        ws.cell(row=row, column=1 + j).fill = SUB_FILL
    ws.cell(row=row, column=1, value=text).font = BOLD


def _put(ws, row: int, col: int, value, fmt: str = FMT_MM, font: Font | None = None, total: bool = False):
    if isinstance(value, float) and math.isnan(value):
        value = "n/a"
    c = ws.cell(row=row, column=col, value=value)
    c.number_format = fmt
    if font:
        c.font = font
    if total:
        c.font, c.border = BOLD, TOP
    return c


def _year_labels(res: LBOResult) -> list[str]:
    return ["LTM / Close"] + [f"Year {y}" for y in res.years[1:]]


def _series_block(ws, row: int, res: LBOResult, series: dict, rows: list[tuple], start_year: int = 0) -> int:
    """rows: (label, key, fmt, is_total). Writes one line per item across years."""
    for text, key, fmt, total in rows:
        ws.cell(row=row, column=1, value=text).font = BOLD if total else REG
        for i in range(start_year, len(res.years)):
            v = series[key][i]
            if v is not None:
                _put(ws, row, 2 + i, v, fmt, total=total)
        row += 1
    return row


def _summary(wb: Workbook, res: LBOResult) -> None:
    a, t, fin = res.assumptions, res.assumptions.transaction, res.assumptions.financing
    ws = wb.active
    ws.title = "Summary"
    ws.sheet_view.showGridLines = False
    ws["A1"] = f"{a.company}: Leveraged Buyout Summary"
    ws["A1"].font = TITLE
    ws["A2"] = "$ in millions, except multiples. Blue = input, black = calculation."
    ws["A2"].font = Font(italic=True, color="808080")

    # Transaction assumptions
    r = 4
    _header(ws, r, ["Transaction Assumptions", ""])
    items = [
        ("LTM Revenue", t.ltm_revenue, FMT_MM, True),
        ("LTM EBITDA", t.ltm_ebitda, FMT_MM, True),
        ("Entry Multiple (EV / EBITDA)", t.entry_multiple, FMT_X, True),
        ("Entry Enterprise Value", res.entry_ev, FMT_MM, False),
        ("Exit Multiple", t.exit_multiple, FMT_X, True),
        ("Holding Period (years)", t.holding_period, "0", True),
        ("Minimum Cash", t.min_cash, FMT_MM, True),
        ("Transaction Fees (% EV)", t.transaction_fee_pct, FMT_PCT, True),
        ("Financing Fees (% Debt)", t.financing_fee_pct, FMT_PCT, True),
        ("Tax Rate", a.operating.tax_rate, FMT_PCT, True),
    ]
    for text, v, fmt, is_input in items:
        r += 1
        ws.cell(row=r, column=1, value=text)
        _put(ws, r, 2, v, fmt, INPUT if is_input else None)

    # Financing terms
    r += 2
    _header(ws, r, ["Financing", "x EBITDA", "Amount"])
    _header(ws, r, ["Pricing", "", ""], start_col=5)
    su = res.sources_uses
    terms = [
        ("Revolver", None, su.sources["Revolver"], f"SOFR + {fin.revolver.spread*1e4:.0f} bps, ${fin.revolver.commitment:,.0f}mm commitment"),
        ("Term Loan B", fin.term_loan.ebitda_multiple, su.sources["Term Loan B"],
         f"SOFR + {fin.term_loan.spread*1e4:.0f} bps ({fin.term_loan.sofr_floor:.2%} floor), {fin.term_loan.amortization_pct:.0%} amort., {fin.term_loan.cash_sweep_pct:.0%} sweep"),
        ("Senior Notes", fin.senior_notes.ebitda_multiple, su.sources["Senior Notes"], f"{fin.senior_notes.coupon:.2%} fixed, bullet"),
    ]
    for text, mult, amt, pricing in terms:
        r += 1
        ws.cell(row=r, column=1, value=text)
        if mult is not None:
            _put(ws, r, 2, mult, FMT_X, INPUT)
        _put(ws, r, 3, amt)
        ws.cell(row=r, column=5, value=pricing)
    r += 1
    ws.cell(row=r, column=1, value="Total Debt").font = BOLD
    total_debt = su.sources["Revolver"] + su.sources["Term Loan B"] + su.sources["Senior Notes"]
    _put(ws, r, 2, total_debt / t.ltm_ebitda, FMT_X, total=True)
    _put(ws, r, 3, total_debt, total=True)

    # Sources & Uses (side by side)
    r += 2
    _header(ws, r, ["Sources", "$mm", "% Total"])
    _header(ws, r, ["Uses", "$mm", "% Total"], start_col=5)
    srcs, uses = list(su.sources.items()), list(su.uses.items())
    for k in range(max(len(srcs), len(uses))):
        rr = r + 1 + k
        if k < len(srcs):
            ws.cell(row=rr, column=1, value=srcs[k][0])
            _put(ws, rr, 2, srcs[k][1]); _put(ws, rr, 3, srcs[k][1] / su.total_sources, FMT_PCT)
        if k < len(uses):
            ws.cell(row=rr, column=5, value=uses[k][0])
            _put(ws, rr, 6, uses[k][1]); _put(ws, rr, 7, uses[k][1] / su.total_uses, FMT_PCT)
    r += 1 + max(len(srcs), len(uses))
    ws.cell(row=r, column=1, value="Total Sources").font = BOLD
    _put(ws, r, 2, su.total_sources, total=True); _put(ws, r, 3, 1.0, FMT_PCT, total=True)
    ws.cell(row=r, column=5, value="Total Uses").font = BOLD
    _put(ws, r, 6, su.total_uses, total=True); _put(ws, r, 7, 1.0, FMT_PCT, total=True)

    # Returns
    ret = res.returns
    r += 2
    _header(ws, r, ["Returns Analysis", ""])
    for text, v, fmt in [
        ("Exit Year EBITDA", ret.exit_ebitda, FMT_MM),
        ("Exit Multiple", ret.exit_multiple, FMT_X),
        ("Exit Enterprise Value", ret.exit_ev, FMT_MM),
        ("Less: Net Debt at Exit", -ret.exit_net_debt, FMT_MM),
        ("Exit Equity Value", ret.exit_equity, FMT_MM),
        ("Sponsor Equity Invested", ret.sponsor_equity, FMT_MM),
    ]:
        r += 1
        ws.cell(row=r, column=1, value=text)
        _put(ws, r, 2, v, fmt)
    r += 1
    ws.cell(row=r, column=1, value="MOIC").font = BOLD
    _put(ws, r, 2, ret.moic, FMT_X2, total=True)
    r += 1
    ws.cell(row=r, column=1, value="IRR").font = BOLD
    _put(ws, r, 2, ret.irr, FMT_PCT, total=True)

    # Value creation bridge
    r += 2
    _header(ws, r, ["Value Creation Bridge", "$mm", "% of Gain"])
    gain = ret.exit_equity - ret.sponsor_equity
    for k, v in ret.value_bridge.items():
        r += 1
        is_total = k == "Exit Equity Value"
        ws.cell(row=r, column=1, value=k).font = BOLD if is_total else REG
        _put(ws, r, 2, v, total=is_total)
        if k not in ("Sponsor Equity Invested", "Exit Equity Value") and gain:
            _put(ws, r, 3, v / gain, FMT_PCT)

    if res.warnings:
        r += 2
        ws.cell(row=r, column=1, value="Model warnings").font = Font(bold=True, color="C00000")
        for w in res.warnings:
            r += 1
            ws.cell(row=r, column=1, value=w).font = Font(color="C00000")

    for col, width in zip("ABCDEFG", [30, 12, 12, 3, 26, 12, 10]):
        ws.column_dimensions[col].width = width


def _operating(wb: Workbook, res: LBOResult) -> None:
    ws = wb.create_sheet("Operating Model")
    ws.sheet_view.showGridLines = False
    op = res.assumptions.operating
    n = len(res.years)
    ws["A1"] = "Operating Model & Free Cash Flow"
    ws["A1"].font = TITLE
    _header(ws, 3, ["$mm"] + _year_labels(res))
    ws.freeze_panes = "B4"

    r = 4
    _section(ws, r, "Assumptions", n + 1); r += 1
    ws.cell(row=r, column=1, value="Revenue Growth")
    for i in range(1, n):
        _put(ws, r, 2 + i, op.revenue_growth[i - 1], FMT_PCT, INPUT)
    r += 1
    ws.cell(row=r, column=1, value="EBITDA Margin")
    _put(ws, r, 2, res.income["EBITDA"][0] / res.income["Revenue"][0], FMT_PCT)
    for i in range(1, n):
        _put(ws, r, 2 + i, op.ebitda_margin[i - 1], FMT_PCT, INPUT)
    r += 1
    for text, v in [("D&A (% Revenue)", op.da_pct_revenue), ("Capex (% Revenue)", op.capex_pct_revenue),
                    ("NWC (% Revenue)", op.nwc_pct_revenue), ("Tax Rate", op.tax_rate)]:
        ws.cell(row=r, column=1, value=text)
        for i in range(1, n):
            _put(ws, r, 2 + i, v, FMT_PCT, INPUT)
        r += 1

    r += 1
    _section(ws, r, "Income Statement", n + 1); r += 1
    r = _series_block(ws, r, res, res.income, [
        ("Revenue", "Revenue", FMT_MM, True),
        ("EBITDA", "EBITDA", FMT_MM, True),
        ("Less: D&A", "D&A", FMT_MM, False),
        ("EBIT", "EBIT", FMT_MM, True),
    ])
    r = _series_block(ws, r, res, res.income, [
        ("Less: Interest Expense", "Interest Expense", FMT_MM, False),
        ("Less: Financing Fee Amortization", "Financing Fee Amortization", FMT_MM, False),
        ("Pre-Tax Income", "Pre-Tax Income", FMT_MM, True),
        ("Less: Taxes", "Taxes", FMT_MM, False),
        ("Net Income", "Net Income", FMT_MM, True),
    ], start_year=1)

    r += 1
    _section(ws, r, "Cash Flow & Debt Repayment", n + 1); r += 1
    r = _series_block(ws, r, res, res.cash_flow, [
        ("Net Income", "Net Income", FMT_MM, False),
        ("Plus: D&A", "D&A", FMT_MM, False),
        ("Plus: Financing Fee Amortization", "Financing Fee Amortization", FMT_MM, False),
        ("Less: (Increase) in NWC", "(Increase) in NWC", FMT_MM, False),
        ("Less: Capex", "Capex", FMT_MM, False),
        ("Levered Free Cash Flow", "Levered Free Cash Flow", FMT_MM, True),
        ("Mandatory Amortization", "Mandatory Amortization", FMT_MM, False),
        ("Revolver Draw / (Repayment)", "Revolver Draw / (Repayment)", FMT_MM, False),
        ("Optional Term Loan Prepayment", "Optional Term Loan Prepayment", FMT_MM, False),
        ("Net Change in Cash", "Net Change in Cash", FMT_MM, True),
    ], start_year=1)

    ws.column_dimensions["A"].width = 36
    for i in range(n):
        ws.column_dimensions[get_column_letter(2 + i)].width = 13


def _debt(wb: Workbook, res: LBOResult) -> None:
    ws = wb.create_sheet("Debt Schedule")
    ws.sheet_view.showGridLines = False
    n = len(res.years)
    ws["A1"] = "Debt Schedule & Credit Statistics"
    ws["A1"].font = TITLE
    ws["A2"] = ("Interest on average balances (circular, solved iteratively)"
                if res.assumptions.financing.average_balance_interest else "Interest on beginning balances")
    ws["A2"].font = Font(italic=True, color="808080")
    _header(ws, 3, ["$mm"] + _year_labels(res))
    ws.freeze_panes = "B4"

    r = 4
    _section(ws, r, "Ending Balances", n + 1); r += 1
    bal_start = r
    r = _series_block(ws, r, res, res.debt, [
        ("Revolver", "Revolver", FMT_MM, False),
        ("Term Loan B", "Term Loan B", FMT_MM, False),
        ("Senior Notes", "Senior Notes", FMT_MM, False),
    ])
    bal_end = r - 1
    r = _series_block(ws, r, res, res.debt, [
        ("Total Debt", "Total Debt", FMT_MM, True),
        ("Less: Cash", "Cash", FMT_MM, False),
        ("Net Debt", "Net Debt", FMT_MM, True),
    ])

    r += 1
    _section(ws, r, "Interest Rates", n + 1); r += 1
    ws.cell(row=r, column=1, value="SOFR")
    for i in range(1, n):
        _put(ws, r, 2 + i, res.assumptions.financing.sofr[i - 1], FMT_RATE, INPUT)
    r += 1
    r = _series_block(ws, r, res, res.debt, [
        ("Revolver Rate", "Revolver Rate", FMT_RATE, False),
        ("Term Loan Rate", "Term Loan Rate", FMT_RATE, False),
        ("Senior Notes Coupon", "Notes Coupon", FMT_RATE, False),
    ], start_year=1)

    r += 1
    _section(ws, r, "Interest Expense", n + 1); r += 1
    r = _series_block(ws, r, res, res.debt, [
        ("Revolver Interest", "Revolver Interest", FMT_MM, False),
        ("Revolver Undrawn Fee", "Undrawn Fee", FMT_MM, False),
        ("Term Loan Interest", "Term Loan Interest", FMT_MM, False),
        ("Senior Notes Interest", "Notes Interest", FMT_MM, False),
    ], start_year=1)
    r = _series_block(ws, r, res, res.income, [("Total Interest Expense", "Interest Expense", FMT_MM, True)], start_year=1)

    r += 1
    _section(ws, r, "Credit Statistics", n + 1); r += 1
    r = _series_block(ws, r, res, res.credit, [
        ("Total Debt / EBITDA", "Total Debt / EBITDA", FMT_X, False),
        ("Net Debt / EBITDA", "Net Debt / EBITDA", FMT_X, False),
        ("EBITDA / Interest", "EBITDA / Interest", FMT_X, False),
        ("Cumulative Debt Paydown", "Cumulative Debt Paydown %", FMT_PCT, False),
    ])

    chart = BarChart()
    chart.type, chart.grouping, chart.overlap = "col", "stacked", 100
    chart.title = "Debt Paydown by Tranche ($mm)"
    chart.height, chart.width = 8, 16
    chart.add_data(Reference(ws, min_col=1, max_col=1 + n, min_row=bal_start, max_row=bal_end), from_rows=True, titles_from_data=True)
    chart.set_categories(Reference(ws, min_col=2, max_col=1 + n, min_row=3))
    ws.add_chart(chart, f"A{r + 2}")

    ws.column_dimensions["A"].width = 30
    for i in range(n):
        ws.column_dimensions[get_column_letter(2 + i)].width = 13


def _write_table(ws, top: int, tbl: SensitivityTable, base_row, base_col) -> int:
    fmt = FMT_PCT if tbl.metric == "irr" else FMT_X2
    row_fmt = "0" if tbl.row_driver == "transaction.holding_period" else FMT_X
    ncol = len(tbl.col_values)
    ws.cell(row=top, column=1, value=tbl.title).font = BOLD
    c = ws.cell(row=top + 1, column=3, value=label(tbl.col_driver))
    c.font, c.alignment = BOLD, CENTER
    ws.merge_cells(start_row=top + 1, start_column=3, end_row=top + 1, end_column=2 + ncol)
    ws.cell(row=top + 2, column=1, value=label(tbl.row_driver)).font = BOLD
    for j, cv in enumerate(tbl.col_values):
        h = _put(ws, top + 2, 3 + j, cv, FMT_X)
        h.font, h.fill, h.alignment = HDR_FONT, HDR_FILL, CENTER
    for i, rv in enumerate(tbl.row_values):
        h = _put(ws, top + 3 + i, 2, rv, row_fmt)
        h.font, h.fill, h.alignment = HDR_FONT, HDR_FILL, CENTER
        for j, v in enumerate(tbl.values[i]):
            c = _put(ws, top + 3 + i, 3 + j, v, fmt)
            c.alignment = CENTER
            if math.isclose(rv, base_row) and math.isclose(tbl.col_values[j], base_col):
                c.font, c.border = BOLD, Border(*(Side(style="medium"),) * 4)
    rng = f"C{top + 3}:{get_column_letter(2 + ncol)}{top + 2 + len(tbl.row_values)}"
    ws.conditional_formatting.add(rng, ColorScaleRule(
        start_type="min", start_color="F8696B", mid_type="percentile", mid_value=50,
        mid_color="FFEB84", end_type="max", end_color="63BE7B"))
    return top + 4 + len(tbl.row_values)


def _sensitivity(wb: Workbook, res: LBOResult, tables: list[SensitivityTable]) -> None:
    ws = wb.create_sheet("Sensitivity")
    ws.sheet_view.showGridLines = False
    ws["A1"] = "Returns Sensitivity Analysis"
    ws["A1"].font = TITLE
    ws["A2"] = "Each cell re-runs the full model. Base case outlined."
    ws["A2"].font = Font(italic=True, color="808080")
    a = res.assumptions
    lev = a.financing.term_loan.ebitda_multiple + a.financing.senior_notes.ebitda_multiple
    base = {
        "transaction.entry_multiple": a.transaction.entry_multiple,
        "transaction.exit_multiple": a.transaction.exit_multiple,
        "transaction.holding_period": a.transaction.holding_period,
        "total_leverage": lev,
    }
    r = 4
    for tbl in tables:
        r = _write_table(ws, r, tbl, base.get(tbl.row_driver), base.get(tbl.col_driver)) + 1
    ws.column_dimensions["A"].width = 26
    for col in "BCDEFG":
        ws.column_dimensions[col].width = 11


def _page_setup(wb: Workbook) -> None:
    for ws in wb.worksheets:
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True


def export_excel(res: LBOResult, path: str | Path, tables: list[SensitivityTable] | None = None) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    _summary(wb, res)
    _operating(wb, res)
    _debt(wb, res)
    _sensitivity(wb, res, tables if tables is not None else default_tables(res.assumptions))
    _page_setup(wb)
    wb.save(path)
    return path
