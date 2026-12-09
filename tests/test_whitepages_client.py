"""Tests for the Whitepages API client and response mapping.

Response bodies follow the documented Person Search v2 schema
(PersonSearchV2ResponseDto in https://api.whitepages.com/openapi.json).
"""

import httpx
import pytest

from whitepages_scraper.config import Settings
from whitepages_scraper.models import Address
from whitepages_scraper.scraper import (
    PAGE_SIZE,
    WhitepagesApiClient,
    WhitepagesApiError,
    WhitepagesAuthError,
    WhitepagesQuotaError,
)
from whitepages_scraper.whitepages_mapping import lives_at, split_name, to_resident

ADDRESS = Address(address1="123 Main St", address2="Apt 4", city="Springfield", state="IL", zip_code="62701")


def make_settings(**overrides) -> Settings:
    values = dict(database_url="", whitepages_api_key="test-key",
                  whitepages_api_base_url="https://api.example.test",
                  whitepages_max_pages=10, request_delay_seconds=0)
    values.update(overrides)
    return Settings(**values)


def make_client(handler, sleeps=None, **settings) -> WhitepagesApiClient:
    return WhitepagesApiClient(make_settings(**settings), transport=httpx.MockTransport(handler),
                               sleep=(sleeps.append if sleeps is not None else lambda s: None))


def person(name, pid=None, **extra):
    return {"id": pid, "name": name, "is_dead": False, "age": None, "phones": [], **extra}


def page(results, result_count=None, page_no=1):
    count = len(results) if result_count is None else result_count
    return {"results": results, "metadata": {"result_count": count, "page": page_no, "page_size": PAGE_SIZE}}


def test_lookup_sends_documented_request_and_maps_people():
    seen = {}

    def handler(request: httpx.Request):
        seen["path"] = request.url.path
        seen["params"] = dict(request.url.params)
        seen["key"] = request.headers.get("X-Api-Key")
        return httpx.Response(200, json=page([
            person("Jane Q Doe", "P1", age=42, phones=[
                {"number": "(217) 555-0100", "type": "mobile", "score": 92},
                {"number": "(217) 555-0101", "type": "landline", "score": 80},
            ]),
        ]))

    (jane,) = make_client(handler).lookup(ADDRESS)

    assert seen["path"] == "/v2/person/"
    assert seen["key"] == "test-key"
    assert seen["params"] == {"street": "123 Main St Apt 4", "city": "Springfield", "state_code": "IL",
                              "zipcode": "62701", "strict_match": "true",
                              "page": "1", "page_size": "15"}
    assert (jane.first_name, jane.middle_name, jane.last_name, jane.age) == ("Jane", "Q", "Doe", 42)
    assert (jane.cell_phone, jane.home_phone, jane.business_phone) == ("(217) 555-0100", "(217) 555-0101", None)
    assert jane.sex is None


def test_paginates_using_result_count_and_dedupes():
    full = [person(f"Person{i} Doe", f"P{i}") for i in range(PAGE_SIZE)]
    pages = {
        "1": page(full, result_count=17, page_no=1),
        "2": page([person("Person0 Doe", "P0"), person("John Smith")], result_count=17, page_no=2),
    }
    requested = []

    def handler(request):
        requested.append(request.url.params["page"])
        return httpx.Response(200, json=pages[request.url.params["page"]])

    result = make_client(handler).lookup(ADDRESS)

    assert requested == ["1", "2"]
    assert len(result) == PAGE_SIZE + 1  # Person0 deduped; John Smith (no id) kept


def test_bare_list_response_is_accepted():
    result = make_client(lambda r: httpx.Response(200, json=[person("Al Smith", "P9")])).lookup(ADDRESS)
    assert [r.first_name for r in result] == ["Al"]


def test_never_requests_beyond_page_10():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json=page([person(f"P{len(calls)}x{i} X") for i in range(PAGE_SIZE)],
                                             result_count=500))

    make_client(handler, whitepages_max_pages=50).lookup(ADDRESS)
    assert len(calls) == 10


def test_respects_configured_max_pages():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json=page([person(f"P{i} X") for i in range(PAGE_SIZE)], result_count=500))

    make_client(handler, whitepages_max_pages=3).lookup(ADDRESS)
    assert len(calls) == 3


