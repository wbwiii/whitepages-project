Below is a **Python pseudocode template** for your coding LLM. It is designed for your existing Python/PostgreSQL repository and uses the Whitepages API to retrieve people associated with addresses, search individuals, paginate results, and insert or update records.

It uses the API rather than scraping HTML pages. The endpoint `/v2/person/` and its parameters are provisional until confirmed against the official specification. The response-field mappings are intentionally isolated so the LLM can adapt them to the actual JSON.

## 1. Whitepages API client

<CodeBlock language="python" editable>
# whitepages_client.py

import os
import time
import requests

class WhitepagesClient:

```
BASE_URL = "https://api.whitepages.com"
PERSON_ENDPOINT = "/v2/person/"

def __init__(self):
    self.api_key = os.getenv("WHITEPAGES_API_KEY")
    self.session = requests.Session()

    # TODO: Replace with authentication required by Whitepages.
    # Example only; not a verified Whitepages header.
    self.session.headers.update({
        "Accept": "application/json",
        "Authorization": f"Bearer {self.api_key}"
    })

def request(self, endpoint, params):
    url = self.BASE_URL + endpoint

    for attempt in range(3):
        response = self.session.get(
            url,
            params=params,
            timeout=30
        )

        if response.status_code == 429:
            delay = int(
                response.headers.get("Retry-After", 5)
            )
            time.sleep(delay)
            continue

        response.raise_for_status()
        return response.json()

    raise RuntimeError("Whitepages request failed")

def search_by_address(
    self, street, city, state, zipcode, page=1
):
    params = {
        "street": street,
        "city": city,
        "state_code": state,
        "zipcode": zipcode,
        "page": page,
        "page_size": 15
    }

    return self.request(
        self.PERSON_ENDPOINT,
        params
    )

def search_by_person(
    self, first_name, last_name, state=None, page=1
):
    params = {
        "first_name": first_name,
        "last_name": last_name,
        "page": page,
        "page_size": 15
    }

    if state:
        params["state_code"] = state

    return self.request(
        self.PERSON_ENDPOINT,
        params
    )
```

</CodeBlock>

## 2. Extract people from a reverse-address lookup

This is the primary operation for your pipeline: submit one address and retrieve every associated person returned by the API.

<CodeBlock language="python" editable>
# address_lookup.py

from whitepages_client import WhitepagesClient

def extract_people(response):
"""
PSEUDOCODE:
Adapt field names to the actual Whitepages response.
"""
people = []

```
# Replace with actual JSON response path.
records = response.get("people", [])

for record in records:
    person = {
        "whitepages_id": record.get("id"),
        "first_name": record.get("first_name"),
        "middle_name": record.get("middle_name"),
        "last_name": record.get("last_name"),
        "age": record.get("age"),
        "phones": record.get("phones", []),
        "emails": record.get("emails", []),
        "addresses": record.get("addresses", []),
        "relatives": record.get("relatives", [])
    }

    people.append(person)

return people
```

def reverse_address_lookup(address):
client = WhitepagesClient()

```
all_people = []
page = 1
max_pages = 10

while page <= max_pages:

    response = client.search_by_address(
        street=address["street"],
        city=address["city"],
        state=address["state"],
        zipcode=address["zipcode"],
        page=page
    )

    people = extract_people(response)
    all_people.extend(people)

    # PSEUDOCODE:
    # Replace with documented pagination metadata.
    has_more = response.get(
        "pagination", {}
    ).get("has_more", False)

    if not has_more:
        break

    page += 1

# Deduplicate by provider ID.
unique_people = {}

for person in all_people:
    person_id = person["whitepages_id"]

    if person_id:
        unique_people[person_id] = person

return list(unique_people.values())
```

</CodeBlock>

## 3. Normalize the output into JSON

Your application should return a consistent JSON structure, even if the Whitepages response varies between operations.

<CodeBlock language="python" editable>
# normalization.py

from datetime import datetime, timezone

def normalize_lookup(address, people):

```
return {
    "provider": "whitepages",
    "lookup_type": "reverse_address",
    "queried_address": address,
    "retrieved_at": datetime.now(
        timezone.utc
    ).isoformat(),
    "total_people": len(people),
    "people": [
        {
            "provider_person_id": p["whitepages_id"],
            "first_name": p["first_name"],
            "middle_name": p["middle_name"],
            "last_name": p["last_name"],
            "age": p["age"],
            "phones": p["phones"],
            "emails": p["emails"],
            "associated_addresses": p["addresses"],
            "relatives": p["
```

: "Doe",
"age": null,
"phones": [],
"emails": [],
"associated_addresses": [],

person_id=person_record.id,
address_id=address_record.id,
source="whitepages",
association_type="unknown"
)

```
db.commit()
```

</CodeBlock>

The `db` methods above represent operations your coding LLM should implement using your existing SQLAlchemy repository.

## 5. Complete batch-processing pipeline

This processes a CSV of addresses, queries Whitepages, and persists the results.

<CodeBlock language="python" editable>
# main.py

import csv
import json
import time

from address_lookup import reverse_address_lookup
from normalization import normalize_lookup
from repository import save_lookup_results

def process_addresses(csv_path, db):

```
with open(csv_path, newline="", encoding="utf-8") as f:
    reader = csv.DictReader(f)

    for row in reader:

        address = {
            "street": row["street"],
            "city": row["city"],
            "state": row["state"],
            "zipcode": row["zipcode"]
        }

        try:
            # 1. Query Whitepages.
            people = reverse_address_lookup(address)

            # 2. Normalize the results.
            result = normalize_lookup(address, people)

            # 3. Save to PostgreSQL.
            save_lookup_results(db, result)

            # 4. Print summary.
            print(json.dumps({
                "address": address,
                "people_found": len(people),
                "status": "success"
            }))

        except Exception as error:
            db.rollback()

            print(json.dumps({
                "address": address,
                "status": "failed",
                "error": str(error)
            }))

        # Conservative delay; also enforce provider quotas.
        time.sleep(1)
```

</CodeBlock>

## 6. What your coding LLM should implement

<box border radius="lg" padding={3} gap={2}>
  <row align="center" justify="between">
    **Input**
    <text color="secondary" size="xs">CSV / Python dictionary</text>
  </row>
  <divider color="subtle"/>
  <row align="center" justify="between">
    **API request**
    <text color="secondary" size="xs">Whitepages Person Search</text>
  </row>
  <divider color="subtle"/>
  <row align="center" justify="between">
    **Response**
    <text color="secondary" size="xs">JSON with associated people</text>
  </row>
  <divider color="subtle"/>
  <row align="center" justify="between">
    **Processing**
    <text color="secondary" size="xs">Pagination, parsing, deduplication</text>
  </row>
  <divider color="subtle"/>
  <row align="center" justify="between">
    **Persistence**
    <text color="secondary" size="xs">PostgreSQL UPSERT</text>
  </row>
</box>

**Important implementation details:** The LLM must replace the provisional authentication header and response keys with the actual Whitepages API contract. It should also ensure that pagination stops at the documented limit, missing person IDs do not cause duplicate inserts, and personal data is stored only when the API license permits it.

This gives your LLM the core code template for **address → people → JSON → PostgreSQL**, rather than another high-level implementation checklist.
