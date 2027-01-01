"""Tests for Redis TTL QR share workflow, atomic sequence counters, and tumor size progression extraction."""

import asyncio

from fastapi.testclient import TestClient

from backend.app.database.redis_store import redis_store
from backend.app.services.medical.anatomy_localization import extract_cancer_localization
from backend.tests.helpers import auth_headers


def _reg(client: TestClient, username: str, display_name: str, role: str = "patient") -> dict:
    res = client.post(
        "/api/auth/register",
        json={"username": username, "display_name": display_name, "password": "Password123!", "role": role},
    )
    assert res.status_code == 201, res.text
    return res.json()


def test_tumor_shrinkage_progression_extraction():
    loc_cm = extract_cancer_localization(
        "IMAGING FINDINGS: Partial interval regression of primary right upper lobe mass (decreased from 4.2 cm to 2.8 cm).",
        report_title="HRCT Chest",
    )
    assert loc_cm is not None
    assert loc_cm.target_organ == "lungs"
    assert loc_cm.cancer_subsite == "right_upper_lobe"
    assert loc_cm.baseline_cm == 4.2
    assert loc_cm.current_cm == 2.8

    loc_mm = extract_cancer_localization(
        "Liver MRI: Right hepatic lobe lesion reduced from 35 mm to 22 mm.",
        report_title="Liver MRI",
    )
    assert loc_mm is not None
    assert loc_mm.target_organ == "liver"
    assert loc_mm.cancer_subsite == "right_hepatic_lobe"
    assert loc_mm.baseline_cm == 3.5
    assert loc_mm.current_cm == 2.2

    loc_single = extract_cancer_localization(
        "Sigmoid colon adenocarcinoma 2.6 cm intraluminal mass.",
        report_title="Pathology",
    )
    assert loc_single is not None
    assert loc_single.target_organ == "colon"
    assert loc_single.baseline_cm is None
    assert loc_single.current_cm == 2.6


def test_redis_store_atomic_sequence_and_ttl():
    async def _run():
        await redis_store._fallback.clear()
        s1 = await redis_store.next_sequence("test:opd:seq", seed=4)
        s2 = await redis_store.next_sequence("test:opd:seq", seed=4)
        assert s1 == 5
        assert s2 == 6
        await redis_store.set_json("test:ttl:key", {"ok": True}, ttl_seconds=60)
        assert (await redis_store.get_json("test:ttl:key")) == {"ok": True}
        assert (await redis_store.ttl("test:ttl:key")) > 0
        await redis_store.delete("test:ttl:key")
        assert (await redis_store.get_json("test:ttl:key")) is None

    asyncio.run(_run())


def test_qr_share_lifecycle_multilingual_and_family_rbac(client: TestClient):
    pat = _reg(client, "qrpatient", "QR Patient", role="patient")
    fam = _reg(client, "qrfamily", "QR Family", role="family")
    pat_headers = auth_headers(pat["access_token"])
    fam_headers = auth_headers(fam["access_token"])

    circle_res = client.post(
        "/api/care-circles",
        json={
            "cancer_type": "Non-Small Cell Lung Cancer",
            "stage": "Stage IIIA",
            "diagnosis_summary": "Primary right upper lobe mass decreased from 4.2 cm to 2.8 cm",
            "allergies": ["Sulfa"],
        },
        headers=pat_headers,
    )
    assert circle_res.status_code in (200, 201), circle_res.text
    circle_id = circle_res.json()["id"]

    # Upload a real lab/imaging report so QR resolver tests report summary formatting too
    up_res = client.post(
        f"/api/care-circles/{circle_id}/reports",
        data={"title": "HRCT Follow-up", "category": "imaging"},
        files={"file": ("hrct.txt", b"Right upper lobe mass decreased from 4.2 cm to 2.8 cm. WBC 3.1 x10^9/L.", "text/plain")},
        headers=pat_headers,
    )
    assert up_res.status_code == 201, up_res.text

    # Add family member and confirm strict RBAC denial on clinical QR link
    link_fam = client.post(
        f"/api/care-circles/{circle_id}/members",
        json={"user_id": fam["user"]["id"], "circle_role": "family"},
        headers=pat_headers,
    )
    assert link_fam.status_code in (200, 201), link_fam.text

    fam_try = client.post(f"/api/care-circles/{circle_id}/share-link", json={"ttl_hours": 24}, headers=fam_headers)
    assert fam_try.status_code == 403

    # Patient generates expiring 24h QR share link
    created = client.post(
        f"/api/care-circles/{circle_id}/share-link",
        json={"ttl_hours": 24, "purpose": "Mumbai Consult"},
        headers=pat_headers,
    )
    assert created.status_code == 201, created.text
    data = created.json()
    assert data["active"] is True
    assert data["token"]
    assert data["ttl_seconds"] > 80000
    token = data["token"]

    # Status check reflects active TTL
    status_res = client.get(f"/api/care-circles/{circle_id}/share-link", headers=pat_headers)
    assert status_res.status_code == 200
    assert status_res.json()["token"] == token

    # Default OFF consent withholds diagnosis & reports from unauthenticated QR link
    brief_default = client.get(f"/api/share/{token}?lang=hi")
    assert brief_default.status_code == 200, brief_default.text
    assert brief_default.json()["diagnosis_withheld_by_consent"] is True
    assert brief_default.json()["localization"] is None

    # Patient opts in to share diagnosis and reports -> visiting doctor reads full bilingual brief (Hindi)
    assert client.patch(
        f"/api/care-circles/{circle_id}/consent",
        json={"caregiver_diagnosis": True, "caregiver_reports": True},
        headers=pat_headers,
    ).status_code == 200

    # Unauthenticated visiting doctor reads bilingual brief (Hindi)
    brief_hi = client.get(f"/api/share/{token}?lang=hi")
    assert brief_hi.status_code == 200, brief_hi.text
    body = brief_hi.json()
    assert body["patient_name"] == "QR Patient"
    assert "Sulfa" in body["allergies"]
    assert body["localization"]["baseline_cm"] == 4.2
    assert body["localization"]["current_cm"] == 2.8
    assert body["labels"]["diagnosis"]
    assert len(body["recent_reports"]) == 1
    assert body["recent_reports"][0]["summary"]

    # Immediate revocation deletes token so subsequent scan returns 404
    revoked = client.delete(f"/api/care-circles/{circle_id}/share-link", headers=pat_headers)
    assert revoked.status_code == 200
    assert revoked.json()["active"] is False

    after_revoke = client.get(f"/api/share/{token}")
    assert after_revoke.status_code == 404


def test_health_reports_redis_status(client: TestClient):
    res = client.get("/api/health")
    assert res.status_code == 200
    payload = res.json()
    assert payload["mongodb"] == "connected"
    assert payload["redis"] in ("connected", "fallback")
