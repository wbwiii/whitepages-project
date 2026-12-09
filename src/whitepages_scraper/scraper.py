"""Whitepages lookup via the Whitepages Pro API (Person Search v2).

Docs: https://api.whitepages.com/docs/documentation/person-search/search-by-address
Schema: https://api.whitepages.com/openapi.json

The rest of the pipeline depends only on the `ResidentSource` interface; response
parsing lives in `whitepages_mapping.py`.

Billing: every 200 is billed (including an empty result), and so is every extra
page. 400/403/429/5xx are not billed.
"""

import email.utils
import logging
import time
from collections.abc import Callable
from typing import Any, Protocol

import httpx

from . import whitepages_mapping as mapping
from .config import Settings
from .models import Address, LookupResult, Resident

log = logging.getLogger(__name__)

ADDRESS_SEARCH_PATH = "/v2/person/"
AUTH_HEADER = "X-Api-Key"
PAGE_SIZE = 15  # API maximum
API_MAX_PAGE = 10  # pages beyond 10 aren't served

RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_ATTEMPTS = 4
MAX_RETRY_WAIT_SECONDS = 120.0


class ResidentSource(Protocol):
    def login(self) -> None: ...

    def lookup(self, address: Address) -> list[Resident]: ...

    def close(self) -> None: ...


class WhitepagesApiError(RuntimeError):
    pass


class WhitepagesFatalError(WhitepagesApiError):
    """An error that will hit every remaining address too, so the run should stop."""


class WhitepagesAuthError(WhitepagesFatalError):
    """Missing, invalid or unauthorized API key (403)."""


class WhitepagesQuotaError(WhitepagesFatalError):
    """Monthly plan or trial allowance used up (a 429 that retrying won't clear)."""


class WhitepagesApiClient:
    def __init__(
        self,
        settings: Settings,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.settings = settings
        self._sleep = sleep
        self._http = httpx.Client(
            base_url=settings.whitepages_api_base_url,
            headers={"Accept": "application/json", AUTH_HEADER: settings.whitepages_api_key},
            timeout=30.0,
            transport=transport,
        )

    def login(self) -> None:
        """API keys need no login step; just fail early if the key is missing."""
        if not self.settings.whitepages_api_key:
            raise RuntimeError("WHITEPAGES_API_KEY is not set in .env")

    def lookup(self, address: Address) -> LookupResult:
        """Return everyone living at this address, across all pages. People the API
        returns at other addresses are left out and counted in `skipped_elsewhere`."""
        # Keyed on the full name, the same identity the database upserts on, so a
        # record with no provider ID is kept rather than dropped.
        residents: dict[tuple, Resident] = {}
        skipped = 0
        max_pages = max(1, min(self.settings.whitepages_max_pages, API_MAX_PAGE))
        for page in range(1, max_pages + 1):
            response = self.search_page(address, page)
            records = mapping.extract_records(response)
            at_address = [r for r in records if mapping.lives_at(r, address.address1)]
            skipped += len(records) - len(at_address)
            if len(at_address) < len(records):
                log.info("Ignored %d result(s) at other addresses for %s",
                         len(records) - len(at_address), address.one_line())
            for record in at_address:
                resident = mapping.to_resident(record)
                if resident is None:
                    log.debug("Skipping record without a usable name: %s", mapping.provider_id(record))
                    continue
                residents.setdefault(_name_key(resident), resident)

            more = mapping.has_more_pages(response)
            if more is False or (more is None and len(records) < PAGE_SIZE):
                break
            if records and not at_address:
                # Results are ranked by match, so a page with nobody at the address
                # means later pages won't have anyone either; don't pay for them.
                break
        else:
            log.warning("Stopped after %d pages for %s; there may be more results.",
                        max_pages, address.one_line())
        return LookupResult(residents.values(), skipped_elsewhere=skipped)

    def search_page(self, address: Address, page: int = 1) -> dict[str, Any] | list[Any]:
        """Raw JSON for one page of an address search (one billed query)."""
        return self._get(ADDRESS_SEARCH_PATH, self._address_params(address, page))

    def close(self) -> None:
        self._http.close()

    @staticmethod
    def _address_params(address: Address, page: int) -> dict[str, Any]:
        params: dict[str, Any] = {
            "street": f"{address.address1} {address.address2}".strip(),
            "city": address.city,
            "state_code": address.state,
            # Without this, a search that finds nobody at the address is quietly widened
            # (radius expansion / fuzzy match) and returns people elsewhere on the street.
            "strict_match": "true",
            "page": page,
            "page_size": PAGE_SIZE,
        }
        if address.zip_code:
            params["zipcode"] = address.zip_code
        return params

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response = self._http.get(path, params=params)
            except httpx.TransportError as e:
                if attempt == MAX_ATTEMPTS:
                    raise WhitepagesApiError(f"Network error calling Whitepages: {e}") from e
                wait = _backoff(attempt)
                log.warning("Network error (%s); retrying in %.0fs", e, wait)
                self._sleep(wait)
                continue

            if response.status_code == 429:
                _raise_if_quota_exhausted(response)

            if response.status_code in RETRY_STATUSES and attempt < MAX_ATTEMPTS:
                wait = _retry_after(response) or _backoff(attempt)
                log.warning("Whitepages returned %d; retrying in %.0fs", response.status_code, wait)
                self._sleep(wait)
                continue

            # Search normally returns 200 with empty results; treat a 404 the same way.
            if response.status_code == 404:
                return {}
            if response.status_code in (401, 403):
                raise WhitepagesAuthError(
                    f"Whitepages rejected the API key ({response.status_code}). Check WHITEPAGES_API_KEY.")
            if response.is_error:
                raise WhitepagesApiError(
                    f"Whitepages returned {response.status_code}: {response.text[:300]}")
            try:
                data = response.json()
            except ValueError as e:
                raise WhitepagesApiError("Whitepages returned a non-JSON response") from e
            return data if isinstance(data, (dict, list)) else {}

        raise WhitepagesApiError("Whitepages request failed after retries")  # unreachable in practice


def _raise_if_quota_exhausted(response: httpx.Response) -> None:
    """Three different 429s exist; two mean the allowance is spent and won't clear on retry.

    - {"message": "Too Many Requests"}         -> per-second throttle, retry
    - {"message": "Limit Exceeded"}            -> gateway/trial quota spent
    - {"error": "usage_cap_exceeded", ...}     -> plan allowance spent (has reset_at)
    """
    try:
        body = response.json()
    except ValueError:
        return
    if not isinstance(body, dict):
        return
    if body.get("error") == "usage_cap_exceeded":
        raise WhitepagesQuotaError(
            f"Whitepages query allowance used up ({body.get('used')}/{body.get('limit')}); "
            f"resets at {body.get('reset_at')}. Upgrade: {body.get('upgrade_url')}")
    if body.get("message") == "Limit Exceeded":
        raise WhitepagesQuotaError(
            "Whitepages quota exceeded (Limit Exceeded). For a trial key, the allowance does not refill.")


def _name_key(r: Resident) -> tuple:
    return tuple((v or "").lower() for v in (r.first_name, r.middle_name, r.last_name, r.suffix))


def _backoff(attempt: int) -> float:
    return min(2.0 ** attempt, MAX_RETRY_WAIT_SECONDS)


def _retry_after(response: httpx.Response) -> float | None:
    """Parse Retry-After as either seconds or an HTTP date."""
    value = response.headers.get("Retry-After")
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            when = email.utils.parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
        seconds = when.timestamp() - time.time()
    return max(0.0, min(seconds, MAX_RETRY_WAIT_SECONDS))
