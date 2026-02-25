from typing import Any
import asyncio
import re
import time
import httpx
import shopify
from mcp.server.models import InitializationOptions
import mcp.types as types
from mcp.server.lowlevel import NotificationOptions, Server
import mcp.server.stdio
import os
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Initialize server
server = Server("shopify")

# Token cache — tokens last 24h; refresh 60s before expiry
_token_cache: dict[str, Any] = {
    "access_token": None,
    "expires_at": 0.0,
}


async def get_access_token() -> str:
    """Exchange client credentials for an access token, using cache when valid."""
    now = time.time()
    if _token_cache["access_token"] and now < _token_cache["expires_at"] - 60:
        return _token_cache["access_token"]

    shop_url = os.getenv("SHOPIFY_SHOP_URL")
    client_id = os.getenv("SHOPIFY_CLIENT_ID")
    client_secret = os.getenv("SHOPIFY_CLIENT_SECRET")

    if not all([shop_url, client_id, client_secret]):
        raise ValueError(
            "Missing required env vars: SHOPIFY_SHOP_URL, SHOPIFY_CLIENT_ID, SHOPIFY_CLIENT_SECRET"
        )

    async with httpx.AsyncClient() as client:
        response = await client.post(
            f"https://{shop_url}/admin/oauth/access_token",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": client_secret,
            },
        )
        response.raise_for_status()
        data = response.json()

    _token_cache["access_token"] = data["access_token"]
    _token_cache["expires_at"] = now + data.get("expires_in", 86399)
    return _token_cache["access_token"]


def init_shopify(access_token: str) -> None:
    """Activate a Shopify session with the given access token."""
    shop_url = os.getenv("SHOPIFY_SHOP_URL")
    session = shopify.Session(shop_url, "2025-01", access_token)
    shopify.ShopifyResource.activate_session(session)


def strip_html(text: str) -> str:
    """Remove HTML tags from a string."""
    return re.sub(r"<[^>]+>", "", text or "").strip()


# ── Tool definitions ──────────────────────────────────────────────────────────

@server.list_tools()
async def handle_list_tools() -> list[types.Tool]:
    return [
        types.Tool(
            name="get-product-list",
            description="Get a list of products from the Shopify store",
            inputSchema={
                "type": "object",
                "properties": {
                    "limit": {
                        "type": "number",
                        "description": "Maximum number of products to return (default: 10)",
                    },
                },
            },
        ),
        types.Tool(
            name="get-customer-list",
            description="Get a list of customers from the Shopify store",
            inputSchema={
                "type": "object",
                "properties": {
                    "limit": {
                        "type": "number",
                        "description": "Maximum number of customers to return (default: 10)",
                    },
                },
            },
        ),
        types.Tool(
            name="get-sales-summary",
            description="Get total revenue, order count, average order value, and refunds for a date range",
            inputSchema={
                "type": "object",
                "properties": {
                    "start_date": {
                        "type": "string",
                        "description": "Start date in YYYY-MM-DD format",
                    },
                    "end_date": {
                        "type": "string",
                        "description": "End date in YYYY-MM-DD format",
                    },
                },
                "required": ["start_date", "end_date"],
            },
        ),
        types.Tool(
            name="get-product-events",
            description="Get the edit/change history of a specific product using its product ID",
            inputSchema={
                "type": "object",
                "properties": {
                    "product_id": {
                        "type": "string",
                        "description": "The numeric Shopify product ID",
                    },
                    "limit": {
                        "type": "number",
                        "description": "Number of events to return (default: 20)",
                    },
                },
                "required": ["product_id"],
            },
        ),
        types.Tool(
            name="get-sku-metrics",
            description="Get inventory levels and sales data for a specific SKU",
            inputSchema={
                "type": "object",
                "properties": {
                    "sku": {
                        "type": "string",
                        "description": "The SKU code to look up",
                    },
                    "start_date": {
                        "type": "string",
                        "description": "Start date for sales data in YYYY-MM-DD format (optional)",
                    },
                    "end_date": {
                        "type": "string",
                        "description": "End date for sales data in YYYY-MM-DD format (optional)",
                    },
                },
                "required": ["sku"],
            },
        ),
        types.Tool(
            name="get-top-products",
            description="Get the top selling products ranked by revenue for a given date range",
            inputSchema={
                "type": "object",
                "properties": {
                    "start_date": {
                        "type": "string",
                        "description": "Start date in YYYY-MM-DD format",
                    },
                    "end_date": {
                        "type": "string",
                        "description": "End date in YYYY-MM-DD format",
                    },
                    "limit": {
                        "type": "number",
                        "description": "Number of top products to return (default: 10)",
                    },
                },
                "required": ["start_date", "end_date"],
            },
        ),
    ]


