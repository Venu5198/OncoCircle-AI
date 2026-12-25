"""Pydantic request and response schemas for Order Management API."""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field


class OrderItemRequest(BaseModel):
    product_id: str = Field(..., min_length=12, max_length=64)
    quantity: int = Field(..., gt=0, le=1000)


class OrderCreate(BaseModel):
    customer_name: str = Field(..., min_length=2, max_length=120, examples=["Aarav Sharma"])
    customer_email: str = Field(..., min_length=5, max_length=160, examples=["aarav@example.com"])
    shipping_address: str = Field(..., min_length=5, max_length=400, examples=["42 MG Road, Bengaluru"])
    items: list[OrderItemRequest] = Field(..., min_length=1, max_length=50)


class OrderItemSummary(BaseModel):
    product_id: str
    sku: str
    name: str
    unit_price: float
    quantity: int
    line_total: float


class OrderResponse(BaseModel):
    id: str
    customer_name: str
    customer_email: str
    shipping_address: str
    status: Literal["placed", "cancelled"]
    items: list[OrderItemSummary]
    total_amount: float
    created_at: datetime
    updated_at: datetime
    cancelled_at: Optional[datetime] = None
