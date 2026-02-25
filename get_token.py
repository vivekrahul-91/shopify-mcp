"""
Utility script: exchange Shopify client credentials for an access token.

Usage:
    uv run get_token.py

The token is printed to stdout so you can verify it or paste it somewhere.
Tokens expire after 24 hours — just re-run this script to get a fresh one.
"""

import httpx
import os
from dotenv import load_dotenv

load_dotenv()

shop_url = os.getenv("SHOPIFY_SHOP_URL")
client_id = os.getenv("SHOPIFY_CLIENT_ID")
client_secret = os.getenv("SHOPIFY_CLIENT_SECRET")

if not all([shop_url, client_id, client_secret]):
    raise SystemExit(
        "ERROR: Set SHOPIFY_SHOP_URL, SHOPIFY_CLIENT_ID, and SHOPIFY_CLIENT_SECRET in your .env file."
    )

response = httpx.post(
    f"https://{shop_url}/admin/oauth/access_token",
    headers={"Content-Type": "application/x-www-form-urlencoded"},
    data={
        "grant_type": "client_credentials",
        "client_id": client_id,
        "client_secret": client_secret,
    },
)

if response.status_code != 200:
    raise SystemExit(f"ERROR {response.status_code}: {response.text}")

data = response.json()
print(f"Access token : {data['access_token']}")
print(f"Scopes       : {data.get('scope', 'N/A')}")
print(f"Expires in   : {data.get('expires_in', 'N/A')} seconds (~24h)")
