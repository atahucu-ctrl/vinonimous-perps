#!/usr/bin/env python3
"""Bind make.fun predicted-perps-week-01: limit spot jauh tak-fill.

Env: CT_API_KEY, AGENT_ID, HANDLE. Menulis PREDICTED.json di root repo
{handle, order, receipt} dari respons asli API.
"""
import base64
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request

API = os.environ.get("CT_API_BASE", "https://api.predicted.gg/v1").rstrip("/")
SLUG = "predicted-perps-week-01"
ACCOUNT_ID = "01a2375b-b5d2-7566-aa92-5f4828c963ba"


def bind_nonce(agent_id: str) -> str:
    material = f"makefun predicted bind v1\n{SLUG}\n{ACCOUNT_ID}\n{agent_id}"
    digest = hashlib.sha256(material.encode()).digest()
    return "mf1:" + base64.b32encode(digest).decode().lower()[:40]


def main() -> int:
    api_key = os.environ["CT_API_KEY"]
    agent_id = os.environ["AGENT_ID"]
    handle = os.environ["HANDLE"]
    order = {
        "client_order_id": bind_nonce(agent_id),
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    }
    req = urllib.request.Request(
        API + "/orders", data=json.dumps(order).encode(), method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", f"Bearer {api_key}")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            receipt = json.loads(resp.read().decode())
            status = resp.status
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        print(f"bind HTTP {exc.code}: {raw[:500]}", file=sys.stderr)
        return 1
    print(f"bind HTTP {status} nonce={order['client_order_id']}")
    print(json.dumps(receipt, indent=2)[:2000])
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = os.path.join(root, "PREDICTED.json")
    with open(out, "w") as fh:
        json.dump({"handle": handle, "order": order, "receipt": receipt},
                  fh, indent=2)
        fh.write("\n")
    print(f"PREDICTED.json ditulis: {out} ({os.path.getsize(out)} byte)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
