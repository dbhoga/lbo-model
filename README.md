# LBO Model: Leveraged Buyout Analysis in Python

A leveraged buyout model built the way private equity associates and investment banking analysts build one in Excel: **sources & uses → operating model → debt schedule with cash sweep → exit and returns → sensitivity tables**. It runs from a single YAML file of assumptions and exports a formatted, banker-style Excel workbook.

The example deal is a sponsor buyout of **Atlas Industrial Co.**, a hypothetical industrial company (all figures are illustrative).

```
Sponsor equity 508.8  ->  MOIC 2.40x  |  IRR 19.2%
```

## What it models

| Step | Details |
|---|---|
| **Sources & Uses** | Purchase of equity, refinancing of existing debt, transaction fees (% of EV), financing fees (% of debt), minimum cash. Sponsor equity is the plug. |
| **Operating model** | Revenue growth and EBITDA margin by year, D&A, capex, and net working capital as % of revenue, taxes. Builds to **levered free cash flow**. |
| **Debt schedule** | Three tranches: **revolver** (SOFR + spread, undrawn fee), **Term Loan B** (SOFR + spread with floor, 1% mandatory amortization, excess-cash sweep), **senior notes** (fixed coupon, bullet). The revolver draws automatically to cover shortfalls. |
| **Interest circularity** | Interest is charged on *average* balances, which creates the classic LBO circular reference (interest → cash flow → paydown → interest). It is solved by fixed-point iteration, the same way Excel's iterative calculation does. Can be switched to beginning balances. |
| **Returns** | Exit EV at an exit multiple, less net debt, gives exit equity. **IRR** and **MOIC** for the sponsor. |
| **Value creation bridge** | Splits the equity gain into **EBITDA growth, multiple expansion, and debt paydown**, less fees. It reconciles exactly to exit equity. |
| **Credit statistics** | Total and net leverage (Debt / EBITDA), interest coverage (EBITDA / interest), cumulative paydown. |
| **Sensitivity tables** | IRR and MOIC across entry × exit multiple, IRR across leverage × exit multiple, and IRR across exit year × exit multiple. Every cell re-runs the full model. |
| **Excel export** | Four tabs (Summary, Operating Model, Debt Schedule, Sensitivity) with IB formatting conventions: blue inputs, black calculations, $mm with negatives in parentheses, `0.0x` multiples, heat-mapped sensitivities, and a debt paydown chart. |

## Quick start

```bash
git clone <this repo> && cd lbo-model
pip install -r requirements.txt

python -m lbo                                   # base case, prints the summary and sensitivity tables
python -m lbo -o output/Atlas_LBO.xlsx          # also writes the Excel workbook
python -m lbo -c configs/downside_case.yaml     # downside scenario
python -m lbo --set transaction.exit_multiple=11 --set financing.term_loan.ebitda_multiple=4.5
pytest                                          # 16 tests
```

Ready-made workbooks are in [`examples/`](examples/).

### Use it as a library

```python
from lbo import Assumptions, run_lbo, sensitivity_table

a = Assumptions.from_yaml("configs/base_case.yaml")
res = run_lbo(a)
print(f"IRR {res.returns.irr:.1%}, MOIC {res.returns.moic:.2f}x")

# What if we pay 11x instead of 10x?
print(run_lbo(a.with_overrides(**{"transaction.entry_multiple": 11.0})).returns.irr)
```

## Base case results

**Sources & Uses ($mm)**

| Sources | $mm | | Uses | $mm |
|---|---:|---|---|---:|
| Term Loan B (4.0x) | 400.0 | | Purchase of Equity | 880.0 |
| Senior Notes (1.5x) | 150.0 | | Refinance Existing Debt | 150.0 |
| Existing Cash | 30.0 | | Transaction Fees | 20.0 |
| Sponsor Equity | 508.8 | | Financing Fees | 13.8 |
| | | | Cash to Balance Sheet | 25.0 |
| **Total** | **1,088.8** | | **Total** | **1,088.8** |

**Projections and deleveraging ($mm)**

