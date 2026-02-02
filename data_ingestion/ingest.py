from __future__ import annotations

import os
import json
import time
import requests
from datetime import datetime, timezone
from typing import Optional

import boto3


# =========================
# Required environment variables (ECS must inject these)
# =========================
REQUIRED_ENV_VARS = [
    "AWS_REGION",
    "S3_BUCKET",
    "DDB_TABLE",
    "DDB_PK_NAME",
    "DDB_PK_VALUE",
    "APIFY_TOKEN",
]
missing = [v for v in REQUIRED_ENV_VARS if not os.environ.get(v)]
if missing:
    raise RuntimeError(f"Missing required environment variables: {missing}")





# =========================
# Read environment variables
# =========================
AWS_REGION = os.environ["AWS_REGION"].strip()
S3_BUCKET = os.environ["S3_BUCKET"].strip()

DDB_TABLE = os.environ["DDB_TABLE"].strip()
DDB_PK_NAME = os.environ["DDB_PK_NAME"].strip()
DDB_PK_VALUE = os.environ["DDB_PK_VALUE"].strip()
DDB_SK_NAME = (os.getenv("DDB_SK_NAME") or "").strip()   # optional
DDB_SK_VALUE = (os.getenv("DDB_SK_VALUE") or "").strip() # optional

# Choose either actor run OR dataset read (ECS should set one)
APIFY_ACTOR_ID = (os.getenv("APIFY_ACTOR_ID") or "").strip()
APIFY_DATASET_ID = (os.getenv("APIFY_DATASET_ID") or "").strip()

APIFY_TOKEN = os.environ["APIFY_TOKEN"].strip()

APIFY_BASE = "https://api.apify.com/v2"


# =========================
# AWS clients
# =========================
s3 = boto3.client("s3", region_name=AWS_REGION)
dynamodb = boto3.resource("dynamodb", region_name=AWS_REGION)
state_table = dynamodb.Table(DDB_TABLE)


# =========================
# Apify helpers
# =========================
APIFY_HEADERS = {
    "Authorization": f"Bearer {APIFY_TOKEN}"
}

# Run the actor
def apify_run_actor(actor_id: str, actor_input: dict) -> str:
    url = f"{APIFY_BASE}/acts/{actor_id}/runs"
    resp = requests.post(
        url,
        # params={"token": APIFY_TOKEN}, # this leaks token in logs
        headers=APIFY_HEADERS,
        json=actor_input,
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()["data"]["id"]


# Poll the run
def apify_wait_for_run(run_id: str, poll_seconds: int = 5, timeout_seconds: int = 20 * 60) -> str:
    start_time = time.time()
    url = f"{APIFY_BASE}/actor-runs/{run_id}"

    while True:
        if time.time() - start_time > timeout_seconds:
            raise TimeoutError(f"Apify run {run_id} exceeded {timeout_seconds}s timeout")

        resp = requests.get(url, headers=APIFY_HEADERS, timeout=30)
        resp.raise_for_status()
        run = resp.json()["data"]

        status = run.get("status")

        if status in ("READY", "RUNNING"):
            time.sleep(poll_seconds)
            continue

        if status == "SUCCEEDED":
            dataset_id = run.get("defaultDatasetId")
            if not dataset_id:
                raise RuntimeError(f"Apify run {run_id} SUCCEEDED but defaultDatasetId is missing")
            return dataset_id

        # FAILED / ABORTED / TIMED-OUT
        raise RuntimeError(f"Apify run ended with {status}: {run.get('statusMessage')}")


# Read dataset items
def apify_get_dataset_items(dataset_id: str) -> list:
    items = []
    offset = 0
    limit = 1000

    while True:
        url = f"{APIFY_BASE}/datasets/{dataset_id}/items"
        resp = requests.get(
            url,
            headers=APIFY_HEADERS,
            params={"offset": offset, "limit": limit, "clean": "true"},
            timeout=60,
        )
        resp.raise_for_status()

        batch = resp.json()
        if not batch:
            break

        items.extend(batch)

        if len(batch) < limit:
            break

        offset += limit

    return items



# =========================
# State helpers (watermark)
# =========================
def _ddb_key() -> dict:
    key = {DDB_PK_NAME: DDB_PK_VALUE}
    if DDB_SK_NAME and DDB_SK_VALUE:
        key[DDB_SK_NAME] = DDB_SK_VALUE
    return key


def get_last_run_iso() -> Optional[str]:
    resp = state_table.get_item(Key=_ddb_key())
    return resp.get("Item", {}).get("last_run_iso")


def set_last_run_iso(value: str) -> None:
    item = _ddb_key()
    item["last_run_iso"] = value
    state_table.put_item(Item=item)


# =========================
# Data helpers
# =========================
def filter_new(items: list, last_run_iso: Optional[str]) -> list:
    if not last_run_iso:
        return items

    last_dt = datetime.fromisoformat(last_run_iso.replace("Z", "+00:00"))
    new_items = []

    for item in items:
        created_at = item.get("createdAt")
        if not created_at:
            continue

        item_dt = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        if item_dt > last_dt:
            new_items.append(item)

    return new_items


def write_jsonl_to_s3(items: list, now: datetime) -> str:
    key = f"raw/apify/{now.strftime('%Y/%m/%d/%H%M%S')}.jsonl"
    body = "\n".join(json.dumps(i) for i in items)

    s3.put_object(
        Bucket=S3_BUCKET,
        Key=key,
        Body=body.encode("utf-8"),
        ContentType="application/json",
    )
    return key


# =========================
# MAIN ENTRY POINT
# =========================
def main() -> None:
    now = datetime.now(timezone.utc)
    last_run_iso = get_last_run_iso()

    # Validate mode
    if bool(APIFY_ACTOR_ID) == bool(APIFY_DATASET_ID):
        raise RuntimeError("Set exactly ONE of APIFY_ACTOR_ID or APIFY_DATASET_ID")

    actor_input = {}

    # Only required when running an actor
    if APIFY_ACTOR_ID:
        APIFY_INPUT_JSON = os.getenv("APIFY_INPUT_JSON")
        if not APIFY_INPUT_JSON:
            raise RuntimeError("APIFY_INPUT_JSON environment variable is required when using APIFY_ACTOR_ID")

        try:
            actor_input = json.loads(APIFY_INPUT_JSON)
        except json.JSONDecodeError as e:
            raise RuntimeError(f"Invalid APIFY_INPUT_JSON: {e}")

    if APIFY_ACTOR_ID:
        run_id = apify_run_actor(APIFY_ACTOR_ID, actor_input)
        dataset_id = apify_wait_for_run(run_id)
        items = apify_get_dataset_items(dataset_id)
    else:
        print(f"Running in dataset-only mode: {APIFY_DATASET_ID}")
        items = apify_get_dataset_items(APIFY_DATASET_ID)

    new_items = filter_new(items, last_run_iso)
    s3_key = write_jsonl_to_s3(new_items, now)

    # Move watermark forward even if 0 new items
    this_run_iso = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    set_last_run_iso(this_run_iso)

    print(json.dumps({
        "last_run_iso": last_run_iso,
        "this_run_iso": this_run_iso,
        "items_total": len(items),
        "items_new": len(new_items),
        "s3_key": s3_key,
    }, indent=2))


if __name__ == "__main__":
    main()
