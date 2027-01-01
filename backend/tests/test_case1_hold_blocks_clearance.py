"""TDD tests for Case 1: server MUST refuse clearance (409) for any hold reason and revert cleared cycles on new bad results."""

import io
from datetime import timedelta
from pathlib import Path

from beanie import PydanticObjectId
from fastapi.testclient import TestClient

from backend.app.models.medical.treatment_cycle import TreatmentCycle
from backend.app.utils import utc_now
from backend.tests.helpers import auth_headers, issue_staff_invite, register_user


def _reg_clinician(client: TestClient, username: str, display_name: str) -> dict:
    res = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "display_name": display_name,
            "password": "Password123!",
            "role": "clinician",
            "invite_code": issue_staff_invite(client, "clinician"),
        },
    )
    assert res.status_code == 201, res.text
    return res.json()


def _setup_patient(client: TestClient, prefix: str):
    pat = register_user(client, f"pat_c1_{prefix}", f"Pat {prefix}")
    doc = _reg_clinician(client, f"doc_c1_{prefix}", f"Dr. {prefix}")
    p_hdr = auth_headers(pat["access_token"])
    d_hdr = auth_headers(doc["access_token"])
    cid = client.post("/api/care-circles", json={"cancer_type": "Colorectal Cancer"}, headers=p_hdr).json()["id"]
    assert client.post(
        f"/api/care-circles/{cid}/members",
        json={"user_id": doc["user"]["id"], "circle_role": "clinician"},
        headers=p_hdr,
    ).status_code == 200
    cyc = client.post(
        f"/api/care-circles/{cid}/cycles",
        json={"modality": "chemotherapy", "regimen_name": "FOLFOX-6", "cycle_number": 2, "total_cycles": 6},
        headers=d_hdr,
    )
    assert cyc.status_code == 201, cyc.text
    return pat, doc, p_hdr, d_hdr, cid, cyc.json()["id"]


def _upload_clean_labs(client: TestClient, cid: str, d_hdr: dict, *, hours_ago: int = 2) -> None:
    res = client.post(
        f"/api/care-circles/{cid}/reports",
        data={
            "title": f"Clean CBC ({hours_ago}h ago)",
            "category": "cbc",
            "report_date": (utc_now() - timedelta(hours=hours_ago)).isoformat(),
        },
        files={
            "file": (
                "clean.txt",
                io.BytesIO(b"ANC: 2.5 x10^9/L\nPlatelet Count: 220000 /cumm\nCreatinine: 0.9 mg/dL\n"),
                "text/plain",
            )
        },
        headers=d_hdr,
    )
    assert res.status_code == 201, res.text


def test_clear_blocked_409_on_low_platelets_20k_and_low_anc(client: TestClient) -> None:
    _p, _d, _p_hdr, d_hdr, cid, cyc_id = _setup_patient(client, "plt")
    assert client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Low Platelets 20k", "category": "cbc"},
        files={
            "file": (
                "plt20k.txt",
                io.BytesIO(b"ANC: 2.5 x10^9/L\nPlatelet Count: 20000 /cumm\nCreatinine: 0.9 mg/dL\n"),
                "text/plain",
            )
        },
        headers=d_hdr,
    ).status_code == 201

    r = client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={"note": "Trying override"}, headers=d_hdr)
    assert r.status_code == 409, f"Expected 409 for Platelets 20k, got {r.status_code}: {r.text}"
    assert "platelet" in r.json()["detail"].lower()
    ws = client.get(f"/api/clinician/patients/{cid}/workspace", headers=d_hdr).json()
    assert ws["clearance"]["clearance_status"] == "pending"
    assert ws["clearance"]["advisory_status"] == "Hold Recommended"

    # Low ANC (< 1.5)
    _p2, _d2, _p_hdr2, d_hdr2, cid2, cyc_id2 = _setup_patient(client, "anc")
    assert client.post(
        f"/api/care-circles/{cid2}/reports",
        data={"title": "Low ANC", "category": "cbc"},
        files={
            "file": (
                "lowanc.txt",
                io.BytesIO(b"ANC: 0.9 x10^9/L\nPlatelet Count: 220000 /cumm\nCreatinine: 0.9 mg/dL\n"),
                "text/plain",
            )
        },
        headers=d_hdr2,
    ).status_code == 201
    r2 = client.post(f"/api/clinician/cycles/{cyc_id2}/clear", json={"note": "Trying override"}, headers=d_hdr2)
    assert r2.status_code == 409, f"Expected 409 for low ANC, got {r2.status_code}: {r2.text}"
    assert "anc" in r2.json()["detail"].lower()


