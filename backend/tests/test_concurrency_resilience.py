"""Tests for WebP media conversion, idempotency replay, circuit breakers, and p95 latency telemetry."""

from __future__ import annotations

import io
from PIL import Image

from backend.app.main import _LatencyTracker
from backend.app.services.media_optimizer import optimize_image_to_webp
from backend.app.services.service_client import CircuitBreaker


def test_webp_conversion_and_resizing():
    # Generate a large 2400x1800 RGB PNG in memory
    img = Image.new("RGB", (2400, 1800), color=(13, 148, 136))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    raw_png = buf.getvalue()

    out_bytes, out_mime, out_ext = optimize_image_to_webp(raw_png, "image/png", max_dim=1200, quality=82)
    assert out_mime == "image/webp"
    assert out_ext == ".webp"
    with Image.open(io.BytesIO(out_bytes)) as parsed:
        assert parsed.format == "WEBP"
        assert max(parsed.width, parsed.height) <= 1200


def test_circuit_breaker_opens_and_recovers():
    cb = CircuitBreaker("test_svc", failure_threshold=3, recovery_seconds=10.0)
    assert not cb.is_open
    cb.record_failure()
    cb.record_failure()
    assert not cb.is_open
    cb.record_failure()
    assert cb.is_open
    cb.record_success()
    assert not cb.is_open


def test_latency_tracker_p95():
    tracker = _LatencyTracker()
    for ms in range(1, 101):
        tracker.record(float(ms), 200)
    tracker.record(250.0, 502)
    snap = tracker.snapshot()
    assert snap["total_requests"] == 101
    assert snap["errors_5xx"] == 1
    assert snap["p50"] >= 45.0
    assert snap["p95"] >= 95.0
    assert snap["p99"] >= 99.0


def test_idempotency_replay_and_metrics_headers(client):
    reg = client.post(
        "/api/auth/register",
        json={"username": "idem_patient", "password": "Password123!", "display_name": "Idem Patient", "role": "patient"},
    )
    assert reg.status_code == 201
    auth = reg.json()
    headers = {"Authorization": f"Bearer {auth['access_token']}", "Idempotency-Key": "test-idem-key-001"}
    r1 = client.post("/api/conversations/direct", json={"recipient_id": auth["user"]["id"]}, headers=headers)
    r2 = client.post("/api/conversations/direct", json={"recipient_id": auth["user"]["id"]}, headers=headers)
    assert r1.status_code == r2.status_code
    assert r2.headers.get("X-Idempotent-Replay") == "true"

    metrics_resp = client.get("/api/metrics")
    assert metrics_resp.status_code == 200
    assert "X-Request-ID" in metrics_resp.headers
    assert "X-Response-Time-Ms" in metrics_resp.headers
    data = metrics_resp.json()
    assert "latency_ms" in data
    assert data["latency_ms"]["total_requests"] >= 2


def test_female_skin_glb_model_and_registration_biological_sex(client):
    from pathlib import Path
    import trimesh

    glb_path = Path("frontend/static/models/female_body.glb")
    assert glb_path.is_file()
    scene = trimesh.load(str(glb_path))
    tris = sum(len(g.faces) for g in scene.geometry.values())
    assert tris > 50000
    assert any("skeleton" in k or "ribs" in k or "pelvis" in k for k in scene.geometry.keys())

    reg = client.post(
        "/api/auth/register",
        json={
            "username": "anita_breast_fem",
            "password": "Password123!",
            "display_name": "Anita Female",
            "role": "patient",
            "biological_sex": "female",
        },
    )
    assert reg.status_code == 201
    auth = reg.json()
    assert auth["user"]["biological_sex"] == "female"
    me_circle = client.get("/api/care-circles/me", headers={"Authorization": f"Bearer {auth['access_token']}"})
    assert me_circle.status_code == 200
    assert me_circle.json()[0]["biological_sex"] == "female"
