"""Tests for performance & UX optimizations: N+1 batching, DB indexes, caching, lazy loading, and optimistic UI."""

from pathlib import Path

from backend.app.models.medical.appointment import CareAppointment
from backend.app.models.medical.care_circle import CareCircle
from backend.app.models.medical.clinical_note import ClinicalOrder, SurveillanceItem
from backend.app.models.medical.hospital_ops import EPrescription
from backend.app.models.medical.medical_report import MedicalReport
from backend.app.models.medical.medication import Medication, MedicationLog
from backend.app.models.medical.treatment_cycle import TreatmentCycle
from backend.app.models.medical.triage_alert import TriageAlert
from backend.app.models.user import User
from backend.app.services.medical.care_pack_service import CarePackService
from backend.app.services.medical.comfort_service import ComfortService


def _register(client, username: str, role: str = "patient") -> tuple[str, dict]:
    res = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "password": "Password123!",
            "display_name": username.title(),
            "role": role,
        },
    )
    assert res.status_code == 201, res.text
    data = res.json()
    return data["access_token"], data["user"]


def test_cache_headers_and_static_caches(client):
    # App shell, CSS, and JS must remain non-cacheable to avoid stale code deploys
    for path in ("/", "/css/style.css", "/js/api.js"):
        r = client.get(path)
        assert r.status_code == 200
        assert "no-store" in r.headers.get("cache-control", "")

    # Static assets and reference endpoints should allow HTTP caching
    logo = client.get("/assets/logo.svg")
    assert logo.status_code == 200
    assert "max-age=604800" in logo.headers.get("cache-control", "")

    # portal-info includes live configurable HOSPITAL_EMERGENCY_PHONE so it must never serve stale cached config
    portal = client.get("/api/auth/portal-info")
    assert portal.status_code == 200
    assert "no-store" in portal.headers.get("cache-control", "")

    tok, _ = _register(client, "cachepat", "patient")
    tips = client.get("/api/comfort-tips?topic=nausea", headers={"Authorization": f"Bearer {tok}"})
    assert tips.status_code == 200
    assert "max-age=3600" in tips.headers.get("cache-control", "")

    # Service-level lru_cache returns identical cached object for repeated calls
    assert ComfortService.get_tips("nausea") is ComfortService.get_tips("nausea")
    assert CarePackService._detect_cancer_profile("Lung Cancer") is CarePackService._detect_cancer_profile("Lung Cancer")


def test_expected_search_and_sort_indexes_present(client):
    expected_by_model = {
        User: {"idx_users_active_display", "idx_users_role_active_display"},
        CareCircle: {"idx_cc_family", "idx_cc_updated_at", "idx_cc_peer_buddy"},
        MedicalReport: {"idx_reports_circle_reviewed", "idx_reports_reviewed_date"},
        TriageAlert: {"idx_alerts_circle_status_pinned_created"},
        CareAppointment: {"idx_appt_scheduled_at", "idx_appt_queue_token"},
        ClinicalOrder: {"idx_clin_orders_circle_created", "idx_clin_orders_circle_type_stage"},
        SurveillanceItem: {"idx_surv_status_due_notified"},
        Medication: {"idx_meds_active", "idx_meds_circle_active_name"},
        MedicationLog: {"idx_medlogs_med_acted"},
        TreatmentCycle: {"idx_cycles_circle_status_created"},
        EPrescription: {"idx_rx_circle_refill_issued"},
    }
    for model_cls, required_names in expected_by_model.items():
        index_names = {idx.document.get("name") for idx in model_cls.Settings.indexes}
        assert required_names.issubset(index_names), f"Missing indexes on {model_cls.__name__}: {required_names - index_names}"


def test_batch_message_delivery_and_read_receipts(client):
    tok1, u1 = _register(client, "batchsender", "patient")
    tok2, u2 = _register(client, "batchreader", "patient")

    conv_res = client.post(
        "/api/conversations",
        json={"type": "private", "member_ids": [u2["id"]]},
        headers={"Authorization": f"Bearer {tok1}"},
    )
    assert conv_res.status_code in (200, 201), conv_res.text
    conv_id = conv_res.json()["id"]

    for i in range(4):
        m_res = client.post(
            f"/api/conversations/{conv_id}/messages",
            json={"content": f"Batch test message {i}", "message_type": "text"},
            headers={"Authorization": f"Bearer {tok1}"},
        )
        assert m_res.status_code == 201, m_res.text

    read_res = client.post(
        f"/api/conversations/{conv_id}/read",
        json={},
        headers={"Authorization": f"Bearer {tok2}"},
    )
    assert read_res.status_code == 200
    assert read_res.json()["unread_count"] == 0

    msgs_res = client.get(
        f"/api/conversations/{conv_id}/messages",
        headers={"Authorization": f"Bearer {tok1}"},
    )
    assert msgs_res.status_code == 200
    assert all(m["status"] == "read" for m in msgs_res.json()["items"])


