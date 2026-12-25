"""End-to-end integration tests for Product (:8001) + Order (:8002) microservices over httpx REST."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Use isolated test DB names in MongoDB so developer data is never modified
RUN_ID = uuid4().hex[:8]
os.environ.setdefault("MONGODB_URL", "mongodb://127.0.0.1:27017")
os.environ["PRODUCT_DB_NAME"] = f"test_ecom_products_{RUN_ID}"
os.environ["ORDER_DB_NAME"] = f"test_ecom_orders_{RUN_ID}"
os.environ["PRODUCT_SERVICE_URL"] = "http://product-service.test"

from order_service.client import product_client  # noqa: E402
from order_service.database import order_db  # noqa: E402
from order_service.main import app as order_app  # noqa: E402
from product_service.database import product_db  # noqa: E402
from product_service.main import app as product_app  # noqa: E402


@pytest_asyncio.fixture()
async def clients():
    await product_db.connect()
    await order_db.connect()

    # Wire Order Service's httpx client directly to Product Service over ASGI HTTP transport
    product_client.transport_override = httpx.ASGITransport(app=product_app)

    try:
        async with (
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=product_app),
                base_url="http://product-service.test",
            ) as p_client,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=order_app),
                base_url="http://order-service.test",
            ) as o_client,
        ):
            yield p_client, o_client
    finally:
        product_client.transport_override = None
        if product_db.client is not None:
            await product_db.client.drop_database(os.environ["PRODUCT_DB_NAME"])
        if order_db.client is not None:
            await order_db.client.drop_database(os.environ["ORDER_DB_NAME"])
        await order_db.disconnect()
        await product_db.disconnect()


@pytest.mark.asyncio
async def test_product_crud_and_stock_endpoints(clients):
    p_client, _ = clients

    health = await p_client.get("/health")
    assert health.status_code == 200
    assert health.json()["mongodb"] is True

    # 1. Create product
    created = await p_client.post(
        "/products",
        json={
            "sku": f"LAP-{RUN_ID}",
            "name": "ThinkPad X1",
            "category": "Laptops",
            "description": "14-inch workstation",
            "price": 1299.5,
            "stock_quantity": 10,
        },
    )
    assert created.status_code == 201
    prod = created.json()
    pid = prod["id"]
    assert prod["stock_quantity"] == 10
    assert prod["available"] is True

    # 2. List & filter
    listed = await p_client.get("/products", params={"category": "laptops", "in_stock_only": True})
    assert listed.status_code == 200
    assert any(item["id"] == pid for item in listed.json())

    # 3. Update price & details
    updated = await p_client.put(f"/products/{pid}", json={"price": 1199.0, "name": "ThinkPad X1 Carbon"})
    assert updated.status_code == 200
    assert updated.json()["price"] == 1199.0

    # 4. Adjust stock safely
    adj = await p_client.patch(f"/products/{pid}/stock", json={"delta": -4})
    assert adj.status_code == 200
    assert adj.json()["stock_quantity"] == 6

    # Reject over-deduction atomically
    fail_adj = await p_client.patch(f"/products/{pid}/stock", json={"delta": -99})
    assert fail_adj.status_code == 409

    # 5. Delete product
    deleted = await p_client.delete(f"/products/{pid}")
    assert deleted.status_code == 200
    missing = await p_client.get(f"/products/{pid}")
    assert missing.status_code == 404


@pytest.mark.asyncio
async def test_order_places_reserves_rolls_back_and_cancels_over_rest(clients):
    p_client, o_client = clients

    health = await o_client.get("/health")
    assert health.status_code == 200
    assert health.json()["product_service_reachable"] is True

    p1 = (
        await p_client.post(
            "/products",
            json={
                "sku": f"MSE-{RUN_ID}",
                "name": "Ergonomic Mouse",
                "category": "peripherals",
                "price": 45.0,
                "stock_quantity": 5,
            },
        )
    ).json()
    p2 = (
        await p_client.post(
            "/products",
            json={
                "sku": f"KBD-{RUN_ID}",
                "name": "Mechanical Keyboard",
                "category": "peripherals",
                "price": 110.0,
                "stock_quantity": 1,
            },
        )
    ).json()

    # Multi-item order exceeding p2 stock must fail AND restore p1 stock atomically
    failed_order = await o_client.post(
        "/orders",
        json={
            "customer_name": "Kiran Rao",
            "customer_email": "kiran@example.com",
            "shipping_address": "12 Park Street",
            "items": [
                {"product_id": p1["id"], "quantity": 2},
                {"product_id": p2["id"], "quantity": 3},
            ],
        },
    )
    assert failed_order.status_code == 409
    p1_after_rollback = (await p_client.get(f"/products/{p1['id']}")).json()
    assert p1_after_rollback["stock_quantity"] == 5

    # Valid order deducts stock for both items and persists total from Product Service
    placed = await o_client.post(
        "/orders",
        json={
            "customer_name": "Kiran Rao",
            "customer_email": "kiran@example.com",
            "shipping_address": "12 Park Street",
            "items": [
                {"product_id": p1["id"], "quantity": 2},
                {"product_id": p2["id"], "quantity": 1},
            ],
        },
    )
    assert placed.status_code == 201
    order = placed.json()
    assert order["status"] == "placed"
    assert order["total_amount"] == 200.0
    assert (await p_client.get(f"/products/{p1['id']}")).json()["stock_quantity"] == 3
    p2_zero = (await p_client.get(f"/products/{p2['id']}")).json()
    assert p2_zero["stock_quantity"] == 0
    assert p2_zero["available"] is False

    # View placed order
    fetched = await o_client.get(f"/orders/{order['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["id"] == order["id"]

    # Cancel order -> restores stock back to Product Service
    cancelled = await o_client.post(f"/orders/{order['id']}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert (await p_client.get(f"/products/{p1['id']}")).json()["stock_quantity"] == 5
    assert (await p_client.get(f"/products/{p2['id']}")).json()["stock_quantity"] == 1

    # Double-cancel must be rejected cleanly
    double_cancel = await o_client.post(f"/orders/{order['id']}/cancel")
    assert double_cancel.status_code == 409
