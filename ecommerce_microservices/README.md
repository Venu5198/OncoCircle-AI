# E-Commerce Microservices Backend (FastAPI + MongoDB + `httpx`)

Two independent FastAPI + MongoDB microservices communicating over REST APIs via `httpx`:

1. **Product Management Service (`:8001`)** — [product_service/main.py](product_service/main.py)
   - Add, view, search, update, and delete products (`POST /products`, `GET /products`, `GET /products/{id}`, `PUT /products/{id}`, `DELETE /products/{id}`).
   - Atomic stock management (`PATCH /products/{id}/stock`, `POST /products/{id}/reserve`, `POST /products/{id}/release`) using MongoDB conditional `find_one_and_update` to prevent overselling.
   - Database: `ecommerce_products_db` (`products` collection, unique `sku` index).

2. **Order Management Service (`:8002`)** — [order_service/main.py](order_service/main.py)
   - Place, list, view, and cancel orders (`POST /orders`, `GET /orders`, `GET /orders/{id}`, `POST /orders/{id}/cancel`).
   - Calls Product Service over HTTP (`httpx.AsyncClient` in [order_service/client.py](order_service/client.py)) to reserve stock atomically when placing an order, rolls back earlier items if a multi-item order runs out of stock mid-flight, and restores stock on order cancellation.
   - Database: `ecommerce_orders_db` (`orders` collection).

## Run Independently (Ports `:8001` and `:8002`)

```powershell
# Terminal 1 — Product Service (:8001)
uvicorn product_service.main:app --host 0.0.0.0 --port 8001

# Terminal 2 — Order Service (:8002)
$env:PRODUCT_SERVICE_URL="http://127.0.0.1:8001"
uvicorn order_service.main:app --host 0.0.0.0 --port 8002
```

Interactive Swagger docs:
- Product API: `http://127.0.0.1:8001/docs`
- Order API: `http://127.0.0.1:8002/docs`

> Note: If running alongside OncoCircle's local Docker proxy (`8001`–`8005`), pass `-ProductPort 8101 -OrderPort 8102` to `.\run_services.ps1` or stop OncoCircle's proxy before binding `:8001` / `:8002`.

## Run Verification Tests

```powershell
..\.venv\Scripts\pytest.exe tests\test_microservices.py -v
```
