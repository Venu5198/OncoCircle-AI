"""Shared test helper functions for registering users, staff invites, and circle setup."""

from fastapi.testclient import TestClient


def register_user(client: TestClient, username: str, display_name: str, password: str = "secret123") -> dict:
    res = client.post(
        "/api/auth/register",
        json={"username": username, "display_name": display_name, "password": password},
    )
    assert res.status_code == 201, res.text
    return res.json()


def issue_staff_invite(client: TestClient, role: str, *, intended_username: str | None = None) -> str:
    """Create a real single-use StaffInvitation in the test DB and return its plaintext code."""
    from backend.app.cli import create_staff_invitation

    async def _issue() -> str:
        _inv, code = await create_staff_invitation(
            role,
            intended_username=intended_username,
            ttl_hours=24,
        )
        return code

    return client.portal.call(_issue)


def assign_admin_to_circle(client: TestClient, circle_id: str, admin_user_id: str) -> None:
    """Assign an existing hospital_admin to a test CareCircle in MongoDB."""
    from beanie import PydanticObjectId
    from backend.app.models.medical.care_circle import CareCircle

    async def _assign() -> None:
        c = await CareCircle.get(PydanticObjectId(circle_id))
        assert c is not None
        aid = PydanticObjectId(admin_user_id)
        if aid not in c.assigned_admin_ids:
            c.assigned_admin_ids.append(aid)
            await c.save()

    client.portal.call(_assign)


def verify_clinician_registration(client: TestClient, clinician_user_id: str, reg_number: str) -> None:
    """Mark a test clinician's medical registration number as admin-verified."""
    from beanie import PydanticObjectId
    from backend.app.models.user import User
    from backend.app.utils import utc_now

    async def _verify() -> None:
        u = await User.get(PydanticObjectId(clinician_user_id))
        assert u is not None
        u.medical_reg_number = reg_number.strip().upper()
        u.medical_reg_verified_at = utc_now()
        await u.save()

    client.portal.call(_verify)


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