def test_frontend_lazy_loading_and_optimistic_ui_hooks():
    js_dir = Path(__file__).resolve().parents[2] / "frontend" / "js"
    api_js = (js_dir / "api.js").read_text(encoding="utf-8")
    att_js = (js_dir / "attachments.js").read_text(encoding="utf-8")
    chat_js = (js_dir / "chat.js").read_text(encoding="utf-8")
    med_js = (js_dir / "medical.js").read_text(encoding="utf-8")
    clin_js = (js_dir / "clinician.js").read_text(encoding="utf-8")

    assert "IntersectionObserver" in api_js and "getPortalInfo" in api_js
    assert 'img.loading = "lazy"' in att_js and "observeLazyImage" in att_js
    assert 'loading="lazy" decoding="async"' in med_js
    assert 'loading="lazy" decoding="async"' in clin_js
    assert "toggleReactionOptimistic" in chat_js and "replaceOptimisticMessage" in chat_js
    assert "rollbackWater" in med_js and "prevBadgeHtml" in med_js and "restoreClaimCard" in med_js


def test_gzip_streaming_projections_and_debounced_bundle_hooks(client):
    # 1. GZipMiddleware compresses responses > 500 bytes when requested
    gz = client.get("/js/craft.js", headers={"Accept-Encoding": "gzip"})
    assert gz.status_code == 200
    assert gz.headers.get("content-encoding") == "gzip"

    # 2. SSE token-by-token streaming endpoint for OncoGuide AI
    tok, _ = _register(client, "streampat", "patient")
    with client.stream(
        "POST",
        "/api/agent/chat/stream",
        json={"message": "Give me a quick check-in tip"},
        headers={"Authorization": f"Bearer {tok}"},
    ) as s_res:
        assert s_res.status_code == 200
        assert "text/event-stream" in s_res.headers.get("content-type", "")
        raw_stream = "".join(s_res.iter_text())
    assert "event: delta" in raw_stream
    assert "event: done" in raw_stream
    assert '"reply"' in raw_stream and '"session_id"' in raw_stream

    # 3. Frontend debounce, GET deduplication, SSE reader, deferred scripts & on-demand Three.js
    root = Path(__file__).resolve().parents[2] / "frontend"
    index_html = (root / "index.html").read_text(encoding="utf-8")
    js_dir = root / "js"
    api_js = (js_dir / "api.js").read_text(encoding="utf-8")
    craft_js = (js_dir / "craft.js").read_text(encoding="utf-8")
    med_js = (js_dir / "medical.js").read_text(encoding="utf-8")
    clin_js = (js_dir / "clinician.js").read_text(encoding="utf-8")
    admin_js = (js_dir / "admin.js").read_text(encoding="utf-8")
    app_js = (js_dir / "app.js").read_text(encoding="utf-8")
    agent_js = (js_dir / "agent.js").read_text(encoding="utf-8")
    body_js = (js_dir / "bodymap3d.js").read_text(encoding="utf-8")

    assert "inFlightGets" in api_js
    assert "function debounce(" in craft_js
    assert "debounce" in med_js
    assert "debounce" in clin_js
    assert "debounce" in admin_js
    assert "debounce" in app_js
    assert "streamAgentReply" in agent_js and "/api/agent/chat/stream" in agent_js
    assert "ensureThreeLoaded" in body_js and "three-bundle.min.js" in body_js
    assert "<script defer" in index_html
    assert '<script src="/js/vendor/three-bundle.min.js' not in index_html
    assert '<script defer src="/js/vendor/three-bundle.min.js' not in index_html

    # 4. Repository projection helper and Nginx gzip config exist
    user_repo = (Path(__file__).resolve().parents[1] / "app" / "repositories" / "user_repository.py").read_text(encoding="utf-8")
    nginx_conf = (Path(__file__).resolve().parents[2] / "nginx" / "nginx.conf").read_text(encoding="utf-8")
    assert "async def get_display_names" in user_repo
    assert '{"display_name": 1}' in user_repo
    assert "gzip on;" in nginx_conf

    # 5. 10 UI motion polish hooks + attachments blobUrlCache bugfix
    css_dir = root / "css"
    med_css = (css_dir / "medical.css").read_text(encoding="utf-8")
    style_css = (css_dir / "style.css").read_text(encoding="utf-8")
    notify_js = (js_dir / "notifications.js").read_text(encoding="utf-8")
    att_js = (js_dir / "attachments.js").read_text(encoding="utf-8")

    assert "craftWipeInY" in med_css and "craftFlashChange" in med_css and "craft-blur-up" in med_css
    assert "transition-delay: 420ms" in med_css
    assert ".toggle-row input[type=\"checkbox\"]" in med_css
    assert "toast.is-leaving" in style_css and "removeToastGracefully" in notify_js and "bindToastSwipeSpring" in notify_js
    assert "function wipeIn(" in craft_js and "function keepWidth(" in craft_js and "function flashChange(" in craft_js
    assert "blobUrlCache.has" in att_js and "blobCache.has" not in att_js