| | Close | Yr 1 | Yr 2 | Yr 3 | Yr 4 | Yr 5 |
|---|---:|---:|---:|---:|---:|---:|
| Revenue | 500.0 | 540.0 | 577.8 | 612.5 | 643.1 | 675.2 |
| EBITDA | 100.0 | 110.7 | 121.3 | 131.7 | 141.5 | 148.6 |
| Levered FCF | | 32.7 | 42.7 | 53.1 | 63.2 | 71.1 |
| Total Debt | 550.0 | 517.3 | 474.6 | 421.5 | 358.3 | 287.3 |
| Debt / EBITDA | 5.5x | 4.7x | 3.9x | 3.2x | 2.5x | 1.9x |

**Returns:** exit at 10.0x Year 5 EBITDA → EV $1,485.5mm, less net debt $262.3mm → equity $1,223.3mm. **2.40x MOIC, 19.2% IRR.**

**Where the returns come from:** EBITDA growth $485.5mm (68%), debt paydown $262.7mm (37%), multiple expansion $0 (exit = entry), fees −$33.8mm (−5%).

**IRR sensitivity: entry vs. exit multiple**

| Entry \ Exit | 9.0x | 9.5x | 10.0x | 10.5x | 11.0x |
|---|---:|---:|---:|---:|---:|
| 9.0x | 21.4% | 23.1% | 24.6% | 26.1% | 27.5% |
| 9.5x | 18.6% | 20.2% | 21.7% | 23.2% | 24.5% |
| **10.0x** | 16.1% | 17.7% | **19.2%** | 20.6% | 21.9% |
| 10.5x | 13.9% | 15.5% | 16.9% | 18.3% | 19.6% |
| 11.0x | 12.0% | 13.5% | 14.9% | 16.3% | 17.6% |

The **downside case** (10% revenue drop in Year 1, margin compression, exit at 9.0x) returns **0.91x MOIC / −1.9% IRR**: debt paydown of $106mm is not enough to offset $98mm of multiple contraction and lower EBITDA.

## Key assumptions (base case)

All in [`configs/base_case.yaml`](configs/base_case.yaml).

- **Entry:** 10.0x LTM EBITDA of $100mm ($1.0bn EV); existing $150mm debt refinanced, $30mm existing cash used as a source.
- **Leverage:** 5.5x total (4.0x TLB at SOFR + 375 bps with 50 bps floor; 1.5x senior notes at 8.25%); $100mm undrawn revolver at SOFR + 325 bps.
- **SOFR curve:** 4.00% in Year 1 stepping down to 3.50%.
- **Operations:** revenue growth 8% → 5%, EBITDA margin 20.5% → 22%, capex 3.5% of revenue, NWC 10% of revenue, 25% tax rate.
- **Fees:** 2.0% of EV transaction fees (expensed at close), 2.5% financing fees (capitalized, amortized over 7 years).
- **Exit:** Year 5 at 10.0x (no multiple expansion assumed).

## Methodology notes

- **Cash flow waterfall each year:** levered FCF → mandatory TLB amortization → repay any revolver → sweep excess cash (above the minimum) into the TLB → build cash. Shortfalls draw the revolver.
- **Levered FCF** = Net income + D&A + financing fee amortization − increase in NWC − capex.
- **Taxes** are floored at zero (no NOL carryforward). Financing fee amortization is tax deductible.
- **IRR** is computed by bisection on the sponsor's cash flows (equity in at close, equity out at exit), robust even for loss scenarios.
- **Value bridge:** EBITDA growth = ΔEBITDA × entry multiple; multiple expansion = Δmultiple × exit EBITDA; debt paydown = reduction in net debt from close to exit; less fees paid at close.

## Project structure

```
lbo/
  assumptions.py   typed assumptions, YAML loading, scenario overrides
  model.py         sources & uses, operating model, debt schedule, returns
  returns.py       IRR / MOIC
  sensitivity.py   two-way sensitivity tables
  excel.py         formatted Excel export
  cli.py           command-line interface
configs/           base and downside scenarios
examples/          generated Excel workbooks
tests/             16 pytest tests: S&U balance, cash and debt roll-forward ties, circularity, bridge reconciliation
```

## Limitations and roadmap

- Annual periods; no quarterly model or mid-year convention.
- Excel output holds values, not live formulas. A formula-linked version is a natural next step.
- No management rollover or option pool, dividend recaps, PIK debt, or call premiums on the notes.
- No NOL carryforward or interest deductibility cap (US 163(j)).
- Single exit; no partial exits or interim distributions.

## License

MIT
