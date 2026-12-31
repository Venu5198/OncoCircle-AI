"""Regression test for Stage 3 SOAP draft bug: with no check-in, state none is recorded."""

from fastapi.testclient import TestClient

from backend.tests.helpers import auth_headers, issue_staff_invite, register_user


def test_soap_draft_with_no_checkin_says_none_recorded(client: TestClient) -> None:
    pat = register_user(client, "pat_soap0", "Patient Soap Zero")
    doc_code = issue_staff_invite(client, "clinician")
    doc = client.post(
        "/api/auth/register",
        json={"username": "doc_soap0", "display_name": "Dr. Soap", "password": "Password123!", "role": "clinician", "invite_code": doc_code},
    ).json()
    pat_hdr = auth_headers(pat["access_token"])
    doc_hdr = auth_headers(doc["access_token"])
    cid = client.post("/api/care-circles", json={"cancer_type": "Breast Cancer"}, headers=pat_hdr).json()["id"]
    assert client.post(
        f"/api/care-circles/{cid}/members",
        json={"user_id": doc["user"]["id"], "circle_role": "clinician"},
        headers=pat_hdr,
    ).status_code == 200

    draft = client.post(f"/api/clinician/patients/{cid}/soap-draft", headers=doc_hdr)
    assert draft.status_code == 200, draft.text
    subj = draft.json()["subjective"].lower()
    assert "reports recent check-in (green)" not in subj, f"False green check-in claimed: {draft.json()}"
    assert "no" in subj and ("check-in" in subj or "checkin" in subj or "recorded" in subj), (
        f"Expected SOAP draft to state no check-in recorded, got: {draft.json()}"
    )
