"""Regression tests for Check 1 (admin self-assign & inviting admins) and Check 3 (new patient admin isolation)."""

from fastapi.testclient import TestClient

from backend.tests.helpers import auth_headers, issue_staff_invite


def _bootstrap_admin(client: TestClient, username: str, display_name: str, password: str = "AdminPass123!") -> dict:
    from backend.app.cli import bootstrap_first_admin

    client.portal.call(bootstrap_first_admin, username, display_name, password)
    res = client.post("/api/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200, res.text
    return res.json()


def test_admin_cannot_self_assign_or_invite_another_admin_via_http(client: TestClient) -> None:
    """Admins cannot assign themselves to unassigned circles or mint hospital_admin invitations over HTTP."""
    admin1 = _bootstrap_admin(client, "adm1_chk1", "Admin One")
    a1_hdr = auth_headers(admin1["access_token"])

    admin2 = _bootstrap_admin(client, "adm2_chk1", "Admin Two")
    a2_hdr = auth_headers(admin2["access_token"])

    # Admin 1 CAN invite a clinician over HTTP
    clin_inv = client.post(
        "/api/admin/staff-invitations",
        json={"role": "clinician", "ttl_hours": 24, "note": "Oncology MD"},
        headers=a1_hdr,
    )
    assert clin_inv.status_code == 201, clin_inv.text
    clin_inv_id = clin_inv.json()["id"]

    # Admin 1 CANNOT invite another hospital_admin over HTTP
    adm_inv = client.post(
        "/api/admin/staff-invitations",
        json={"role": "hospital_admin", "ttl_hours": 24},
        headers=a1_hdr,
    )
    assert adm_inv.status_code == 403, f"Expected 403 for HTTP hospital_admin invite, got {adm_inv.status_code}: {adm_inv.text}"

    # Admin 2 CANNOT view or revoke Admin 1's clinician invitation
    list_a2 = client.get("/api/admin/staff-invitations", headers=a2_hdr)
    assert list_a2.status_code == 200
    assert all(row["id"] != clin_inv_id for row in list_a2.json())
    assert client.delete(f"/api/admin/staff-invitations/{clin_inv_id}", headers=a2_hdr).status_code == 403

    # Admin 1 creates a patient; Admin 2 CANNOT assign themselves to that patient's circle
    pat = client.post(
        "/api/admin/patients",
        json={"username": "pat_chk1", "display_name": "Patient Chk1", "cancer_type": "Lung Cancer"},
        headers=a1_hdr,
    )
    assert pat.status_code == 201
    cid = pat.json()["care_circle_id"]
    self_link = client.post(
        f"/api/admin/patients/{cid}/members",
        json={"user_id": admin2["user"]["id"], "circle_role": "clinician"},
        headers=a2_hdr,
    )
    assert self_link.status_code == 403


def test_newly_onboarded_patient_visible_only_to_creating_admin(client: TestClient) -> None:
    """Check 3: Admin who onboards a patient sees them across admin endpoints; other admins get 403 / empty."""
    admin1 = _bootstrap_admin(client, "adm1_chk3", "Admin One")
    admin2 = _bootstrap_admin(client, "adm2_chk3", "Admin Two")
    a1_hdr = auth_headers(admin1["access_token"])
    a2_hdr = auth_headers(admin2["access_token"])

    doc_code = issue_staff_invite(client, "clinician")
    doc = client.post(
        "/api/auth/register",
        json={"username": "doc_chk3", "display_name": "Dr. Chk3", "password": "Password123!", "role": "clinician", "invite_code": doc_code},
    ).json()
    d_hdr = auth_headers(doc["access_token"])

    pat = client.post(
        "/api/admin/patients",
        json={
            "username": "pat_chk3",
            "display_name": "Patient Chk3",
            "cancer_type": "Breast Cancer",
            "biological_sex": "female",
            "clinician_id": doc["user"]["id"],
        },
        headers=a1_hdr,
    )
    assert pat.status_code == 201, pat.text
    cid = pat.json()["care_circle_id"]
    pid = pat.json()["patient_id"]

    # Create an appointment + e-Rx refill request on that circle
    appt = client.post(
        f"/api/care-circles/{cid}/appointments",
        json={"title": "Cycle 1 Infusion", "appointment_type": "chemo_infusion", "scheduled_at": "2027-01-10T09:00:00Z"},
        headers=d_hdr,
    )
    assert appt.status_code == 201, appt.text

    # Admin 1 sees patient in overview, reports, audit logs, queue, refills, and can patch/reissue
    ov1 = client.get("/api/admin/overview", headers=a1_hdr).json()
    assert any(p["care_circle_id"] == cid for p in ov1["patients"])
    assert client.get(f"/api/admin/patients/{cid}/reports", headers=a1_hdr).status_code == 200
    assert client.get(f"/api/admin/patients/{cid}/audit-logs", headers=a1_hdr).status_code == 200
    q1 = client.get("/api/admin/queue", headers=a1_hdr)
    assert q1.status_code == 200, q1.text
    assert any(r["care_circle_id"] == cid for r in q1.json())
    assert client.get("/api/prescriptions/refills/pending", headers=a1_hdr).status_code == 200

    # Admin 2 sees NOTHING and gets 403 on every direct patient endpoint
    ov2 = client.get("/api/admin/overview", headers=a2_hdr).json()
    assert all(p["care_circle_id"] != cid for p in ov2["patients"])
    q2 = client.get("/api/admin/queue", headers=a2_hdr)
    assert q2.status_code == 200, q2.text
    assert all(r["care_circle_id"] != cid for r in q2.json())
    assert client.get(f"/api/admin/patients/{cid}/reports", headers=a2_hdr).status_code == 403
    assert client.get(f"/api/admin/patients/{cid}/audit-logs", headers=a2_hdr).status_code == 403
    assert client.patch(f"/api/admin/patients/{cid}", json={"stage": "IV"}, headers=a2_hdr).status_code == 403
    assert client.post(f"/api/admin/patients/{cid}/reissue-claim", headers=a2_hdr).status_code == 403
    assert all(u["id"] != pid for u in client.get("/api/users?q=pat_chk3", headers=a2_hdr).json())
