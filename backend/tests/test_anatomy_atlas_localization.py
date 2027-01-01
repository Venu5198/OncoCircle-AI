"""Tests for Unified Multi-Organ 3D Atlas GLB and Report-to-Organ Cancer Localization pipeline."""

import io
import json
import struct
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.services.medical.anatomy_localization import extract_cancer_localization
from backend.tests.helpers import auth_headers

EXPECTED_ATLAS_GROUPS: dict[str, set[str]] = {
    "lungs": {
        "right_upper_lobe",
        "right_middle_lobe",
        "right_lower_lobe",
        "left_upper_lobe",
        "left_lower_lobe",
        "trachea_bronchi",
    },
    "breast": {
        "left_breast_uoq",
        "left_breast_inner",
        "right_breast_uoq",
        "right_breast_inner",
        "axillary_lymph_nodes",
        "chest_port",
    },
    "liver": {
        "right_hepatic_lobe",
        "left_hepatic_lobe",
        "gallbladder_biliary",
    },
    "gi_upper": {
        "stomach_fundus_body",
        "stomach_antrum",
        "pancreas_head",
        "pancreas_body_tail",
    },
    "colon": {
        "ascending_colon",
        "transverse_colon",
        "descending_colon",
        "sigmoid_colon",
        "rectum",
    },
    "pelvic_gu": {
        "kidney_left",
        "kidney_right",
        "bladder",
        "prostate",
        "uterus_ovaries",
    },
    "neuro_hn": {
        "brain_frontal",
        "brain_temporal",
        "brain_parietal",
        "brain_occipital",
        "cerebellum",
        "thyroid",
        "cervical_lymph_nodes",
    },
    "hematologic": {
        "spleen",
        "lymphatic_chain",
    },
}


def test_anatomy_atlas_glb_structure_and_all_submeshes():
    atlas_path = Path("frontend/static/models/anatomy_atlas.glb")
    assert atlas_path.exists(), "frontend/static/models/anatomy_atlas.glb must exist locally"
    raw = atlas_path.read_bytes()
    assert len(raw) > 100_000
    magic, version, _total_len = struct.unpack("<3I", raw[:12])
    assert magic == 0x46546C67 and version == 2
    chunk_len, chunk_type = struct.unpack("<2I", raw[12:20])
    assert chunk_type == 0x4E4F534A
    gltf = json.loads(raw[20 : 20 + chunk_len].decode("utf-8"))

    assert not gltf.get("extensionsUsed"), "Atlas should be standard uncompressed GLTF 2.0"
    nodes = gltf.get("nodes", [])
    meshes = gltf.get("meshes", [])
    accessors = gltf.get("accessors", [])
    by_name = {n.get("name"): n for n in nodes if n.get("name")}
    for organ_group, expected_children in EXPECTED_ATLAS_GROUPS.items():
        assert organ_group in by_name, f"Missing organ group node '{organ_group}'"
        child_indices = by_name[organ_group].get("children", [])
        child_names = {nodes[idx].get("name") for idx in child_indices}
        assert expected_children.issubset(child_names), (
            f"Missing sub-meshes under {organ_group}: {expected_children - child_names}"
        )
        for idx in child_indices:
            cnode = nodes[idx]
            mesh_idx = cnode.get("mesh")
            assert mesh_idx is not None, f"Submesh node '{cnode.get('name')}' has no mesh"
            tris = sum(
                accessors[p["indices"]]["count"] // 3
                for p in meshes[mesh_idx].get("primitives", [])
                if "indices" in p
            )
            assert tris > 3000, f"{organ_group}.{cnode.get('name')} has {tris} tris (must be > 3000)"


def test_extract_cancer_localization_all_major_oncology_sites():
    lung = extract_cancer_localization(
        "IMAGING FINDINGS: Partial interval regression of primary right upper lobe mass (decreased from 4.2 cm to 2.8 cm). "
        "Right subclavian chemo port tip well-positioned in SVC.",
        cancer_type_hint="Stage IIIA Non-Small Cell Lung Cancer",
        report_title="Thoracic HRCT Scan",
    )
    assert lung is not None
    assert lung.target_organ == "lungs"
    assert lung.cancer_subsite == "right_upper_lobe"
    assert "2.8 cm" in (lung.lesion_summary or "")

    liver = extract_cancer_localization(
        "MRI ABDOMEN: Hypervascular 3.4 cm lesion in the right hepatic lobe (segment VII), consistent with HCC.",
        cancer_type_hint="Hepatocellular Carcinoma",
        report_title="Abdominal MRI",
    )
    assert liver is not None
    assert liver.target_organ == "liver"
    assert liver.cancer_subsite == "right_hepatic_lobe"
    assert "3.4 cm" in (liver.lesion_summary or "")

    colon = extract_cancer_localization(
        "PATHOLOGY REPORT: Ulcerated adenocarcinoma mass in the sigmoid colon measuring 3.1 cm.",
        cancer_type_hint="Colorectal Cancer",
        report_title="Colonoscopy Biopsy",
    )
    assert colon is not None
    assert colon.target_organ == "colon"
    assert colon.cancer_subsite == "sigmoid_colon"
    assert "sigmoid colon" in (colon.lesion_summary or "").lower()

    breast = extract_cancer_localization(
        "DIAGNOSTIC MAMMOGRAM: 1.9 cm irregular spiculated mass in the left breast upper outer quadrant (UOQ).",
        cancer_type_hint="Breast Cancer",
        report_title="Bilateral Mammogram",
    )
    assert breast is not None
    assert breast.target_organ == "breast"
    assert breast.cancer_subsite == "left_breast_uoq"

    rare = extract_cancer_localization("Routine wellness note with no site.", cancer_type_hint="Rare Soft Tissue Syndrome")
    assert rare is None


