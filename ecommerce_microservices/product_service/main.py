"""FastAPI Product Management Microservice (Default Port 8001)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, Optional

from bson import ObjectId
from fastapi import FastAPI, HTTPException, Query, status
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from .database import product_db
from .models import (
    ProductCreate,
    ProductResponse,
    ProductUpdate,
    StockAdjustRequest,
    StockReservationRequest,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_object_id(product_id: str) -> ObjectId:
    if not ObjectId.is_valid(product_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid product ID format")
    return ObjectId(product_id)


def _serialize_product(doc: dict[str, Any]) -> ProductResponse:
    qty = int(doc.get("stock_quantity", 0))
    return ProductResponse(
        id=str(doc["_id"]),
        sku=doc["sku"],
        name=doc["name"],
        category=doc.get("category", "general"),
        description=doc.get("description", ""),
        price=round(float(doc["price"]), 2),
        stock_quantity=qty,
        available=qty > 0,
        created_at=doc["created_at"],
        updated_at=doc["updated_at"],
    )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await product_db.connect()
    try:
        yield
    finally:
        await product_db.disconnect()


app = FastAPI(
    title="E-Commerce Product Management Service",
    version="1.0.0",
    description="Independent FastAPI + MongoDB service for product CRUD and atomic stock availability.",
    lifespan=lifespan,
)


@app.get("/health", tags=["health"])
async def health() -> dict[str, Any]:
    db_ok = await product_db.ping()
    return {"service": "product_service", "status": "ok" if db_ok else "degraded", "mongodb": db_ok}


@app.post("/products", response_model=ProductResponse, status_code=status.HTTP_201_CREATED, tags=["products"])
async def create_product(payload: ProductCreate) -> ProductResponse:
    now = _utc_now()
    doc = {
        "sku": payload.sku.strip().upper(),
        "name": payload.name.strip(),
        "category": payload.category.strip().lower(),
        "description": payload.description.strip(),
        "price": round(float(payload.price), 2),
        "stock_quantity": int(payload.stock_quantity),
        "created_at": now,
        "updated_at": now,
    }
    try:
        res = await product_db.products.insert_one(doc)
    except DuplicateKeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Product with SKU '{doc['sku']}' already exists",
        ) from exc
    doc["_id"] = res.inserted_id
    return _serialize_product(doc)


@app.get("/products", response_model=list[ProductResponse], tags=["products"])
async def list_products(
    category: Optional[str] = Query(default=None),
    in_stock_only: bool = Query(default=False),
    search: Optional[str] = Query(default=None),
) -> list[ProductResponse]:
    query: dict[str, Any] = {}
    if category:
        query["category"] = category.strip().lower()
    if in_stock_only:
        query["stock_quantity"] = {"$gt": 0}
    if search:
        query["$or"] = [
            {"name": {"$regex": search.strip(), "$options": "i"}},
            {"sku": {"$regex": search.strip(), "$options": "i"}},
        ]
    cursor = product_db.products.find(query).sort("created_at", -1)
    docs = await cursor.to_list(length=200)
    return [_serialize_product(d) for d in docs]


@app.get("/products/{product_id}", response_model=ProductResponse, tags=["products"])
async def get_product(product_id: str) -> ProductResponse:
    oid = _parse_object_id(product_id)
    doc = await product_db.products.find_one({"_id": oid})
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
    return _serialize_product(doc)


@app.put("/products/{product_id}", response_model=ProductResponse, tags=["products"])
async def update_product(product_id: str, payload: ProductUpdate) -> ProductResponse:
    oid = _parse_object_id(product_id)
    updates = {k: v for k, v in payload.model_dump(exclude_unset=True).items() if v is not None}
    if not updates:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No update fields supplied")
    if "category" in updates:
        updates["category"] = str(updates["category"]).strip().lower()
    if "name" in updates:
        updates["name"] = str(updates["name"]).strip()
    if "price" in updates:
        updates["price"] = round(float(updates["price"]), 2)
    updates["updated_at"] = _utc_now()

    doc = await product_db.products.find_one_and_update(
        {"_id": oid},
        {"$set": updates},
        return_document=ReturnDocument.AFTER,
    )
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
    return _serialize_product(doc)


@app.patch("/products/{product_id}/stock", response_model=ProductResponse, tags=["stock"])
async def adjust_stock(product_id: str, payload: StockAdjustRequest) -> ProductResponse:
    oid = _parse_object_id(product_id)
    now = _utc_now()
    if payload.stock_quantity is not None:
        doc = await product_db.products.find_one_and_update(
            {"_id": oid},
            {"$set": {"stock_quantity": int(payload.stock_quantity), "updated_at": now}},
            return_document=ReturnDocument.AFTER,
        )
        if not doc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
        return _serialize_product(doc)

    if payload.delta is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Provide either 'delta' or 'stock_quantity'")

    if payload.delta < 0:
        needed = abs(int(payload.delta))
        doc = await product_db.products.find_one_and_update(
            {"_id": oid, "stock_quantity": {"$gte": needed}},
            {"$inc": {"stock_quantity": -needed}, "$set": {"updated_at": now}},
            return_document=ReturnDocument.AFTER,
        )
        if not doc:
            existing = await product_db.products.find_one({"_id": oid})
            if not existing:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Insufficient stock for '{existing['name']}': available={existing['stock_quantity']}, requested={needed}",
            )
        return _serialize_product(doc)

    doc = await product_db.products.find_one_and_update(
        {"_id": oid},
        {"$inc": {"stock_quantity": int(payload.delta)}, "$set": {"updated_at": now}},
        return_document=ReturnDocument.AFTER,
    )
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
    return _serialize_product(doc)


@app.post("/products/{product_id}/reserve", response_model=ProductResponse, tags=["stock"])
async def reserve_stock(product_id: str, payload: StockReservationRequest) -> ProductResponse:
    """Atomically deduct stock when an order is placed by Order Service."""
    return await adjust_stock(product_id, StockAdjustRequest(delta=-payload.quantity))


@app.post("/products/{product_id}/release", response_model=ProductResponse, tags=["stock"])
async def release_stock(product_id: str, payload: StockReservationRequest) -> ProductResponse:
    """Atomically restore stock when an order is cancelled by Order Service."""
    return await adjust_stock(product_id, StockAdjustRequest(delta=payload.quantity))


@app.delete("/products/{product_id}", tags=["products"])
async def delete_product(product_id: str) -> dict[str, str]:
    oid = _parse_object_id(product_id)
    res = await product_db.products.delete_one({"_id": oid})
    if res.deleted_count == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
    return {"status": "deleted", "product_id": product_id}
