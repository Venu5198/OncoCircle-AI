"""Tests for role-dedicated HTTP/WebSocket port isolation and enforcement (8001-8005)."""

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.app.config import PORT_BY_ROLE, ROLE_PORT_MAP
from backend.tests.helpers import auth_headers, issue_staff_invite


def test_portal_info_shared_and_locked_ports(client: TestClient) -> None:
    shared = client.get("/api/auth/portal-info", headers={"Host": "localhost:8000"})
    assert shared.status_code == 200
    sdata = shared.json()
    assert sdata["is_locked"] is False
    assert sdata["portal_role"] is None
    assert {int(p): r for r, p in sdata["role_ports"].items()} == ROLE_PORT_MAP

    for port, expected_role in ROLE_PORT_MAP.items():
        res = client.get("/api/auth/portal-info", headers={"Host": f"localhost:{port}"})
        assert res.status_code == 200
        data = res.json()
        assert data["is_locked"] is True
        assert data["portal_role"] == expected_role
        assert data["portal_port"] == port


def test_strict_role_lock_on_register_login_claim_and_me(client: TestClient) -> None:
    # Cannot register a patient on the Clinician port (8004)
    bad_reg = client.post(
        "/api/auth/register",
        headers={"Host": "localhost:8004"},
        json={
            "username": "pat_wrong_port",
            "display_name": "Wrong Port Patient",
            "password": "password123",
            "role": "patient",
        },
    )
    assert bad_reg.status_code == 403
    assert bad_reg.headers.get("X-Required-Port") == "8001"

    # Cannot claim a patient account on a non-patient port (8004)
    bad_claim = client.post(
        "/api/auth/claim",
        headers={"Host": "localhost:8004"},
        json={
            "username": "someone",
            "claim_code": "123456",
            "new_password": "password123",
        },
    )
    assert bad_claim.status_code == 403
    assert bad_claim.headers.get("X-Required-Port") == "8001"

    # Register patient on Patient port (8001)
    pat_reg = client.post(
        "/api/auth/register",
        headers={"Host": "localhost:8001"},
        json={
            "username": "pat_8001",
            "display_name": "Patient 8001",
            "password": "password123",
            "role": "patient",
        },
    )
    assert pat_reg.status_code == 201
    pat_token = pat_reg.json()["access_token"]

    # Patient login rejected on Clinician port (8004)
    bad_login = client.post(
        "/api/auth/login",
        headers={"Host": "localhost:8004"},
        json={"username": "pat_8001", "password": "password123"},
    )
    assert bad_login.status_code == 403
    assert bad_login.headers.get("X-Required-Port") == "8001"

    # Patient Bearer token rejected on Clinician port (8004)
    bad_me = client.get(
        "/api/auth/me",
        headers={"Host": "localhost:8004", **auth_headers(pat_token)},
    )
    assert bad_me.status_code == 403
    assert bad_me.headers.get("X-Required-Port") == "8001"

    # Register every role on its own dedicated port
    for role, username in [
        ("caregiver", "cg_8002"),
        ("family", "fam_8003"),
        ("clinician", "doc_8004"),
        ("hospital_admin", "adm_8005"),
    ]:
        port = PORT_BY_ROLE[role]
        payload = {
            "username": username,
            "display_name": f"User {role}",
            "password": "password123",
            "role": role,
        }
        if role in ("clinician", "hospital_admin"):
            payload["invite_code"] = issue_staff_invite(client, role)
        res = client.post(
            "/api/auth/register",
            headers={"Host": f"localhost:{port}"},
            json=payload,
        )
        assert res.status_code == 201, res.text
        assert res.json()["user"]["role"] == role


def test_cookie_isolation_across_ports(client: TestClient) -> None:
    pat_reg = client.post(
        "/api/auth/register",
        headers={"Host": "localhost:8001"},
        json={
            "username": "iso_patient",
            "display_name": "Iso Patient",
            "password": "password123",
            "role": "patient",
        },
    )
    assert pat_reg.status_code == 201
    pat_cookie = pat_reg.cookies.get("lan_session_patient")
    assert pat_cookie

    doc_reg = client.post(
        "/api/auth/register",
        headers={"Host": "localhost:8004"},
        json={
            "username": "iso_clinician",
            "display_name": "Iso Clinician",
            "password": "password123",
            "role": "clinician",
            "invite_code": issue_staff_invite(client, "clinician"),
        },
    )
    assert doc_reg.status_code == 201
    doc_cookie = doc_reg.cookies.get("lan_session_clinician")
    assert doc_cookie

    # Simulate Chrome sending BOTH localhost cookies simultaneously across tabs
    client.cookies.clear()
    combined_cookie = f"lan_session_patient={pat_cookie}; lan_session_clinician={doc_cookie}"

    me_8001 = client.get(
        "/api/auth/me",
        headers={"Host": "localhost:8001", "Cookie": combined_cookie},
    )
    assert me_8001.status_code == 200
    assert me_8001.json()["username"] == "iso_patient"

    me_8004 = client.get(
        "/api/auth/me",
        headers={"Host": "localhost:8004", "Cookie": combined_cookie},
    )
    assert me_8004.status_code == 200
    assert me_8004.json()["username"] == "iso_clinician"


def test_websocket_role_lock(client: TestClient) -> None:
    pat_reg = client.post(
        "/api/auth/register",
        headers={"Host": "localhost:8001"},
        json={
            "username": "ws_patient",
            "display_name": "WS Patient",
            "password": "password123",
            "role": "patient",
        },
    )
    assert pat_reg.status_code == 201
    pat_token = pat_reg.json()["access_token"]

    # Wrong port closes WS with 4003
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(
            f"/ws?token={pat_token}",
            headers={"Host": "localhost:8004"},
        ):
            pass
    assert exc_info.value.code == 4003

    # Matching port connects and receives presence events
    with client.websocket_connect(
        f"/ws?token={pat_token}",
        headers={"Host": "localhost:8001"},
    ) as ws:
        msg = ws.receive_json()
        assert msg["event"] in ("user.online", "presence.snapshot")
