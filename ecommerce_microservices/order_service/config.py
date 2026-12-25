"""Configuration for the Order Management Microservice."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class OrderSettings:
    service_name: str = "Order Management Service"
    host: str = os.getenv("ORDER_HOST", "0.0.0.0")
    port: int = int(os.getenv("ORDER_PORT", "8002"))
    mongodb_url: str = os.getenv("MONGODB_URL", "mongodb://127.0.0.1:27017")
    database_name: str = os.getenv("ORDER_DB_NAME", "ecommerce_orders_db")
    product_service_url: str = os.getenv("PRODUCT_SERVICE_URL", "http://127.0.0.1:8001")
    request_timeout_s: float = float(os.getenv("PRODUCT_TIMEOUT_SECONDS", "5.0"))


def get_settings() -> OrderSettings:
    return OrderSettings(
        host=os.getenv("ORDER_HOST", "0.0.0.0"),
        port=int(os.getenv("ORDER_PORT", "8002")),
        mongodb_url=os.getenv("MONGODB_URL", "mongodb://127.0.0.1:27017"),
        database_name=os.getenv("ORDER_DB_NAME", "ecommerce_orders_db"),
        product_service_url=os.getenv("PRODUCT_SERVICE_URL", "http://127.0.0.1:8001"),
        request_timeout_s=float(os.getenv("PRODUCT_TIMEOUT_SECONDS", "5.0")),
    )
