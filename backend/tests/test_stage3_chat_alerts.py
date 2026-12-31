"""Regression tests for Stage 3 chat red-flag matching: no 'room 101' false alarm, never suppress real chest pain."""

from fastapi.testclient import TestClient

from backend.tests.helpers import auth_headers, register_user


def _send_and_count_chat_alerts(client: TestClient, username: str, message: str) -> int:
    from beanie import PydanticObjectId
    from backend.app.models.medical.triage_alert import TriageAlert

    user = register_user(client, username, f"User {username}")
    hdr = auth_headers(user["access_token"])
    circle = client.post("/api/care-circles", json={"cancer_type": "Lung Cancer"}, headers=hdr).json()
    cid = circle["id"]
    conv_id = circle["clinical_conversation_id"]
    sent = client.post(f"/api/conversations/{conv_id}/messages", json={"content": message}, headers=hdr)
    assert sent.status_code == 201, sent.text

    async def _count() -> int:
        return await TriageAlert.find(
            TriageAlert.care_circle_id == PydanticObjectId(cid),
            TriageAlert.title == f"RED Chat Safety Alert · User {username}",
        ).count()

    return client.portal.call(_count)


def test_room_101_does_not_alert(client: TestClient) -> None:
    assert _send_and_count_chat_alerts(client, "chat_r101", "Please meet me in room 101 after lunch.") == 0


def test_chest_pain_phrases_with_no_still_alert(client: TestClient) -> None:
    assert _send_and_count_chat_alerts(client, "chat_cp1", "No relief from chest pain") == 1
    assert _send_and_count_chat_alerts(client, "chat_cp2", "no sleep, chest pain all night") == 1


def test_ambiguous_or_fever_101_still_alerts(client: TestClient) -> None:
    """When unsure about 101, alert rather than suppressing."""
    assert _send_and_count_chat_alerts(client, "chat_f1", "Temp is 101 right now") == 1
    assert _send_and_count_chat_alerts(client, "chat_f2", "101") == 1
    assert _send_and_count_chat_alerts(client, "chat_f3", "room 101 and fever 101F") == 1