def _reg(client: TestClient, username: str, display_name: str, role: str) -> dict:
    from backend.tests.helpers import issue_staff_invite

    payload = {"username": username, "display_name": display_name, "password": "Password123!", "role": role}
    if role in ("clinician", "hospital_admin"):
        payload["invite_code"] = issue_staff_invite(client, role)
    res = client.post("/api/auth/register", json=payload)
    assert res.status_code == 201, res.text
    return res.json()


def test_admin_upload_syncs_organ_localization_to_patient_and_clinician(client: TestClient):
    adm = _reg(client, "adm_loc_1", "Admin Loc", role="hospital_admin")
    doc = _reg(client, "doc_loc_1", "Dr Loc", role="clinician")
    admin_hdr = auth_headers(adm["access_token"])
    doc_hdr = auth_headers(doc["access_token"])
    doc_id = doc["user"]["id"]

    # Hospital Admin creates patient with Colorectal cancer + links clinician
    create_res = client.post(
        "/api/admin/patients",
        json={
            "username": "pat_loc_1",
            "display_name": "Patient Loc",
            "cancer_type": "Colorectal Cancer",
            "stage": "Stage IIIB",
            "diagnosis_summary": "Sigmoid colon primary",
            "clinician_id": doc_id,
        },
        headers=admin_hdr,
    )
    assert create_res.status_code == 201, create_res.text
    claim = create_res.json()
    circle_id = claim["care_circle_id"]

    # Activate patient account with claim code so patient can inspect CareCircle HUD
    act_res = client.post(
        "/api/auth/claim",
        json={"username": "pat_loc_1", "claim_code": claim["claim_code"], "new_password": "Password123!"},
    )
    assert act_res.status_code == 200, act_res.text
    pat_hdr = auth_headers(act_res.json()["access_token"])

    # Verify initial diagnosis localization landed on colon / sigmoid_colon
    circles_res = client.get("/api/care-circles/me", headers=pat_hdr)
    assert circles_res.status_code == 200
    loc0 = circles_res.json()[0]["cancer_localization"]
    assert loc0["target_organ"] == "colon"
    assert loc0["cancer_subsite"] == "sigmoid_colon"

    # Admin uploads a Liver MRI showing hepatic metastasis -> updates localization live!
    mri_bytes = (
        b"MRI LIVER REPORT\n"
        b"New 2.6 cm arterial-enhancing lesion in right hepatic lobe segment VIII.\n"
    )
    up_res = client.post(
        f"/api/admin/patients/{circle_id}/reports",
        files={"file": ("liver_mri.txt", io.BytesIO(mri_bytes), "text/plain")},
        data={"title": "Liver Staging MRI", "category": "imaging"},
        headers=admin_hdr,
    )
    assert up_res.status_code == 201, up_res.text
    rep_json = up_res.json()
    assert rep_json["cancer_localization"]["target_organ"] == "liver"
    assert rep_json["cancer_localization"]["cancer_subsite"] == "right_hepatic_lobe"
    assert "2.6 cm" in rep_json["cancer_localization"]["lesion_summary"]

    # While held by default, patient CareCircle localization stays on colon (no unreleased MRI leak!)
    pat_circles_held = client.get("/api/care-circles/me", headers=pat_hdr).json()
    assert pat_circles_held[0]["cancer_localization"]["target_organ"] == "colon"

    # Clinician releases the MRI with all 4 plain-language answers -> syncs localization to patient & clinician
    assert client.post(
        f"/api/reports/{rep_json['id']}/release",
        json={
            "what_we_found": "The liver MRI shows a 2.6 cm spot in the right side of the liver.",
            "what_it_means": "We should discuss adding liver-directed care to your treatment plan.",
            "what_happens_next": "Meet Dr. Loc this week to review imaging and next treatment options.",
            "when_to_call": "Call right away for fever, yellowing of skin/eyes, or worsening abdominal pain.",
        },
        headers=doc_hdr,
    ).status_code == 200

    # Confirm both Patient CareCircle & Clinician Detail workspace reflect updated localization
    pat_circles = client.get("/api/care-circles/me", headers=pat_hdr).json()
    assert pat_circles[0]["cancer_localization"]["target_organ"] == "liver"
    assert pat_circles[0]["cancer_localization"]["cancer_subsite"] == "right_hepatic_lobe"

    doc_detail = client.get(f"/api/clinician/patients/{circle_id}/workspace", headers=doc_hdr)
    assert doc_detail.status_code == 200, doc_detail.text
    doc_loc = doc_detail.json()["roster_item"]["cancer_localization"]
    assert doc_loc["target_organ"] == "liver"
    assert doc_loc["cancer_subsite"] == "right_hepatic_lobe"
    assert doc_loc["source_report_title"] == "Liver Staging MRI"
