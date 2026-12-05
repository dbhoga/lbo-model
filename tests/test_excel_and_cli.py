from openpyxl import load_workbook

from lbo.cli import main
from lbo.excel import export_excel


def test_excel_export(result, tmp_path):
    path = export_excel(result, tmp_path / "lbo.xlsx")
    wb = load_workbook(path)
    assert wb.sheetnames == ["Summary", "Operating Model", "Debt Schedule", "Sensitivity"]


def test_cli_runs(tmp_path, capsys):
    out = tmp_path / "m.xlsx"
    assert main(["-o", str(out), "--set", "transaction.exit_multiple=11"]) == 0
    assert out.exists()
    assert "IRR" in capsys.readouterr().out
