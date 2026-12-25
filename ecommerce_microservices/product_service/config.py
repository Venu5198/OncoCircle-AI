"""Configuration for the Product Management Microservice."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class ProductSettings:
    service_name: str = "Product Management Service"
    host: str = os.getenv("PRODUCT_HOST", "0.0.0.0")
    port: int = int(os.getenv("PRODUCT_PORT", "8001"))
    mongodb_url: str = os.getenv("MONGODB_URL", "mongodb://127.0.0.1:27017")
    database_name: str = os.getenv("PRODUCT_DB_NAME", "ecommerce_products_db")


def get_settings() -> ProductSettings:
    return ProductSettings(
        host=os.getenv("PRODUCT_HOST", "0.0.0.0"),
        port=int(os.getenv("PRODUCT_PORT", "8001")),
        mongodb_url=os.getenv("MONGODB_URL", "mongodb://127.0.0.1:27017"),
        database_name=os.getenv("PRODUCT_DB_NAME", "ecommerce_products_db"),
    )
