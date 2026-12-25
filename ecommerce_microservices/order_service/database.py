"""Async MongoDB connection helper for Order Service."""

from __future__ import annotations

from pymongo import AsyncMongoClient, ASCENDING, DESCENDING
from pymongo.asynchronous.collection import AsyncCollection
from pymongo.asynchronous.database import AsyncDatabase

from .config import get_settings


class OrderDatabase:
    def __init__(self) -> None:
        self.client: AsyncMongoClient | None = None
        self.db: AsyncDatabase | None = None

    async def connect(self) -> None:
        settings = get_settings()
        self.client = AsyncMongoClient(settings.mongodb_url, serverSelectionTimeoutMS=5000)
        self.db = self.client[settings.database_name]
        await self.orders.create_index([("customer_email", ASCENDING), ("created_at", DESCENDING)])
        await self.orders.create_index([("status", ASCENDING)])

    async def disconnect(self) -> None:
        if self.client is not None:
            await self.client.close()
            self.client = None
            self.db = None

    @property
    def orders(self) -> AsyncCollection:
        if self.db is None:
            raise RuntimeError("Order database is not connected")
        return self.db["orders"]

    async def ping(self) -> bool:
        if self.client is None:
            return False
        try:
            await self.client.admin.command("ping")
            return True
        except Exception:
            return False


order_db = OrderDatabase()
