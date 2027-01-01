"""TDD tests for Req 2: block pre-chemo clearance on old labs using configurable per-lab max age setting."""

import io
from datetime import timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.config import Settings, get_settings
from backend.tests.helpers import auth_headers, issue_staff_invite, register_user


def _reg_clinician(client: TestClient, username: str, display_name: str) -> dict:
    payload = {
        "username": username,
        "display_name": display_name,
        "password": "Password123!",
        "role": "clinician",
        "invite_code": issue_staff_invite(client, "clinician"),
    }
    res = client.post("/api/auth/register", json=payload)
    assert res.status_code == 201, res.text
    return res.json()


def _setup_circle(client: TestClient, prefix: str):
    pat = register_user(client, f"pat_age_{prefix}", f"Pat Age {prefix}")
    doc = _reg_clinician(client, f"doc_age_{prefix}", f"Dr. Age {prefix}")
    p_hdr = auth_headers(pat["access_token"])
    d_hdr = auth_headers(doc["access_token"])
    cid = client.post("/api/care-circles", json={"cancer_type": "Colon Cancer"}, headers=p_hdr).json()["id"]
    assert client.post(
        f"/api/care-circles/{cid}/members",
        json={"user_id": doc["user"]["id"], "circle_role": "clinician"},
        headers=p_hdr,
    ).status_code == 200
    cyc = client.post(
        f"/api/care-circles/{cid}/cycles",
        json={"modality": "chemotherapy", "regimen_name": "FOLFOX", "cycle_number": 1, "total_cycles": 6},
        headers=d_hdr,
    )
    assert cyc.status_code == 201, cyc.text
    return p_hdr, d_hdr, cid, cyc.json()["id"]


def test_lab_max_age_hours_setting_has_strict_default_and_pending_marker() -> None:
    s = Settings(_env_file=None)
    assert hasattr(s, "lab_max_age_hours")
    assert 1 <= s.lab_max_age_hours <= 72, f"Expected strict default <=72h, got {s.lab_max_age_hours}"
    config_src = Path("backend/app/config.py").read_text(encoding="utf-8")
    assert "PENDING ONCOLOGIST APPROVAL" in config_src
    assert "lab_max_age_hours" in config_src


def test_clearance_blocked_when_creatinine_is_stale_even_if_cbc_is_fresh(client: TestClient) -> None:
    _p_hdr, d_hdr, cid, cyc_id = _setup_circle(client, "crstale")
    old_date = (utc_now_minus(days=5)).isoformat()
    fresh_date = (utc_now_minus(hours=2)).isoformat()

    assert client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Old Complete Panel", "category": "cmp", "report_date": old_date},
        files={
            "file": (
                "old.txt",
                io.BytesIO(b"ANC: 2.5 x10^9/L\nPlatelets: 220 x10^9/L\nCreatinine: 0.9 mg/dL\n"),
                "text/plain",
            )
        },
        headers=d_hdr,
    ).status_code == 201

    assert client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Fresh CBC Only", "category": "cbc", "report_date": fresh_date},
        files={"file": ("cbc.txt", io.BytesIO(b"ANC: 2.4 x10^9/L\nPlatelets: 215 x10^9/L\n"), "text/plain")},
        headers=d_hdr,
    ).status_code == 201

    ws = client.get(f"/api/clinician/patients/{cid}/workspace", headers=d_hdr).json()
    assert ws["clearance"]["advisory_status"] == "Hold Recommended"
    reasons = " | ".join(ws["clearance"]["advisory_reasons"])
    assert "Creatinine" in reasons and "PENDING ONCOLOGIST APPROVAL" in reasons
    assert client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={}, headers=d_hdr).status_code == 409


def test_clearance_blocked_when_anc_and_platelets_stale_even_if_creatinine_fresh(client: TestClient) -> None:
    _p_hdr, d_hdr, cid, cyc_id = _setup_circle(client, "cbcstale")
    old_date = (utc_now_minus(days=6)).isoformat()
    fresh_date = (utc_now_minus(hours=1)).isoformat()

    assert client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Old Baseline", "category": "cbc", "report_date": old_date},
        files={
            "file": (
                "old.txt",
                io.BytesIO(b"ANC: 2.8 x10^9/L\nPlatelets: 240 x10^9/L\nCreatinine: 0.9 mg/dL\n"),
                "text/plain",
            )
        },
        headers=d_hdr,
    ).status_code == 201

    assert client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Fresh Renal Only", "category": "cmp", "report_date": fresh_date},
        files={"file": ("cmp.txt", io.BytesIO(b"Creatinine: 0.9 mg/dL\n"), "text/plain")},
        headers=d_hdr,
    ).status_code == 201

    ws = client.get(f"/api/clinician/patients/{cid}/workspace", headers=d_hdr).json()
    reasons = " | ".join(ws["clearance"]["advisory_reasons"])
    assert "ANC" in reasons and "Platelets" in reasons
    assert client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={}, headers=d_hdr).status_code == 409


def test_clearance_respects_configured_lab_max_age_hours(client: TestClient, monkeypatch) -> None:
    _p_hdr, d_hdr, cid, cyc_id = _setup_circle(client, "cfg")
    report_30h_ago = (utc_now_minus(hours=30)).isoformat()

    assert client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "30h Old Complete Panel", "category": "cbc", "report_date": report_30h_ago},
        files={
            "file": (
                "panel.txt",
                io.BytesIO(b"ANC: 2.6 x10^9/L\nPlatelets: 230 x10^9/L\nCreatinine: 0.9 mg/dL\n"),
                "text/plain",
            )
        },
        headers=d_hdr,
    ).status_code == 201

    try:
        monkeypatch.setenv("LAB_MAX_AGE_HOURS", "24")
        get_settings.cache_clear()
        assert client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={}, headers=d_hdr).status_code == 409

        monkeypatch.setenv("LAB_MAX_AGE_HOURS", "48")
        get_settings.cache_clear()
        ok = client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={"note": "Within 48h"}, headers=d_hdr)
        assert ok.status_code == 200, ok.text
        assert ok.json()["clearance_status"] == "cleared"
    finally:
        monkeypatch.delenv("LAB_MAX_AGE_HOURS", raising=False)
        get_settings.cache_clear()


def utc_now_minus(*, days: int = 0, hours: int = 0):
    from backend.app.utils import utc_now

    return utc_now() - timedelta(days=days, hours=hours)
