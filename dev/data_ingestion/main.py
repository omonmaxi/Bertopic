
from dotenv import load_dotenv
from pathlib import Path

# load_dotenv(dotenv_path=Path(__file__).resolve().parents[1] / ".env")
load_dotenv(dotenv_path=Path(__file__).resolve().parents[1] / ".env", override=True)




from typing import Optional
import os
import json
import time
import requests
from datetime import datetime, timezone
import boto3



REQUIRED_ENV_VARS = [
    "AWS_REGION",
    "S3_BUCKET",
    "DDB_TABLE",
    "DDB_PK_NAME",
    "DDB_PK_VALUE",
    "APIFY_SECRET_ID",
]

missing = [v for v in REQUIRED_ENV_VARS if not os.environ.get(v)]
if missing:
    raise RuntimeError(f"Missing required environment variables: {missing}")


###################################

# helper functions
def get_secret_json(secret_id: str, region: str) -> dict:
    client = boto3.client("secretsmanager", region_name=region)

    print("DEBUG SecretId:", repr(secret_id))
    print("DEBUG Region:", repr(region))

    resp = client.get_secret_value(SecretId=secret_id)
    secret_str = resp.get("SecretString")
    if not secret_str:
        raise RuntimeError(f"Secret {secret_id} has no SecretString")
    return json.loads(secret_str)


# =========================
# Importing Environment variables
# =========================

# APIFY Environment Variables

# APIFY Environment Variables
AWS_REGION = os.environ["AWS_REGION"]
APIFY_SECRET_ID = os.environ["APIFY_SECRET_ID"]
APIFY_ACTOR_ID = os.getenv("APIFY_ACTOR_ID", "").strip() 
APIFY_DATASET_ID = os.getenv("APIFY_DATASET_ID").strip()

print("DEBUG APIFY_ACTOR_ID:", repr(APIFY_ACTOR_ID))
print("DEBUG APIFY_DATASET_ID:", repr(APIFY_DATASET_ID))


# Fetch token from Secrets Manager
secrets = get_secret_json(APIFY_SECRET_ID, AWS_REGION)
APIFY_TOKEN = secrets["APIFY_TOKEN"]

# S3 Environment Variables
S3_BUCKET = os.environ.get("S3_BUCKET")

# DynamoDB Environment Variables
DDB_TABLE = os.environ.get("DDB_TABLE", "").strip()
DDB_PK_NAME = os.environ.get("DDB_PK_NAME", "").strip()
DDB_PK_VALUE = os.environ.get("DDB_PK_VALUE", "").strip()
DDB_SK_NAME = os.getenv("DDB_SK_NAME", "").strip()   # optional
DDB_SK_VALUE = os.getenv("DDB_SK_VALUE", "").strip() # optional



####################################################################

# =========================
# AWS clients
# =========================
s3 = boto3.client("s3")
dynamodb = boto3.resource("dynamodb")
state_table = dynamodb.Table(DDB_TABLE)

APIFY_BASE = "https://api.apify.com/v2"


# =========================
# Apify helpers
# =========================
def apify_run_actor(actor_id: str, actor_input: dict) -> str:
    url = f"{APIFY_BASE}/actors/{actor_id}/runs"
    resp = requests.post(
        url,
        params={"token": APIFY_TOKEN},
        json=actor_input,
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()["data"]["id"]


def apify_wait_for_run(run_id: str, poll_seconds: int = 5, timeout_seconds: int = 20 * 60) -> str:
    """
    Waits for an Apify run to finish.
    Returns defaultDatasetId if SUCCEEDED.
    Raises RuntimeError with detailed debug info if FAILED / ABORTED / TIMED-OUT.
    """
    start_time = time.time()
    url = f"{APIFY_BASE}/actor-runs/{run_id}"

    while True:
        if time.time() - start_time > timeout_seconds:
            raise TimeoutError(f"Apify run {run_id} exceeded {timeout_seconds}s timeout")

        resp = requests.get(url, params={"token": APIFY_TOKEN})
        resp.raise_for_status()
        run = resp.json()["data"]

        status = run.get("status")

        if status in ("READY", "RUNNING"):
            time.sleep(poll_seconds)
            continue

        if status == "SUCCEEDED":
            dataset_id = run.get("defaultDatasetId")
            if not dataset_id:
                raise RuntimeError(
                    f"Apify run {run_id} SUCCEEDED but defaultDatasetId is missing"
                )
            return dataset_id

        # FAILED / ABORTED / TIMED-OUT
        debug_info = {
            "status": status,
            "statusMessage": run.get("statusMessage"),
            "exitCode": run.get("exitCode"),
            "actorId": run.get("actorId") or run.get("actId"),
            "runId": run_id,
            "consoleUrl": f"https://console.apify.com/actors/runs/{run_id}",
        }

        print("Apify run failed. Debug info:")
        print(json.dumps(debug_info, indent=2))

        raise RuntimeError(
            f"Apify run ended with {status}: {run.get('statusMessage')}"
        )


def apify_get_dataset_items(dataset_id: str) -> list:
    items = []
    offset = 0
    limit = 1000

    while True:
        url = f"{APIFY_BASE}/datasets/{dataset_id}/items"
        resp = requests.get(
            url,
            params={
                "token": APIFY_TOKEN,
                "offset": offset,
                "limit": limit,
                "clean": "true",
            },
        )
        resp.raise_for_status()
        batch = resp.json()
        if not batch:
            break
        items.extend(batch)
        offset += limit

    return items


# =========================
# State helpers (watermark)
# =========================
# ---- DynamoDB state key config ----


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
def filter_new(items: list, last_run_iso: str | None) -> list:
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
def main():
    now = datetime.now(timezone.utc)
    last_run_iso = get_last_run_iso()

    # Example actor input — adjust to your actor schema
    actor_input = {
        "maxPosts": 50,
        "timeFilter": "day",
    }

    if APIFY_ACTOR_ID:
        run_id = apify_run_actor(APIFY_ACTOR_ID, actor_input)
        dataset_id = apify_wait_for_run(run_id)
        items = apify_get_dataset_items(dataset_id)
    else:
        if not APIFY_DATASET_ID:
            raise ValueError("Provide APIFY_ACTOR_ID or APIFY_DATASET_ID")
        items = apify_get_dataset_items(APIFY_DATASET_ID)

    new_items = filter_new(items, last_run_iso)
    s3_key = write_jsonl_to_s3(new_items, now)

    # Move watermark forward even if 0 new items
    set_last_run_iso(now.strftime("%Y-%m-%dT%H:%M:%SZ"))

    print(json.dumps({
        "last_run_iso": last_run_iso,
        "this_run_iso": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "items_total": len(items),
        "items_new": len(new_items),
        "s3_key": s3_key
    }, indent=2))


# =========================
# Script execution
# =========================
if __name__ == "__main__":
    main()
