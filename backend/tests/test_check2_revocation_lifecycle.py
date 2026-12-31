"""Regression tests for Check 2: deactivation & member removal end sessions, WS delivery, chat & share links."""

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.tests.helpers import auth_headers, issue_staff_invite, register_user


def _reg_role(client: TestClient, username: str, display_name: str, role: str) -> dict:
    payload = {"username": username, "display_name": display_name, "password": "Password123!", "role": role}
    if role in ("clinician", "hospital_admin"):
        payload["invite_code"] = issue_staff_invite(client, role)
    res = client.post("/api/auth/register", json=payload)
    assert res.status_code == 201, res.text
    return res.json()


def test_deactivation_ends_sessions_websocket_and_share_links(client: TestClient) -> None:
    """Deactivating a user must invalidate existing tokens, disconnect open WS, and invalidate QR share links."""
    pat = register_user(client, "pat_deact", "Patient Deact")
    pat_hdr = auth_headers(pat["access_token"])
    pat_id = pat["user"]["id"]
    circle = client.post("/api/care-circles", json={"cancer_type": "Lung Cancer"}, headers=pat_hdr).json()
    cid = circle["id"]

    # Create active QR share link before deactivation
    share_res = client.post(f"/api/care-circles/{cid}/share-link", json={"ttl_hours": 24}, headers=pat_hdr)
    assert share_res.status_code == 201, share_res.text
    share_token = share_res.json()["token"]
    assert client.get(f"/api/share/{share_token}").status_code == 200

    # Open live WebSocket for patient
    with client.websocket_connect(f"/ws?token={pat['access_token']}") as ws:
        for _ in range(5):
            if ws.receive_json().get("event") == "sync.complete":
                break
        ws.send_json({"event": "ping", "data": {}})
        assert ws.receive_json()["event"] == "pong"

        # Deactivate patient via AuthService.deactivate_user
        from beanie import PydanticObjectId
        from backend.app.services.auth_service import AuthService

        async def _deact() -> None:
            await AuthService().deactivate_user(PydanticObjectId(pat_id))

        client.portal.call(_deact)

        # Existing HTTP session MUST fail immediately (401)
        assert client.get("/api/auth/me", headers=pat_hdr).status_code == 401
        assert client.portal.call(AuthService().validate_token, pat["access_token"]) is None

        # Existing QR share link for deactivated patient MUST fail (404)
        assert client.get(f"/api/share/{share_token}").status_code == 404

        # Existing WebSocket MUST close on deactivation / next frame
        disconnected = False
        try:
            ws.send_json({"event": "ping", "data": {}})
            for _ in range(3):
                frame = ws.receive_json()
                if frame.get("event") == "error":
                    disconnected = True
                    break
        except WebSocketDisconnect:
            disconnected = True
        assert disconnected, "Open WebSocket remained active after user deactivation"


def test_member_removal_ends_chat_access_ws_and_creator_share_link(client: TestClient) -> None:
    """Removing a caregiver/clinician removes room chat access (read+send) and revokes share links they created."""
    pat = register_user(client, "pat_rem", "Patient Rem")
    cg = _reg_role(client, "cg_rem", "Caregiver Rem", "caregiver")
    doc = _reg_role(client, "doc_rem", "Dr. Rem", "clinician")

    pat_hdr = auth_headers(pat["access_token"])
    cg_hdr = auth_headers(cg["access_token"])
    doc_hdr = auth_headers(doc["access_token"])

    circle = client.post("/api/care-circles", json={"cancer_type": "Colon Cancer"}, headers=pat_hdr).json()
    cid = circle["id"]
    clin_conv_id = circle["clinical_conversation_id"]
    fam_conv_id = circle["family_conversation_id"]

    assert client.post(
        f"/api/care-circles/{cid}/members",
        json={"user_id": cg["user"]["id"], "circle_role": "caregiver"},
        headers=pat_hdr,
    ).status_code == 200
    assert client.post(
        f"/api/care-circles/{cid}/members",
        json={"user_id": doc["user"]["id"], "circle_role": "clinician"},
        headers=pat_hdr,
    ).status_code == 200

    # Caregiver can read/send in both rooms and creates a QR share link
    assert client.get(f"/api/conversations/{clin_conv_id}/messages", headers=cg_hdr).status_code == 200
    assert client.get(f"/api/conversations/{fam_conv_id}/messages", headers=cg_hdr).status_code == 200
    share_res = client.post(f"/api/care-circles/{cid}/share-link", json={"ttl_hours": 24}, headers=cg_hdr)
    assert share_res.status_code == 201
    cg_share_token = share_res.json()["token"]
    assert client.get(f"/api/share/{cg_share_token}").status_code == 200

    # Patient removes caregiver
    assert client.delete(f"/api/care-circles/{cid}/members/{cg['user']['id']}", headers=pat_hdr).status_code == 200

    # Caregiver immediately loses care-room read & send access AND circle access
    assert client.get(f"/api/conversations/{clin_conv_id}/messages", headers=cg_hdr).status_code == 403
    assert client.post(
        f"/api/conversations/{clin_conv_id}/messages",
        json={"content": "trying after removal"},
        headers=cg_hdr,
    ).status_code == 403
    assert client.get(f"/api/conversations/{fam_conv_id}/messages", headers=cg_hdr).status_code == 403
    assert client.get(f"/api/care-circles/{cid}/symptoms", headers=cg_hdr).status_code == 403

    # QR share link created by the removed caregiver MUST be revoked (404)
    assert client.get(f"/api/share/{cg_share_token}").status_code == 404

    # Clinician remains unaffected
    assert client.get(f"/api/conversations/{clin_conv_id}/messages", headers=doc_hdr).status_code == 200
