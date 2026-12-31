"""Regression tests for F-1: Lock down staff accounts, invitations, circle access & user search."""

from datetime import timedelta

from fastapi.testclient import TestClient

from backend.app.utils import utc_now
from backend.tests.helpers import auth_headers, register_user


def _bootstrap_admin_direct(client: TestClient, username: str, display_name: str, password: str = "AdminPass123!") -> dict:
    """Create a hospital_admin via the server CLI bootstrap helper and log in."""
    from backend.app.cli import bootstrap_first_admin

    client.portal.call(bootstrap_first_admin, username, display_name, password)
    res = client.post("/api/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200, res.text
    return res.json()


def test_public_staff_registration_blocked_without_invitation(client: TestClient) -> None:
    """Registering as clinician or hospital_admin without a single-use invite must return 403."""
    for role in ("clinician", "hospital_admin"):
        res = client.post(
            "/api/auth/register",
            json={
                "username": f"rogue_{role}",
                "display_name": f"Rogue {role}",
                "password": "password123",
                "role": role,
            },
        )
        assert res.status_code == 403, f"Expected 403 for uninvited {role}, got {res.status_code}: {res.text}"

    # Invalid invitation code also returns 403
    bad_inv = client.post(
        "/api/auth/register",
        json={
            "username": "rogue_inv",
            "display_name": "Rogue Inv",
            "password": "password123",
            "role": "clinician",
            "invite_code": "INVALID-CODE-9999",
        },
    )
    assert bad_inv.status_code == 403


def test_staff_invitation_single_use_role_bound_expiry_and_revoke(client: TestClient) -> None:
    """Admin-issued staff invitations must be single-use, role-bound, expiring, and revocable."""
    from backend.app.models.staff_invitation import StaffInvitation
    from backend.app.services.auth_service import AuthService

    admin = _bootstrap_admin_direct(client, "adm_f1_cli", "Primary Admin")
    adm_hdr = auth_headers(admin["access_token"])

    # Issue a clinician invitation
    inv_res = client.post(
        "/api/admin/staff-invitations",
        json={"role": "clinician", "ttl_hours": 24, "note": "Medical Oncology"},
        headers=adm_hdr,
    )
    assert inv_res.status_code == 201, inv_res.text
    inv_data = inv_res.json()
    code = inv_data["invite_code"]
    assert code

    # Wrong role cannot redeem clinician invite
    wrong_role = client.post(
        "/api/auth/register",
        json={
            "username": "wrong_role_adm",
            "display_name": "Wrong Role",
            "password": "password123",
            "role": "hospital_admin",
            "invite_code": code,
        },
    )
    assert wrong_role.status_code == 403

    # Valid clinician redemption succeeds once
    ok = client.post(
        "/api/auth/register",
        json={
            "username": "legit_doc_f1",
            "display_name": "Dr. Legit",
            "password": "password123",
            "role": "clinician",
            "invite_code": code,
        },
    )
    assert ok.status_code == 201, ok.text
    assert ok.json()["user"]["role"] == "clinician"

    # Second use of the same invitation is blocked
    reuse = client.post(
        "/api/auth/register",
        json={
            "username": "reuse_doc_f1",
            "display_name": "Dr. Reuse",
            "password": "password123",
            "role": "clinician",
            "invite_code": code,
        },
    )
    assert reuse.status_code == 403

    # Expired invitation is blocked
    exp_res = client.post(
        "/api/admin/staff-invitations",
        json={"role": "clinician", "ttl_hours": 1},
        headers=adm_hdr,
    )
    assert exp_res.status_code == 201
    exp_code = exp_res.json()["invite_code"]

    async def _expire_it() -> None:
        rec = await StaffInvitation.find_one(StaffInvitation.code_hash == AuthService().hash_token(exp_code))
        assert rec is not None
        rec.expires_at = utc_now() - timedelta(minutes=5)
        await rec.save()

    client.portal.call(_expire_it)
    expired_try = client.post(
        "/api/auth/register",
        json={
            "username": "expired_doc_f1",
            "display_name": "Dr. Expired",
            "password": "password123",
            "role": "clinician",
            "invite_code": exp_code,
        },
    )
    assert expired_try.status_code == 403

    # Revoked clinician invitation is blocked (hospital_admin invites cannot be created via HTTP)
    blocked_adm_inv = client.post(
        "/api/admin/staff-invitations",
        json={"role": "hospital_admin", "ttl_hours": 24},
        headers=adm_hdr,
    )
    assert blocked_adm_inv.status_code == 403
    rev_res = client.post(
        "/api/admin/staff-invitations",
        json={"role": "clinician", "ttl_hours": 24},
        headers=adm_hdr,
    )
    assert rev_res.status_code == 201
    rev_id = rev_res.json()["id"]
    rev_code = rev_res.json()["invite_code"]
    assert client.delete(f"/api/admin/staff-invitations/{rev_id}", headers=adm_hdr).status_code == 200
    revoked_try = client.post(
        "/api/auth/register",
        json={
            "username": "revoked_doc_f1",
            "display_name": "Revoked Doc",
            "password": "password123",
            "role": "clinician",
            "invite_code": rev_code,
        },
    )
    assert revoked_try.status_code == 403


def test_circle_takeover_member_approval_admin_scope_and_user_search(client: TestClient) -> None:
    """Block self-join, unassigned clinician/admin/outsider access, and unassigned patient user search."""
    admin1 = _bootstrap_admin_direct(client, "adm1_f1", "Admin One")
    a1_hdr = auth_headers(admin1["access_token"])

    # Second admin created via server CLI bootstrap; clinician created via Admin 1 HTTP invite
    admin2 = _bootstrap_admin_direct(client, "adm2_f1", "Admin Two")
    a2_hdr = auth_headers(admin2["access_token"])

    doc1_inv = client.post("/api/admin/staff-invitations", json={"role": "clinician"}, headers=a1_hdr).json()["invite_code"]
    doc1 = client.post(
        "/api/auth/register",
        json={"username": "doc1_f1", "display_name": "Dr. One", "password": "password123", "role": "clinician", "invite_code": doc1_inv},
    ).json()
    d1_hdr = auth_headers(doc1["access_token"])

    doc2_inv = client.post("/api/admin/staff-invitations", json={"role": "clinician"}, headers=a1_hdr).json()["invite_code"]
    doc2 = client.post(
        "/api/auth/register",
        json={"username": "doc2_f1", "display_name": "Dr. Two", "password": "password123", "role": "clinician", "invite_code": doc2_inv},
    ).json()
    d2_hdr = auth_headers(doc2["access_token"])

    # Patient A self-registers (public patient registration remains allowed)
    pat_a = register_user(client, "pat_a_f1", "Patient A")
    pa_hdr = auth_headers(pat_a["access_token"])
    cid_a = client.post("/api/care-circles", json={"cancer_type": "Lung Cancer"}, headers=pa_hdr).json()["id"]

    # Outsider clinician CANNOT add themselves via create_or_update_circle
    hijack_doc = client.post(
        "/api/care-circles",
        json={"patient_id": pat_a["user"]["id"], "stage": "Hijacked"},
        headers=d1_hdr,
    )
    assert hijack_doc.status_code == 403

    # Outsider caregiver CANNOT add themselves via create_or_update_circle
    rogue_cg = client.post(
        "/api/auth/register",
        json={"username": "cg_rogue_f1", "display_name": "Rogue CG", "password": "password123", "role": "caregiver"},
    ).json()
    rcg_hdr = auth_headers(rogue_cg["access_token"])
    hijack_cg = client.post(
        "/api/care-circles",
        json={"patient_id": pat_a["user"]["id"], "stage": "Hijacked"},
        headers=rcg_hdr,
    )
    assert hijack_cg.status_code == 403

    # Outsider gets 403 on symptoms, reports, and membership
    assert client.get(f"/api/care-circles/{cid_a}/symptoms", headers=d1_hdr).status_code == 403
    assert client.get(f"/api/care-circles/{cid_a}/reports", headers=d1_hdr).status_code == 403
    assert client.post(
        f"/api/care-circles/{cid_a}/members",
        json={"user_id": doc1["user"]["id"], "circle_role": "clinician"},
        headers=d1_hdr,
    ).status_code == 403

    # User search must NOT expose unassigned patient to clinician, admin, or rogue caregiver
    assert all(u["id"] != pat_a["user"]["id"] for u in client.get("/api/users?q=pat_a_f1", headers=d1_hdr).json())
    assert all(u["id"] != pat_a["user"]["id"] for u in client.get("/api/users?q=pat_a_f1", headers=a2_hdr).json())
    assert all(u["id"] != pat_a["user"]["id"] for u in client.get("/api/users?q=pat_a_f1", headers=rcg_hdr).json())

    # Admin 1 creates Patient B (Admin 1 is assigned, Admin 2 is NOT)
    pat_b = client.post(
        "/api/admin/patients",
        json={"username": "pat_b_f1", "display_name": "Patient B", "cancer_type": "Breast Cancer", "clinician_id": doc1["user"]["id"]},
        headers=a1_hdr,
    ).json()
    cid_b = pat_b["care_circle_id"]

    # Assigned Admin 1 can view Patient B; unassigned Admin 2 gets 403 and does not see Patient B in overview
    assert client.get(f"/api/admin/patients/{cid_b}/reports", headers=a1_hdr).status_code == 200
    assert client.get(f"/api/admin/patients/{cid_b}/reports", headers=a2_hdr).status_code == 403
    ov2 = client.get("/api/admin/overview", headers=a2_hdr).json()
    assert all(p["care_circle_id"] != cid_b for p in ov2["patients"])

    # Assigned Clinician (doc1) can read Patient B symptoms/reports, BUT cannot add arbitrary member (doc2) without patient approval or assigned admin
    assert client.get(f"/api/care-circles/{cid_b}/symptoms", headers=d1_hdr).status_code == 200
    assert client.get(f"/api/care-circles/{cid_b}/reports", headers=d1_hdr).status_code == 200
    assert client.post(
        f"/api/care-circles/{cid_b}/members",
        json={"user_id": doc2["user"]["id"], "circle_role": "clinician"},
        headers=d1_hdr,
    ).status_code == 403

    # Assigned clinician CAN find assigned Patient B in user search; unassigned doc2 cannot
    assert any(u["id"] == pat_b["patient_id"] for u in client.get("/api/users?q=pat_b_f1", headers=d1_hdr).json())
    assert all(u["id"] != pat_b["patient_id"] for u in client.get("/api/users?q=pat_b_f1", headers=d2_hdr).json())

    # Patient A explicitly approves doc1 -> doc1 keeps access as clinician
    assert client.post(
        f"/api/care-circles/{cid_a}/members",
        json={"user_id": doc1["user"]["id"], "circle_role": "clinician"},
        headers=pa_hdr,
    ).status_code == 200
    assert client.get(f"/api/care-circles/{cid_a}/symptoms", headers=d1_hdr).status_code == 200
