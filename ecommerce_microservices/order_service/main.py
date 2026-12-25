"""FastAPI Order Management Microservice (Default Port 8002)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, Optional

from bson import ObjectId
from fastapi import FastAPI, HTTPException, Query, status
from pymongo import ReturnDocument

from .client import product_client
from .database import order_db
from .models import OrderCreate, OrderItemSummary, OrderResponse


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_object_id(order_id: str) -> ObjectId:
    if not ObjectId.is_valid(order_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid order ID format")
    return ObjectId(order_id)


def _serialize_order(doc: dict[str, Any]) -> OrderResponse:
    return OrderResponse(
        id=str(doc["_id"]),
        customer_name=doc["customer_name"],
        customer_email=doc["customer_email"],
        shipping_address=doc["shipping_address"],
        status=doc["status"],
        items=[OrderItemSummary(**item) for item in doc.get("items", [])],
        total_amount=round(float(doc["total_amount"]), 2),
        created_at=doc["created_at"],
        updated_at=doc["updated_at"],
        cancelled_at=doc.get("cancelled_at"),
    )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await order_db.connect()
    try:
        yield
    finally:
        await order_db.disconnect()


app = FastAPI(
    title="E-Commerce Order Management Service",
    version="1.0.0",
    description="Independent FastAPI + MongoDB service that places, views, and cancels orders via REST calls to Product Service.",
    lifespan=lifespan,
)


@app.get("/health", tags=["health"])
async def health() -> dict[str, Any]:
    db_ok = await order_db.ping()
    product_ok = await product_client.ping_product_service()
    return {
        "service": "order_service",
        "status": "ok" if db_ok else "degraded",
        "mongodb": db_ok,
        "product_service_reachable": product_ok,
    }


@app.post("/orders", response_model=OrderResponse, status_code=status.HTTP_201_CREATED, tags=["orders"])
async def place_order(payload: OrderCreate) -> OrderResponse:
    """Place an order by atomically reserving stock per item via Product Service REST API."""
    # Merge duplicate product_id rows cleanly before calling Product Service
    merged_qty: dict[str, int] = {}
    for item in payload.items:
        merged_qty[item.product_id] = merged_qty.get(item.product_id, 0) + int(item.quantity)

    reserved_items: list[tuple[str, int, dict[str, Any]]] = []
    try:
        for pid, qty in merged_qty.items():
            prod = await product_client.reserve_item(pid, qty)
            reserved_items.append((pid, qty, prod))
    except Exception:
        # Compensating rollback for any already-reserved products in this order
        for r_pid, r_qty, _ in reserved_items:
            try:
                await product_client.release_item(r_pid, r_qty)
            except Exception:
                pass
        raise

    line_items: list[dict[str, Any]] = []
    total_amount = 0.0
    for pid, qty, prod in reserved_items:
        unit_price = round(float(prod["price"]), 2)
        line_total = round(unit_price * qty, 2)
        total_amount += line_total
        line_items.append(
            {
                "product_id": pid,
                "sku": prod["sku"],
                "name": prod["name"],
                "unit_price": unit_price,
                "quantity": qty,
                "line_total": line_total,
            }
        )

    now = _utc_now()
    doc = {
        "customer_name": payload.customer_name.strip(),
        "customer_email": payload.customer_email.strip().lower(),
        "shipping_address": payload.shipping_address.strip(),
        "status": "placed",
        "items": line_items,
        "total_amount": round(total_amount, 2),
        "created_at": now,
        "updated_at": now,
        "cancelled_at": None,
    }
    try:
        res = await order_db.orders.insert_one(doc)
    except Exception:
        for r_pid, r_qty, _ in reserved_items:
            try:
                await product_client.release_item(r_pid, r_qty)
            except Exception:
                pass
        raise

    doc["_id"] = res.inserted_id
    return _serialize_order(doc)


@app.get("/orders", response_model=list[OrderResponse], tags=["orders"])
async def list_orders(
    customer_email: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
) -> list[OrderResponse]:
    query: dict[str, Any] = {}
    if customer_email:
        query["customer_email"] = customer_email.strip().lower()
    if status_filter:
        query["status"] = status_filter.strip().lower()
    cursor = order_db.orders.find(query).sort("created_at", -1)
    docs = await cursor.to_list(length=200)
    return [_serialize_order(d) for d in docs]


@app.get("/orders/{order_id}", response_model=OrderResponse, tags=["orders"])
async def get_order(order_id: str) -> OrderResponse:
    oid = _parse_object_id(order_id)
    doc = await order_db.orders.find_one({"_id": oid})
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    return _serialize_order(doc)


@app.post("/orders/{order_id}/cancel", response_model=OrderResponse, tags=["orders"])
async def cancel_order(order_id: str) -> OrderResponse:
    """Cancel a placed order and release reserved stock back to Product Service via REST API."""
    oid = _parse_object_id(order_id)
    now = _utc_now()
    # Atomic state transition ensures only 1 concurrent cancel releases stock
    doc = await order_db.orders.find_one_and_update(
        {"_id": oid, "status": "placed"},
        {"$set": {"status": "cancelled", "cancelled_at": now, "updated_at": now}},
        return_document=ReturnDocument.AFTER,
    )
    if not doc:
        existing = await order_db.orders.find_one({"_id": oid})
        if not existing:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Order is already '{existing['status']}' and cannot be cancelled again",
        )

    for item in doc.get("items", []):
        try:
            await product_client.release_item(item["product_id"], int(item["quantity"]))
        except HTTPException as exc:
            # Ignore 404 if product was deleted after ordering; re-raise service errors after reverting status
            if exc.status_code != status.HTTP_404_NOT_FOUND:
                await order_db.orders.update_one(
                    {"_id": oid},
                    {"$set": {"status": "placed", "cancelled_at": None, "updated_at": _utc_now()}},
                )
                raise
    return _serialize_order(doc)
