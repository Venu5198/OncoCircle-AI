"""Regression tests for F-3: remove fabricated NMC/CEA IDs, require admin-verified reg no, remove simulated oximeter."""

from pathlib import Path

from fastapi.testclient import TestClient

from backend.tests.helpers import assign_admin_to_circle, auth_headers, issue_staff_invite, register_user


def _bootstrap_admin(client: TestClient, username: str, display_name: str, password: str = "AdminPass123!") -> dict:
    from backend.app.cli import bootstrap_first_admin

    client.portal.call(bootstrap_first_admin, username, display_name, password)
    res = client.post("/api/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200, res.text
    return res.json()


def test_erx_blocks_unverified_clinician_and_removes_fake_nmc_and_cea_ids(client: TestClient) -> None:
    """e-Rx must reject unverified clinicians, reject spoofed reg numbers, and never emit fake NMC or CEA IDs."""
    adm = _bootstrap_admin(client, "adm_f3", "Admin F3")
    adm_hdr = auth_headers(adm["access_token"])

    doc_code = issue_staff_invite(client, "clinician")
    doc = client.post(
        "/api/auth/register",
        json={"username": "doc_f3", "display_name": "Dr. F3", "password": "Password123!", "role": "clinician", "invite_code": doc_code},
    ).json()
    doc_hdr = auth_headers(doc["access_token"])
    pat = register_user(client, "pat_f3", "Patient F3")
    pat_hdr = auth_headers(pat["access_token"])

    cid = client.post("/api/care-circles", json={"cancer_type": "Lung Cancer"}, headers=pat_hdr).json()["id"]
    assign_admin_to_circle(client, cid, adm["user"]["id"])
    assert client.post(
        f"/api/care-circles/{cid}/members",
        json={"user_id": doc["user"]["id"], "circle_role": "clinician"},
        headers=pat_hdr,
    ).status_code == 200

    # Unverified clinician MUST be blocked (403) even if they type a doctor_reg_no in the payload
    blocked = client.post(
        f"/api/care-circles/{cid}/prescriptions",
        headers=doc_hdr,
        json={"doctor_reg_no": "FAKE-123", "items": [{"drug_name": "Ondansetron", "strength": "8mg"}]},
    )
    assert blocked.status_code == 403, f"Unverified clinician issued e-Rx: {blocked.status_code} {blocked.text}"

    # Admin verifies clinician's registration number
    ver = client.patch(
        f"/api/admin/clinicians/{doc['user']['id']}/verify-registration",
        headers=adm_hdr,
        json={"medical_reg_number": "KMC-44210"},
    )
    assert ver.status_code == 200, ver.text

    # Mismatched doctor_reg_no override MUST be rejected (400)
    mismatch = client.post(
        f"/api/care-circles/{cid}/prescriptions",
        headers=doc_hdr,
        json={"doctor_reg_no": "SPOOF-999", "items": [{"drug_name": "Ondansetron", "strength": "8mg"}]},
    )
    assert mismatch.status_code == 400

    # Verified clinician issues e-Rx cleanly with verified number
    ok = client.post(
        f"/api/care-circles/{cid}/prescriptions",
        headers=doc_hdr,
        json={"items": [{"drug_name": "Ondansetron", "strength": "8mg"}]},
    )
    assert ok.status_code == 201, ok.text
    rx = ok.json()
    assert rx["doctor_reg_no"] == "KMC-44210"
    assert "NMC-KMC-" not in rx["doctor_reg_no"]

    # Printable HTML must NOT contain hardcoded CEA-KA-BLR-2026-0419 or NMC-VERIFIED
    html_res = client.get(f"/api/prescriptions/{rx['id']}/printable", headers=pat_hdr)
    assert html_res.status_code == 200
    assert "CEA-KA-BLR-2026-0419" not in html_res.text
    assert "NMC-VERIFIED" not in html_res.text
    assert "KMC-44210" in html_res.text


def test_simulated_ble_oximeter_removed_from_patient_hud() -> None:
    """Patient HUD JS must not display fabricated Math.random() oximeter vitals."""
    medical_js = Path("frontend/js/medical.js").read_text(encoding="utf-8")
    assert "ble-oximeter-bar" not in medical_js
    assert "ble-spike-btn" not in medical_js
    assert "Math.random()" not in medical_js
