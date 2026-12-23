import main
from scripts import points


def test_published_csv_is_valid():
    df = points.read_points(main.ROOT / "site" / "points.csv")
    assert not df.is_empty()
