import os
import time

import requests

ST_BASE_URL = "https://api.solidarity.tech/v1"

# Same rule as the Keycloak sync: "Member" is national's grace period,
# so it still counts. Lapsed, quit, contributor etc. don't.
ACTIVE_STATUSES = {"member", "member in good standing"}


def _headers():
    return {"Authorization": f"Bearer {os.getenv('SOLIDARITY_TECH_API_KEY')}"}


def _statuses(person: dict) -> set:
    # membership-status comes back as a list like [{"label": "Member in Good Standing", "value": "..."}]
    value = (person.get("custom_user_properties") or {}).get("membership-status")
    if isinstance(value, list):
        return {str(v.get("label", "")).strip().lower() for v in value if isinstance(v, dict)}
    if isinstance(value, str):
        return {value.strip().lower()}
    return set()


def check_membership(email: str) -> bool:
    """Returns True if the email belongs to a current member in Solidarity Tech."""
    for attempt in range(3):
        response = requests.get(
            f"{ST_BASE_URL}/users",
            headers=_headers(),
            params={"email": email, "_limit": 5},
            timeout=10
        )
        # ST allows 60 requests per 30 seconds; the weekly sync can hit that
        if response.status_code != 429 or attempt == 2:
            break
        time.sleep(min(int(response.headers.get("Retry-After", 30)), 60))
    response.raise_for_status()

    people = response.json().get("data", [])
    return any(_statuses(p) & ACTIVE_STATUSES for p in people)
