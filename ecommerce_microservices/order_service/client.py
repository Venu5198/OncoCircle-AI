"""Async REST client (`httpx`) connecting Order Service (:8002) -> Product Service (:8001)."""

from __future__ import annotations

from typing import Any, Optional

import httpx
from fastapi import HTTPException, status

from .config import get_settings


class ProductServiceClient:
    """Communicates with the independent Product Service over HTTP REST APIs."""

    def __init__(self, transport_override: Optional[httpx.AsyncBaseTransport] = None) -> None:
        self.transport_override = transport_override

    def _client(self) -> httpx.AsyncClient:
        settings = get_settings()
        kwargs: dict[str, Any] = {
            "base_url": settings.product_service_url.rstrip("/"),
            "timeout": settings.request_timeout_s,
        }
        if self.transport_override is not None:
            kwargs["transport"] = self.transport_override
        return httpx.AsyncClient(**kwargs)

    async def ping_product_service(self) -> bool:
        try:
            async with self._client() as client:
                resp = await client.get("/health")
                return resp.status_code == 200
        except httpx.HTTPError:
            return False

    async def reserve_item(self, product_id: str, quantity: int) -> dict[str, Any]:
        """Reserve stock on Product Service via POST /products/{id}/reserve."""
        try:
            async with self._client() as client:
                resp = await client.post(
                    f"/products/{product_id}/reserve",
                    json={"quantity": quantity},
                )
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Product Service unavailable: {exc}",
            ) from exc

        if resp.status_code >= 400:
            detail = resp.json().get("detail", resp.text) if resp.headers.get("content-type", "").startswith("application/json") else resp.text
            raise HTTPException(status_code=resp.status_code, detail=detail)
        return resp.json()

    async def release_item(self, product_id: str, quantity: int) -> dict[str, Any]:
        """Restore stock on Product Service via POST /products/{id}/release."""
        try:
            async with self._client() as client:
                resp = await client.post(
                    f"/products/{product_id}/release",
                    json={"quantity": quantity},
                )
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Product Service unavailable during stock release: {exc}",
            ) from exc

        if resp.status_code >= 400:
            detail = resp.json().get("detail", resp.text) if resp.headers.get("content-type", "").startswith("application/json") else resp.text
            raise HTTPException(status_code=resp.status_code, detail=detail)
        return resp.json()


product_client = ProductServiceClient()