def test_clear_blocked_409_on_grade_3_symptom_fever_and_active_red_alert(client: TestClient) -> None:
    # 1. Grade 3+ symptom (diarrhea G3 via stools_per_day=8, no fever)
    _p, _d, p_hdr, d_hdr, cid, cyc_id = _setup_patient(client, "g3")
    _upload_clean_labs(client, cid, d_hdr)
    sym = client.post(
        "/api/symptoms",
        json={"care_circle_id": cid, "temperature_c": 36.8, "pain_score": 2, "stools_per_day": 8},
        headers=p_hdr,
    )
    assert sym.status_code == 201, sym.text
    assert sym.json()["ctcae_grades"]["diarrhea"] >= 3
    r_g3 = client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={}, headers=d_hdr)
    assert r_g3.status_code == 409, f"Expected 409 for G3+ symptom, got {r_g3.status_code}: {r_g3.text}"
    assert "ctcae" in r_g3.json()["detail"].lower() or "grade" in r_g3.json()["detail"].lower()

    # 2. Active RED SOS alert (clean labs, no symptoms) -> blocked 409; once resolved -> allowed 200
    _p2, _d2, p_hdr2, d_hdr2, cid2, cyc_id2 = _setup_patient(client, "red")
    _upload_clean_labs(client, cid2, d_hdr2)
    sos = client.post(
        "/api/sos",
        json={"care_circle_id": cid2, "reason": "Severe chest tightness"},
        headers=p_hdr2,
    )
    assert sos.status_code == 201, sos.text
    r_red = client.post(f"/api/clinician/cycles/{cyc_id2}/clear", json={}, headers=d_hdr2)
    assert r_red.status_code == 409, f"Expected 409 for active RED alert, got {r_red.status_code}: {r_red.text}"
    assert "red" in r_red.json()["detail"].lower()

    assert client.post(
        f"/api/alerts/{sos.json()['id']}/resolve",
        json={"resolution_note": "Evaluated in clinic"},
        headers=d_hdr2,
    ).status_code == 200
    assert client.post(f"/api/clinician/cycles/{cyc_id2}/clear", json={"note": "Alert resolved"}, headers=d_hdr2).status_code == 200

    # 3. Fever >= 38.0 within 48h (even after alert resolved) -> still blocked 409
    _p3, _d3, p_hdr3, d_hdr3, cid3, cyc_id3 = _setup_patient(client, "fev")
    _upload_clean_labs(client, cid3, d_hdr3)
    fev = client.post(
        "/api/symptoms",
        json={"care_circle_id": cid3, "temperature_c": 38.4, "pain_score": 1},
        headers=p_hdr3,
    )
    assert fev.status_code == 201
    for al in client.get("/api/triage-alerts?only_open=true", headers=d_hdr3).json():
        client.post(f"/api/alerts/{al['id']}/resolve", json={"resolution_note": "Seen"}, headers=d_hdr3)
    r_fev = client.post(f"/api/clinician/cycles/{cyc_id3}/clear", json={}, headers=d_hdr3)
    assert r_fev.status_code == 409, f"Expected 409 for 48h fever, got {r_fev.status_code}: {r_fev.text}"
    assert "fever" in r_fev.json()["detail"].lower()


def test_previously_cleared_cycle_reverts_on_new_bad_results(client: TestClient) -> None:
    def _clear_fresh(prefix: str):
        _p, _d, p_hdr, d_hdr, cid, cyc_id = _setup_patient(client, prefix)
        _upload_clean_labs(client, cid, d_hdr, hours_ago=4)
        ok = client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={"note": "Baseline cleared"}, headers=d_hdr)
        assert ok.status_code == 200, ok.text
        assert ok.json()["clearance_status"] == "cleared"
        return p_hdr, d_hdr, cid, cyc_id

    async def _db_status(cyc_id: str) -> str:
        c = await TreatmentCycle.get(PydanticObjectId(cyc_id))
        assert c is not None
        return c.clearance_status

    # A. New low platelets (20k /cumm) arrives after clearing
    _ph, dh, cid, cyc_id = _clear_fresh("revplt")
    client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Repeat CBC 20k", "category": "cbc"},
        files={"file": ("r.txt", io.BytesIO(b"ANC: 2.4 x10^9/L\nPlatelet Count: 20000 /cumm\nCreatinine: 0.9 mg/dL\n"), "text/plain")},
        headers=dh,
    )
    assert client.portal.call(_db_status, cyc_id) == "pending"
    ws = client.get(f"/api/clinician/patients/{cid}/workspace", headers=dh).json()
    assert ws["clearance"]["clearance_status"] == "pending"
    assert ws["clearance"]["cleared_by_name"] is None
    assert client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={}, headers=dh).status_code == 409

    # B. New unreadable / clotted CBC arrives after clearing
    _ph2, dh2, cid2, cyc_id2 = _clear_fresh("revclot")
    client.post(
        f"/api/care-circles/{cid2}/reports",
        data={"title": "Clotted Repeat CBC", "category": "cbc"},
        files={"file": ("c.txt", io.BytesIO(b"Platelet Count: clotted\n"), "text/plain")},
        headers=dh2,
    )
    assert client.portal.call(_db_status, cyc_id2) == "pending"
    ws2 = client.get(f"/api/clinician/patients/{cid2}/workspace", headers=dh2).json()
    assert ws2["clearance"]["clearance_status"] == "pending"
    assert ws2["clearance"]["cleared_by_name"] is None

    # C. New RED SOS arrives after clearing
    ph3, dh3, cid3, cyc_id3 = _clear_fresh("revsos")
    client.post("/api/sos", json={"care_circle_id": cid3, "reason": "Fainted at home"}, headers=ph3)
    assert client.portal.call(_db_status, cyc_id3) == "pending"
    ws3 = client.get(f"/api/clinician/patients/{cid3}/workspace", headers=dh3).json()
    assert ws3["clearance"]["clearance_status"] == "pending"
    assert ws3["clearance"]["cleared_by_name"] is None

    # D. New Grade 3+ symptom (no fever) arrives after clearing
    ph4, dh4, cid4, cyc_id4 = _clear_fresh("revg3")
    client.post(
        "/api/symptoms",
        json={"care_circle_id": cid4, "temperature_c": 36.7, "pain_score": 1, "stools_per_day": 8},
        headers=ph4,
    )
    assert client.portal.call(_db_status, cyc_id4) == "pending"
    ws4 = client.get(f"/api/clinician/patients/{cid4}/workspace", headers=dh4).json()
    assert ws4["clearance"]["clearance_status"] == "pending"
    assert ws4["clearance"]["cleared_by_name"] is None


def test_frontend_disables_sign_off_button_when_hold_recommended() -> None:
    js = Path("frontend/js/clinician.js").read_text(encoding="utf-8")
    assert 'clr.advisory_status === "Hold Recommended"' in js
    assert "disabled" in js and "clin-clear-cycle-btn" in js
