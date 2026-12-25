"""Pydantic request and response schemas for Product Management API."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class ProductCreate(BaseModel):
    sku: str = Field(..., min_length=2, max_length=64, examples=["SKU-LAPTOP-01"])
    name: str = Field(..., min_length=2, max_length=140, examples=["ProBook 14 Laptop"])
    category: str = Field(default="general", min_length=2, max_length=64, examples=["electronics"])
    description: str = Field(default="", max_length=1000)
    price: float = Field(..., gt=0, examples=[899.99])
    stock_quantity: int = Field(..., ge=0, examples=[25])


class ProductUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=140)
    category: Optional[str] = Field(default=None, min_length=2, max_length=64)
    description: Optional[str] = Field(default=None, max_length=1000)
    price: Optional[float] = Field(default=None, gt=0)
    stock_quantity: Optional[int] = Field(default=None, ge=0)


class StockAdjustRequest(BaseModel):
    delta: Optional[int] = Field(default=None, description="Relative stock change (e.g. -2 or +5)")
    stock_quantity: Optional[int] = Field(default=None, ge=0, description="Absolute stock level override")


class StockReservationRequest(BaseModel):
    quantity: int = Field(..., gt=0, le=10000)


class ProductResponse(BaseModel):
    id: str
    sku: str
    name: str
    category: str
    description: str
    price: float
    stock_quantity: int
    available: bool
    created_at: datetime
    updated_at: datetime
