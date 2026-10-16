import pytest
from openpyxl import Workbook

from whitepages_scraper.input_reader import InputFileError, read_addresses


def test_reads_csv_with_aliased_headers(tmp_path):
    f = tmp_path / "in.csv"
    f.write_text(
        "Street Address,Apt,City,State,Zip Code\n"
        "123 Main St,,Springfield,IL,62701\n"
        "\n"
        "9 Oak Ave,Unit 2,Boston,MA,2108\n",
        encoding="utf-8-sig",
    )
    addrs = read_addresses(f)
    assert [a.address1 for a in addrs] == ["123 Main St", "9 Oak Ave"]
    assert addrs[1].address2 == "Unit 2"
    assert addrs[1].zip_code == "02108"  # leading zero restored
    assert addrs[1].source_row == 4


def test_reads_xlsx_with_numeric_zip(tmp_path):
    f = tmp_path / "in.xlsx"
    wb = Workbook()
    wb.active.append(["address", "city", "state", "zip"])
    wb.active.append(["1 Elm St", "Portland", "OR", 97201])
    wb.save(f)
    (addr,) = read_addresses(f)
    assert addr.zip_code == "97201"
    assert addr.one_line() == "1 Elm St, Portland, OR 97201"


def test_key_normalizes_case_and_spacing(tmp_path):
    f = tmp_path / "in.csv"
    f.write_text("street,city,state,zip\n123  main st,springfield,il,62701-1234\n123 MAIN ST,Springfield,IL,62701\n")
    a, b = read_addresses(f)
    assert a.key == b.key


def test_missing_required_column(tmp_path):
    f = tmp_path / "in.csv"
    f.write_text("street,zip\n1 Elm St,97201\n")
    with pytest.raises(InputFileError, match="city"):
        read_addresses(f)
