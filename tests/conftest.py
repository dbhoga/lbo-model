import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lbo import Assumptions, run_lbo  # noqa: E402


@pytest.fixture(scope="session")
def base() -> Assumptions:
    return Assumptions.from_yaml(ROOT / "configs" / "base_case.yaml")


@pytest.fixture(scope="session")
def result(base):
    return run_lbo(base)
