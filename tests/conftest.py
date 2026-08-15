from pathlib import Path

import pytest

DATA = Path(__file__).parent / "data"


@pytest.fixture(scope="session")
def inputs():
    return DATA / "inputs"


@pytest.fixture(scope="session")
def expected():
    return DATA / "expected"
