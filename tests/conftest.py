import pytest

from housing.sources import Source


@pytest.fixture
def source():
    return Source(
        name="prices",
        url="https://example.test/prices.csv",
        select="select zip, price from src where state = 'CA'",
        columns=("zip", "price"),
        min_rows=2,
    )