def test_retries_throttle_429_and_5xx_then_succeeds():
    responses = iter([
        httpx.Response(429, json={"message": "Too Many Requests"}, headers={"Retry-After": "7"}),
        httpx.Response(503),
        httpx.Response(200, json=page([person("A B")])),
    ])
    sleeps = []
    result = make_client(lambda r: next(responses), sleeps=sleeps).lookup(ADDRESS)
    assert len(result) == 1
    assert sleeps == [7, 4]  # Retry-After honored, then exponential backoff


@pytest.mark.parametrize("body", [
    {"message": "Limit Exceeded"},
    {"error": "usage_cap_exceeded", "message": "Query cap reached", "limit": 1000, "used": 1000,
     "reset_at": "2026-12-01T00:00:00+00:00", "upgrade_url": "https://example.test"},
])
def test_quota_429_stops_immediately_without_retrying(body):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(429, json=body)

    with pytest.raises(WhitepagesQuotaError):
        make_client(handler).lookup(ADDRESS)
    assert len(calls) == 1


def test_gives_up_after_repeated_server_errors():
    with pytest.raises(WhitepagesApiError, match="500"):
        make_client(lambda r: httpx.Response(500)).lookup(ADDRESS)


def test_403_raises_auth_error():
    with pytest.raises(WhitepagesAuthError):
        make_client(lambda r: httpx.Response(403, json={"message": "Forbidden"})).lookup(ADDRESS)


def test_login_requires_api_key():
    with pytest.raises(RuntimeError, match="WHITEPAGES_API_KEY"):
        make_client(lambda r: httpx.Response(200), whitepages_api_key="").login()


@pytest.mark.parametrize("full, expected", [
    ("John Smith", ("John", None, "Smith", None)),
    ("John Robert Smith", ("John", "Robert", "Smith", None)),
    ("John Robert Smith Jr.", ("John", "Robert", "Smith", "Jr")),
    ("Mary Ann Van Dyke", ("Mary", "Ann Van", "Dyke", None)),  # known limitation of word splitting
    ("Cher", None),
    ("Smith Jr", ("Smith", None, "Jr", None)),  # too short to treat Jr as a suffix
    (None, None),
])
def test_split_name(full, expected):
    assert split_name(full) == expected


def test_skips_deceased_people():
    assert to_resident(person("Old Timer", is_dead=True)) is None


def test_voip_and_unknown_phones_fill_empty_slots_and_tollfree_is_business():
    r = to_resident(person("Ann Lee", phones=[
        {"number": "555-0001", "type": "voip"},
        {"number": "555-0002", "type": "tollfree"},
        {"number": "555-0003", "type": "mobile"},
        {"number": "555-0004", "type": "unknown"},
        {"number": "555-0003", "type": "unknown"},  # duplicate of mobile, ignored
    ]))
    assert (r.cell_phone, r.business_phone, r.home_phone) == ("555-0003", "555-0002", "555-0001")


def at(street):
    return {"current_addresses": [{"id": "A1", "address": f"{street}, Springfield, IL 62701"}]}


def test_drops_people_living_at_other_house_numbers():
    def handler(request):
        return httpx.Response(200, json=page([
            person("Jane Doe", "P1", **at("123 Main Street Apt 4")),
            person("Next Door", "P2", **at("125 Main St")),
            person("Other Street", "P3", **at("123 Oak St")),
            person("No Address Known", "P4"),
        ]))

    names = [r.first_name for r in make_client(handler).lookup(ADDRESS)]
    assert names == ["Jane", "No"]


def test_stops_paging_when_a_page_has_nobody_at_the_address():
    requested = []

    def handler(request):
        requested.append(request.url.params["page"])
        return httpx.Response(200, json=page([person(f"P{i} Doe", f"P{i}", **at("999 Main St"))
                                              for i in range(PAGE_SIZE)], result_count=150))

    assert make_client(handler).lookup(ADDRESS) == []
    assert requested == ["1"]


@pytest.mark.parametrize("searched, lives, expected", [
    ("123 Main St", "123 MAIN STREET", True),
    ("123 N Main St", "123 Main St", True),
    ("123 Main St", "1234 Main St", False),
    ("123 Main St", "123 Elm St", False),
    ("PO Box 5", "9 Main St", True),  # no house number to compare against
])
def test_lives_at(searched, lives, expected):
    assert lives_at(at(lives), searched) is expected
