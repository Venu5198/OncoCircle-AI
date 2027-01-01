"""Regression tests for F-2: Exclude family from clinical alerts and prevent QR share leaks."""

from fastapi.testclient import TestClient

from backend.tests.helpers import assign_admin_to_circle, auth_headers, issue_staff_invite, register_user


def _reg_role(client: TestClient, username: str, display_name: str, role: str) -> dict:
    payload = {"username": username, "display_name": display_name, "password": "Password123!", "role": role}
    if role in ("clinician", "hospital_admin"):
        payload["invite_code"] = issue_staff_invite(client, role)
    res = client.post("/api/auth/register", json=payload)
    assert res.status_code == 201, res.text
    return res.json()


def test_family_excluded_from_alert_list_ack_and_resolve(client: TestClient) -> None:
    """Family accounts must receive zero clinical alert data and get 403 on ack/resolve."""
    pat = register_user(client, "f2_pat", "Patient F2")
    p_hdr = auth_headers(pat["access_token"])
    fam = _reg_role(client, "f2_fam", "Family Member F2", "family")
    f_hdr = auth_headers(fam["access_token"])

    cid = client.post("/api/care-circles", json={"cancer_type": "Lung Cancer"}, headers=p_hdr).json()["id"]
    assert (
        client.post(
            f"/api/care-circles/{cid}/members",
            json={"user_id": fam["user"]["id"], "circle_role": "family"},
            headers=p_hdr,
        ).status_code
        == 200
    )

    # Trigger a RED fever alert as patient
    sym = client.post(
        "/api/symptoms",
        json={"care_circle_id": cid, "temperature_c": 38.7, "pain_score": 6},
        headers=p_hdr,
    )
    assert sym.status_code == 201, sym.text
    pat_alerts = client.get("/api/triage-alerts", headers=p_hdr).json()
    assert len(pat_alerts) >= 1
    alert_id = pat_alerts[0]["id"]

    # Family must receive NO clinical alert data
    fam_alerts = client.get("/api/triage-alerts", headers=f_hdr)
    assert fam_alerts.status_code == 200
    assert fam_alerts.json() == []

    # Family must get 403 trying to acknowledge or resolve
    assert client.post(f"/api/alerts/{alert_id}/acknowledge", json={}, headers=f_hdr).status_code == 403
    assert client.post(f"/api/alerts/{alert_id}/resolve", json={"note": "ok"}, headers=f_hdr).status_code == 403


def test_share_link_redacts_held_reports_applies_consent_and_logs_anonymous_actor(client: TestClient) -> None:
    """Public QR share omits held biomarkers, respects caregiver consent, and logs anonymous visitor."""
    adm = _reg_role(client, "f2_adm", "Admin F2", "hospital_admin")
    a_hdr = auth_headers(adm["access_token"])
    pat = register_user(client, "f2_qr_pat", "Patient QR F2")
    p_hdr = auth_headers(pat["access_token"])

    cid = client.post("/api/care-circles", json={"cancer_type": "Lung Cancer"}, headers=p_hdr).json()["id"]
    assign_admin_to_circle(client, cid, adm["user"]["id"])

    # Add a medication so caregiver_meds consent redaction is verifiable
    client.post(
        f"/api/care-circles/{cid}/medications",
        json={"name": "Ondansetron", "dosage": "8 mg", "schedule_times": ["08:00"]},
        headers=p_hdr,
    )

    # Admin uploads a HELD report containing critical biomarker values
    up = client.post(
        f"/api/admin/patients/{cid}/reports",
        headers=a_hdr,
        files={"file": ("held_biopsy.txt", b"ANC: 0.4 x10^9/L\nCreatinine: 3.5 mg/dL\nRight upper lobe 4.2 cm mass", "text/plain")},
        data={"title": "Held Pathology Biopsy", "category": "pathology", "hold_for_clinician_review": "true"},
    )
    assert up.status_code == 201, up.text

    # Generate QR share link
    share = client.post(
        f"/api/care-circles/{cid}/share-link",
        json={"ttl_hours": 24, "purpose": "Visiting Consult"},
        headers=p_hdr,
    )
    assert share.status_code == 201, share.text
    token = share.json()["token"]

    # 0. With default OFF consent, share link withholds reports
    brief_default = client.get(f"/api/share/{token}")
    assert brief_default.status_code == 200, brief_default.text
    assert brief_default.json()["reports_withheld_by_consent"] is True
    assert brief_default.json()["recent_reports"] == []

    # Enable reports consent to verify held-report redaction inside share brief
    assert client.patch(
        f"/api/care-circles/{cid}/consent",
        json={"caregiver_reports": True, "caregiver_diagnosis": True},
        headers=p_hdr,
    ).status_code == 200

    # 1. Held report shows pending status ONLY — zero biomarkers or values leaked
    brief = client.get(f"/api/share/{token}")
    assert brief.status_code == 200, brief.text
    bdata = brief.json()
    assert len(bdata["recent_reports"]) == 1
    rep_item = bdata["recent_reports"][0]
    assert rep_item["summary"] == "Your doctor will explain this"
    assert "Held Pathology Biopsy" not in rep_item["title"]
    assert rep_item["flagged_markers"] == []
    assert "0.4" not in str(rep_item)
    assert "3.5" not in str(rep_item)
    # Held report localization must not leak mass dimensions either
    assert bdata["localization"] is None or bdata["localization"].get("current_cm") is None

    # 2. Audit log records anonymous visitor — NOT the patient
    logs = client.get(f"/api/care-circles/{cid}/audit-logs", headers=p_hdr).json()
    scan_logs = [entry for entry in logs if entry["action"] == "scan_qr_share_summary"]
    assert len(scan_logs) >= 1
    assert scan_logs[0]["actor_id"] != pat["user"]["id"]
    assert "anonymous" in scan_logs[0]["actor_role"].lower()
    assert scan_logs[0]["actor_name"] != pat["user"]["display_name"]

    # 3. Caregiver consent toggles restrict shared link output
    c_upd = client.patch(
        f"/api/care-circles/{cid}/consent",
        json={"caregiver_reports": False, "caregiver_meds": False},
        headers=p_hdr,
    )
    assert c_upd.status_code == 200
    brief_restricted = client.get(f"/api/share/{token}").json()
    assert brief_restricted["recent_reports"] == []
    assert brief_restricted["active_medications"] == []