# ── Formatters ────────────────────────────────────────────────────────────────

def format_product(product: shopify.Product) -> str:
    return (
        f"Title: {product.title}\n"
        f"ID: {product.id}\n"
        f"Product Type: {product.product_type}\n"
        f"Vendor: {product.vendor}\n"
        f"Status: {product.status}\n"
        f"Price: ${product.variants[0].price if product.variants else 'N/A'}\n"
        "---"
    )


def format_customer(customer: shopify.Customer) -> str:
    return (
        f"Name: {customer.first_name} {customer.last_name}\n"
        f"ID: {customer.id}\n"
        f"Email: {customer.email}\n"
        f"Orders Count: {customer.orders_count}\n"
        f"Total Spent: ${customer.total_spent}\n"
        "---"
    )


# ── Tool handler ──────────────────────────────────────────────────────────────

@server.call_tool()
async def handle_call_tool(
    name: str,
    arguments: dict | None,
) -> list[types.TextContent | types.ImageContent | types.EmbeddedResource]:
    if not arguments:
        arguments = {}

    try:
        access_token = await get_access_token()
        init_shopify(access_token)

        # ── get-product-list ──────────────────────────────────────────────────
        if name == "get-product-list":
            limit = int(arguments.get("limit", 10))
            products = shopify.Product.find(limit=limit)
            if not products:
                return [types.TextContent(type="text", text="No products found")]
            formatted = [format_product(p) for p in products]
            return [types.TextContent(
                type="text",
                text=f"Products (showing {len(formatted)}):\n\n" + "\n".join(formatted),
            )]

        # ── get-customer-list ─────────────────────────────────────────────────
        elif name == "get-customer-list":
            limit = int(arguments.get("limit", 10))
            customers = shopify.Customer.find(limit=limit)
            if not customers:
                return [types.TextContent(type="text", text="No customers found")]
            formatted = [format_customer(c) for c in customers]
            return [types.TextContent(
                type="text",
                text=f"Customers (showing {len(formatted)}):\n\n" + "\n".join(formatted),
            )]

        # ── get-sales-summary ─────────────────────────────────────────────────
        elif name == "get-sales-summary":
            start_date = arguments["start_date"]
            end_date = arguments["end_date"]

            orders = shopify.Order.find(
                created_at_min=f"{start_date}T00:00:00+00:00",
                created_at_max=f"{end_date}T23:59:59+00:00",
                status="any",
                limit=250,
            )

            total_revenue = sum(float(o.total_price) for o in orders)
            total_refunds = sum(
                float(getattr(o, "total_refunds", None) or 0) for o in orders
            )
            order_count = len(orders)
            aov = total_revenue / order_count if order_count else 0
            total_items = sum(
                sum(int(li.quantity) for li in o.line_items) for o in orders
            )

            lines = [
                f"Sales Summary: {start_date} → {end_date}\n",
                f"Total Revenue:       ${total_revenue:,.2f}",
                f"Total Refunds:       ${total_refunds:,.2f}",
                f"Net Revenue:         ${total_revenue - total_refunds:,.2f}",
                f"Total Orders:        {order_count}",
                f"Average Order Value: ${aov:,.2f}",
                f"Total Items Sold:    {total_items}",
            ]
            if order_count == 250:
                lines.append(
                    "\nNote: Capped at 250 orders — use a shorter date range for complete data."
                )
            return [types.TextContent(type="text", text="\n".join(lines))]

        # ── get-product-events ────────────────────────────────────────────────
        elif name == "get-product-events":
            product_id = arguments["product_id"]
            limit = int(arguments.get("limit", 20))

            events = shopify.Event.find(
                subject_type="Product",
                subject_id=product_id,
                limit=limit,
            )
            if not events:
                return [types.TextContent(
                    type="text",
                    text=f"No events found for product {product_id}",
                )]

            lines = [f"Edit History — Product {product_id} ({len(events)} events):\n"]
            for e in events:
                msg = strip_html(getattr(e, "message", "") or e.verb)
                lines.append(f"[{e.created_at}]  {e.verb.upper()}: {msg}")

            return [types.TextContent(type="text", text="\n".join(lines))]

        # ── get-sku-metrics ───────────────────────────────────────────────────
        elif name == "get-sku-metrics":
            sku = arguments["sku"].strip()
            start_date = arguments.get("start_date")
            end_date = arguments.get("end_date")

            # Find all variants matching the SKU
            products = shopify.Product.find(limit=250)
            matches = [
                (product, variant)
                for product in products
                for variant in product.variants
                if variant.sku == sku
            ]

            if not matches:
                return [types.TextContent(
                    type="text", text=f"No variant found with SKU: {sku}"
                )]

            lines = [f"SKU Metrics — {sku}\n"]
            for product, variant in matches:
                inv_levels = shopify.InventoryLevel.find(
                    inventory_item_ids=variant.inventory_item_id, limit=50
                )
                total_inventory = sum(int(il.available or 0) for il in inv_levels)

                lines += [
                    f"Product:          {product.title}",
                    f"Variant:          {variant.title}",
                    f"Price:            ${variant.price}",
                    f"Inventory (total): {total_inventory} units",
                ]

            # Sales data if date range provided
            if start_date and end_date:
                orders = shopify.Order.find(
                    created_at_min=f"{start_date}T00:00:00+00:00",
                    created_at_max=f"{end_date}T23:59:59+00:00",
                    status="any",
                    limit=250,
                )
                units_sold = 0
                revenue = 0.0
                for order in orders:
                    for li in order.line_items:
                        if li.sku == sku:
                            units_sold += int(li.quantity)
                            revenue += float(li.price) * int(li.quantity)

                lines += [
                    f"\nSales ({start_date} → {end_date}):",
                    f"Units Sold:  {units_sold}",
                    f"Revenue:     ${revenue:,.2f}",
                ]

            return [types.TextContent(type="text", text="\n".join(lines))]

        # ── get-top-products ──────────────────────────────────────────────────
        elif name == "get-top-products":
            start_date = arguments["start_date"]
            end_date = arguments["end_date"]
            limit = int(arguments.get("limit", 10))

            orders = shopify.Order.find(
                created_at_min=f"{start_date}T00:00:00+00:00",
                created_at_max=f"{end_date}T23:59:59+00:00",
                status="any",
                limit=250,
            )

            product_stats: dict[str, dict] = {}
            for order in orders:
                for li in order.line_items:
                    pid = str(li.product_id)
                    if pid not in product_stats:
                        product_stats[pid] = {"title": li.title, "revenue": 0.0, "units": 0}
                    product_stats[pid]["revenue"] += float(li.price) * int(li.quantity)
                    product_stats[pid]["units"] += int(li.quantity)

            if not product_stats:
                return [types.TextContent(
                    type="text",
                    text=f"No sales data found for {start_date} to {end_date}",
                )]

            ranked = sorted(product_stats.values(), key=lambda x: x["revenue"], reverse=True)[:limit]
            lines = [f"Top {len(ranked)} Products by Revenue ({start_date} → {end_date}):\n"]
            for i, p in enumerate(ranked, 1):
                lines.append(f"{i:>2}. {p['title']}")
                lines.append(f"     Revenue: ${p['revenue']:,.2f}  |  Units Sold: {p['units']}")

            return [types.TextContent(type="text", text="\n".join(lines))]

        else:
            raise ValueError(f"Unknown tool: {name}")

    except Exception as e:
        return [types.TextContent(type="text", text=f"Error: {str(e)}")]


# ── Entry point ───────────────────────────────────────────────────────────────

async def main():
    async with mcp.server.stdio.stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            InitializationOptions(
                server_name="shopify",
                server_version="0.1.0",
                capabilities=server.get_capabilities(
                    notification_options=NotificationOptions(),
                    experimental_capabilities={},
                ),
            ),
        )


if __name__ == "__main__":
    asyncio.run(main())
