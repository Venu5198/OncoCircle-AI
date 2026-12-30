"""Tests for AES-256-GCM at-rest encryption, PII scrubbing, 4-tier FastAPI isolation & REST bridge."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.config import get_settings
from backend.app.main import create_app
from backend.app.services.crypto_service import (
    ENVELOPE_MAGIC,
    decrypt_bytes,
    encrypt_bytes,
    is_encrypted_blob,
    scrub_pii_for_ai,
)


def _register_and_circle(client: TestClient, username: str = "tier_pat") -> tuple[str, str, str]:
    reg = client.post(
        "/api/auth/register",
        json={"username": username, "display_name": "Rajesh Kumar", "password": "StrongPass123!", "role": "patient"},
    )
    assert reg.status_code == 201
    data = reg.json()
    tok = data["access_token"]
    uid = data["user"]["id"]
    circle = client.post(
        "/api/care-circles",
        json={"cancer_type": "Non-Small Cell Lung Cancer", "stage": "Stage IIIA"},
        headers={"Authorization": f"Bearer {tok}"},
    )
    assert circle.status_code in (200, 201)
    return tok, uid, circle.json()["id"]


def test_aes256_storage_encryption_and_pii_scrubber(client: TestClient) -> None:
    # 1. Direct round-trip + legacy plaintext passthrough
    sample = b"Patient Rajesh Kumar | Paclitaxel 80mg | ANC 1.8"
    blob = encrypt_bytes(sample)
    assert is_encrypted_blob(blob)
    assert blob.startswith(ENVELOPE_MAGIC)
    assert b"Paclitaxel" not in blob
    assert decrypt_bytes(blob) == sample
    assert decrypt_bytes(b"legacy-plain-pdf-bytes") == b"legacy-plain-pdf-bytes"

    # 2. Outbound AI PII scrubber
    raw_prompt = (
        "Patient Rajesh Kumar (MRN: ONCO-9921) ph +91 9876543210 email rajesh@example.com "
        "ID 4412 8899 1122 has mild nausea."
    )
    scrubbed, count = scrub_pii_for_ai(raw_prompt, extra_names=["Rajesh Kumar"])
    assert count >= 4
    assert "rajesh@example.com" not in scrubbed
    assert "9876543210" not in scrubbed
    assert "4412 8899 1122" not in scrubbed
    assert "ONCO-9921" not in scrubbed
    assert "Rajesh Kumar" not in scrubbed

    # 3. End-to-end encrypted report upload & decrypted authorized download
    tok, _uid, cid = _register_and_circle(client, "enc_pat1")
    secret_report = b"CBC Lab Report: WBC 4.5, ANC 1.9, Creatinine 0.9 mg/dL SECRET_MARKER_99"
    up = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Encrypted CBC", "category": "cbc"},
        files={"file": ("cbc_encrypted.txt", secret_report, "text/plain")},
        headers={"Authorization": f"Bearer {tok}"},
    )
    assert up.status_code == 201
    rep_id = up.json()["id"]

    # Confirm ciphertext on disk does NOT contain plaintext string
    reports_dir = Path(get_settings().resolved_storage_path) / "reports"
    stored_files = list(reports_dir.glob("*.txt"))
    assert len(stored_files) >= 1
    disk_bytes = stored_files[-1].read_bytes()
    assert disk_bytes.startswith(ENVELOPE_MAGIC)
    assert b"SECRET_MARKER_99" not in disk_bytes

    # Confirm authorized download returns original plaintext cleanly
    dl = client.get(f"/api/reports/{rep_id}/download", headers={"Authorization": f"Bearer {tok}"})
    assert dl.status_code == 200
    assert dl.content == secret_report


def test_four_tier_isolation_and_internal_rest_bridge() -> None:
    from pymongo import MongoClient
    from backend.app.dependencies import rate_limiter

    get_settings.cache_clear()
    rate_limiter.reset()
    settings = get_settings()
    sync_client = MongoClient(settings.mongodb_url)
    sync_client.drop_database(settings.mongodb_database)
    sync_client.close()
    internal_tok = settings.resolved_internal_service_token

    # Spin up separate tier-locked FastAPI apps sequentially (CRITICAL :9001 -> HIGH :9002 -> MEDIUM :9003)
    with TestClient(create_app("critical")) as crit_tc:
        reg = crit_tc.post(
            "/api/auth/register",
            json={"username": "tier_pat2", "display_name": "Rajesh Kumar", "password": "StrongPass123!", "role": "patient"},
        )
        assert reg.status_code == 201
        tok = reg.json()["access_token"]
        uid = reg.json()["user"]["id"]
        circle = crit_tc.post(
            "/api/care-circles",
            json={"cancer_type": "Non-Small Cell Lung Cancer", "stage": "Stage IIIA"},
            headers={"Authorization": f"Bearer {tok}"},
        )
        assert circle.status_code in (200, 201)
        cid = circle.json()["id"]

        assert crit_tc.get("/api/architecture/tiers").json()["active_service_tier"] == "critical"
        assert crit_tc.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 200
        assert crit_tc.get("/api/clinician/roster", headers={"Authorization": f"Bearer {tok}"}).status_code == 404

        assert crit_tc.get("/internal/v1/security-status").status_code == 403
        assert crit_tc.get("/internal/v1/security-status", headers={"X-Internal-Token": "wrong"}).status_code == 403
        sec = crit_tc.get("/internal/v1/security-status", headers={"X-Internal-Token": internal_tok})
        assert sec.status_code == 200
        assert sec.json()["aes_256_gcm_ready"] is True

        chk = crit_tc.post(
            f"/internal/v1/circles/{cid}/access-check",
            json={"user_id": uid, "scope": "clinical", "audit_action": "tier_rest_check"},
            headers={"X-Internal-Token": internal_tok},
        )
        assert chk.status_code == 200
        assert chk.json()["authorized"] is True

    with TestClient(create_app("high")) as high_tc:
        assert high_tc.get("/api/architecture/tiers").json()["active_service_tier"] == "high"
        assert high_tc.get("/api/triage-alerts", headers={"Authorization": f"Bearer {tok}"}).status_code == 200
        assert high_tc.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 404

    with TestClient(create_app("medium")) as med_tc:
        assert med_tc.get("/api/architecture/tiers").json()["active_service_tier"] == "medium"
        assert med_tc.get(f"/api/care-circles/{cid}/calendar", headers={"Authorization": f"Bearer {tok}"}).status_code == 200
        assert med_tc.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 404

        assert med_tc.post("/internal/v1/ws/dispatch", json={"recipients": [uid], "event": "triage.alert", "data": {}}).status_code == 403
        ws_relay = med_tc.post(
            "/internal/v1/ws/dispatch",
            json={"recipients": [uid], "event": "triage.alert", "data": {"triage_level": "amber"}},
            headers={"X-Internal-Token": internal_tok},
        )
        assert ws_relay.status_code == 200
        assert ws_relay.json()["status"] == "dispatched"


def test_global_exception_handlers_sanitize_errors_and_attach_request_id(client: TestClient) -> None:
    """Validation errors and unhandled exceptions return structured JSON with X-Request-ID."""
    # 1. Validation error (422) includes readable detail + errors + request_id
    bad_reg = client.post("/api/auth/register", json={"username": "a"})
    assert bad_reg.status_code == 422
    body422 = bad_reg.json()
    assert isinstance(body422.get("detail"), str) and body422["detail"]
    assert isinstance(body422.get("errors"), list)
    assert body422.get("request_id")
    assert bad_reg.headers.get("X-Request-ID") == body422["request_id"]

    # 2. Unhandled Exception (500) returns sanitized JSON without leaking raw stack traces
    from backend.app.main import create_app

    crash_app = create_app("critical")

    @crash_app.get("/api/_test_unhandled_boom")
    async def _boom() -> dict[str, str]:
        raise RuntimeError("SUPER_SECRET_DB_DSN_LEAK")

    with TestClient(crash_app, raise_server_exceptions=False) as tc:
        res500 = tc.get("/api/_test_unhandled_boom")
        assert res500.status_code == 500
        body500 = res500.json()
        assert "SUPER_SECRET_DB_DSN_LEAK" not in res500.text
        assert body500.get("request_id")
        assert res500.headers.get("X-Request-ID") == body500["request_id"]
        assert "An unexpected server error occurred" in body500["detail"]
