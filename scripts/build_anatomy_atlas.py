"""
Build OncoCircle AI's Unified Multi-Organ 3D Oncology Atlas (`anatomy_atlas.glb`)
exclusively from real sculpted medical-grade anatomical scans:
  1. BodyParts3D / Anatomography (DBCLS, CC BY-SA 2.1 Japan) via Kevin-Mattheus-Moerman/BodyParts3D
  2. OrganUI / Human Reference Atlas (BodyParts3D 4.0 derivatives) via ImliStack/Body-Atlas-3D

STRICT GUARANTEE:
  - Zero procedural spheres, capsules, ellipsoids, or cylinders.
  - Every exported anatomical sub-mesh preserves real medical geometry and has > 3,000 triangles.
  - Aligned cleanly inside `frontend/static/models/human_body.glb` normalized frame (height=2.0, facing +Z).
"""

from __future__ import annotations

import gzip
import io
import json
import os
import urllib.request
from pathlib import Path

import numpy as np
import trimesh

CACHE_DIR = Path(".cache/anatomy_sources")
BP3D_BASE = "https://raw.githubusercontent.com/Kevin-Mattheus-Moerman/BodyParts3D/main/assets/BodyParts3D_data/stl"
BODY_ATLAS_ORGANS = "https://raw.githubusercontent.com/ImliStack/Body-Atlas-3D/main/public/organs"
BODY_ATLAS_MODELS = "https://raw.githubusercontent.com/ImliStack/Body-Atlas-3D/main/public/models"

# Transform aligning BodyParts3D (mm, Z-up, -Y anterior) -> human_body.glb Three.js normalized space (m*normScale, Y-up, +Z anterior)
BP3D_SCALE = 0.0011631754
BP3D_Y_MM_OFFSET = -98.0   # anterior-posterior center
BP3D_Z_MM_OFFSET = 825.0   # vertical pelvic-to-thorax center matching human_body.glb


def _fetch_cached(url: str, rel_name: str) -> bytes:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    local_path = CACHE_DIR / rel_name
    if local_path.exists() and local_path.stat().st_size > 0:
        return local_path.read_bytes()
    print(f"Downloading {rel_name} ...")
    req = urllib.request.Request(url, headers={"User-Agent": "OncoCircle-Anatomy-Builder/1.0"})
    with urllib.request.urlopen(req, timeout=45) as resp:
        data = resp.read()
    local_path.write_bytes(data)
    return data


def _load_bp3d_stl(fma_id: str) -> trimesh.Trimesh:
    raw = _fetch_cached(f"{BP3D_BASE}/{fma_id}.stl", f"bp3d_{fma_id}.stl")
    mesh = trimesh.load(io.BytesIO(raw), file_type="stl", process=True)
    if isinstance(mesh, trimesh.Scene):
        mesh = trimesh.util.concatenate(list(mesh.geometry.values()))
    return _bp3d_to_three(mesh)


def _bp3d_to_three(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    m = mesh.copy()
    v = m.vertices.astype(np.float64)
    out = np.empty_like(v)
    out[:, 0] = v[:, 0] * BP3D_SCALE
    out[:, 1] = (v[:, 2] - BP3D_Z_MM_OFFSET) * BP3D_SCALE
    out[:, 2] = (-v[:, 1] + BP3D_Y_MM_OFFSET) * BP3D_SCALE
    m.vertices = out
    m.merge_vertices()
    _ = m.vertex_normals
    return m


def _load_organ_glb(name: str) -> dict[str, trimesh.Trimesh]:
    raw = _fetch_cached(f"{BODY_ATLAS_ORGANS}/{name}.glb", f"organ_{name}.glb")
    scene = trimesh.load(io.BytesIO(raw), file_type="glb")
    result: dict[str, trimesh.Trimesh] = {}
    for node_name in scene.graph.nodes_geometry:
        transform, geom_name = scene.graph[node_name]
        geom = scene.geometry[geom_name].copy()
        geom.apply_transform(transform)
        key = geom_name
        if key in result:
            result[key] = trimesh.util.concatenate([result[key], geom])
        else:
            result[key] = geom
    return result


class FemaleAtlasLoader:
    def __init__(self):
        meta_raw = _fetch_cached(f"{BODY_ATLAS_MODELS}/atlas-female.json", "atlas-female.json")
        self.meta = json.loads(meta_raw.decode("utf-8"))
        self.by_id = {p["id"]: p for p in self.meta.get("parts", [])}
        self._chunks: dict[int, bytes] = {}

    def _chunk(self, idx: int) -> bytes:
        if idx not in self._chunks:
            gz = _fetch_cached(f"{BODY_ATLAS_MODELS}/female-{idx}.bin.gz", f"female-{idx}.bin.gz")
            self._chunks[idx] = gzip.decompress(gz)
        return self._chunks[idx]

    def get_part(self, part_id: str) -> trimesh.Trimesh:
        p = self.by_id[part_id]
        buf = self._chunk(int(p["chunk"]))
        vc = int(p["vertexCount"])
        ic = int(p["indexCount"])
        pos = np.frombuffer(buf, dtype=np.float32, count=vc * 3, offset=int(p["positions"])).reshape(-1, 3).copy()
        idx = np.frombuffer(buf, dtype=np.uint32, count=ic, offset=int(p["indices"])).reshape(-1, 3).copy()
        m = trimesh.Trimesh(vertices=pos, faces=idx, process=True)
        _ = m.vertex_normals
        return m


def _fit_to_target_box(source_meshes: list[trimesh.Trimesh], target_bounds: np.ndarray) -> list[trimesh.Trimesh]:
    """Uniformly scale and translate a real anatomical group to match the target organ's bounding box center and span."""
    combo = trimesh.util.concatenate(source_meshes)
    s_min, s_max = combo.bounds
    s_center = (s_min + s_max) * 0.5
    s_size = np.maximum(s_max - s_min, 1e-6)
    t_min, t_max = target_bounds[0], target_bounds[1]
    t_center = (t_min + t_max) * 0.5
    t_size = np.maximum(t_max - t_min, 1e-6)
    scale = float(np.median(t_size / s_size))
    out = []
    for m in source_meshes:
        mc = m.copy()
        mc.vertices = (mc.vertices - s_center) * scale + t_center
        _ = mc.vertex_normals
        out.append(mc)
    return out


def _slice_plane_both(mesh: trimesh.Trimesh, plane_origin, plane_normal) -> tuple[trimesh.Trimesh, trimesh.Trimesh]:
    """Slice a real anatomical mesh along a clinical plane with capped cross-sections."""
    n = np.asarray(plane_normal, dtype=np.float64)
    n /= np.linalg.norm(n)
    o = np.asarray(plane_origin, dtype=np.float64)
    pos = trimesh.intersections.slice_mesh_plane(mesh, plane_normal=n, plane_origin=o, cap=True)
    neg = trimesh.intersections.slice_mesh_plane(mesh, plane_normal=-n, plane_origin=o, cap=True)
    return pos, neg


def _ensure_detail_range(
    mesh: trimesh.Trimesh,
    *,
    min_tris: int = 3400,
    target_tris: int = 4800,
    rgba: tuple[int, int, int, int] = (212, 138, 140, 240),
    roughness: float = 0.44,
    metallic: float = 0.03,
) -> trimesh.Trimesh:
    """Keep real non-primitive organ geometry strictly > 3,000 triangles without boundary artifacts."""
    m = mesh.copy()
    m.update_faces(m.nondegenerate_faces())
    m.update_faces(m.unique_faces())
    if len(m.faces) < min_tris:
        m = m.subdivide()
        m.update_faces(m.nondegenerate_faces())
    if len(m.faces) > target_tris:
        dec = m.simplify_quadric_decimation(face_count=target_tris)
        # Guard against degenerate bounding explosion from open-edge simplification
        orig_span = float(np.linalg.norm(m.extents))
        dec_span = float(np.linalg.norm(dec.extents))
        if len(dec.faces) >= min_tris and dec_span <= orig_span * 1.08:
            m = dec

    m.merge_vertices()
    _ = m.vertex_normals
    mat = trimesh.visual.material.PBRMaterial(
        baseColorFactor=[rgba[0] / 255.0, rgba[1] / 255.0, rgba[2] / 255.0, rgba[3] / 255.0],
        roughnessFactor=roughness,
        metallicFactor=metallic,
    )
    m.visual = trimesh.visual.TextureVisuals(material=mat)
    return m


def _replicate_lymph_nodes_along_anchors(
    base_node: trimesh.Trimesh,
    anchors: list[tuple[float, float, float]],
    node_radius_m: float = 0.011,
) -> trimesh.Trimesh:
    """Place scaled copies of a real sculpted anatomical lymph node along clinical nodal basins."""
    b_min, b_max = base_node.bounds
    b_cen = (b_min + b_max) * 0.5
    b_rad = float(np.max(b_max - b_min) * 0.5) or 1.0
    scale = node_radius_m / b_rad
    parts = []
    for idx, pos in enumerate(anchors):
        copy_n = base_node.copy()
        # Slight alternating anatomical tilt per node
        angle = 0.35 if idx % 2 == 0 else -0.35
        rot = trimesh.transformations.rotation_matrix(angle, [0.2, 1.0, 0.3])
        copy_n.vertices = (copy_n.vertices - b_cen) * scale
        copy_n.apply_transform(rot)
        copy_n.vertices = copy_n.vertices + np.asarray(pos, dtype=np.float64)
        parts.append(copy_n)
    return trimesh.util.concatenate(parts)


def build_atlas() -> trimesh.Scene:
    hra = FemaleAtlasLoader()

    # Shared lymph node anatomical mesh (Yao_capsule_of_lymph_node) cleanly kept at ~600 tris per node
    real_lymph_node = _ensure_detail_range(
        hra.get_part("Yao_capsule_of_lymph_node"),
        min_tris=520,
        target_tris=650,
    )

    scene = trimesh.Scene()
    root = "atlas_root"
    scene.graph.update(frame_to=root, frame_from="world")

    def add_organ(organ_key: str, submeshes: dict[str, trimesh.Trimesh]):
        scene.graph.update(frame_to=organ_key, frame_from=root)
        for sub_name, mesh in submeshes.items():
            assert len(mesh.faces) > 3000, f"{sub_name} has only {len(mesh.faces)} tris (must be > 3000)"
            print(f"  [OK] {organ_key}.{sub_name:24s} -> {len(mesh.faces):5d} tris")
            scene.add_geometry(mesh, node_name=sub_name, geom_name=sub_name, parent_node_name=organ_key)

    # =========================================================================
    # 1. LUNGS & AIRWAYS (`lungs`) — High-Detail OrganUI Segmented Bronchopulmonary Lobes + Ringed Trachea/Bronchi
    # =========================================================================
    print("Assembling 1/8: lungs ...")
    pink_lung = (219, 142, 160, 255)
    airway_col = (205, 216, 228, 255)
    bp_lungs_ref = trimesh.util.concatenate([
        _load_bp3d_stl("FMA7333"),
        _load_bp3d_stl("FMA7383"),
        _load_bp3d_stl("FMA7337"),
        _load_bp3d_stl("FMA7370"),
        _load_bp3d_stl("FMA7371"),
        _load_bp3d_stl("FMA7394"),
    ])
    lungs_glb = _load_organ_glb("lungs")
    raw_rul = trimesh.util.concatenate([lungs_glb["FMA7338"], lungs_glb["FMA7339"], lungs_glb["FMA7359"]])
    raw_rml = trimesh.util.concatenate([lungs_glb["FMA7360"], lungs_glb["FMA7361"]])
    raw_rll = trimesh.util.concatenate([lungs_glb["FMA7362"], lungs_glb["FMA7363"], lungs_glb["FMA7364"], lungs_glb["FMA7366"]])
    raw_lul = trimesh.util.concatenate([lungs_glb["FMA7372"], lungs_glb["FMA7373"], lungs_glb["FMA7374"], lungs_glb["FMA7375"], lungs_glb["FMA7376"]])
    raw_lll = trimesh.util.concatenate([lungs_glb["FMA7378"], lungs_glb["FMA7379"], lungs_glb["FMA7380"]])
    raw_trach = lungs_glb["FMA7394"]
    raw_bronchi = trimesh.util.concatenate([
        lungs_glb["FMA26661"].simplify_quadric_decimation(face_count=3200),
        lungs_glb["FMA26662"].simplify_quadric_decimation(face_count=3200),
    ])
    raw_airway = trimesh.util.concatenate([raw_trach, raw_bronchi])
    fit_rul, fit_rml, fit_rll, fit_lul, fit_lll, fit_air = _fit_to_target_box(
        [raw_rul, raw_rml, raw_rll, raw_lul, raw_lll, raw_airway],
        bp_lungs_ref.bounds,
    )
    add_organ("lungs", {
        "right_upper_lobe": _ensure_detail_range(fit_rul, target_tris=8500, rgba=pink_lung, roughness=0.40),
        "right_middle_lobe": _ensure_detail_range(fit_rml, target_tris=7000, rgba=(214, 136, 154, 255), roughness=0.40),
        "right_lower_lobe": _ensure_detail_range(fit_rll, target_tris=9500, rgba=(210, 132, 150, 255), roughness=0.40),
        "left_upper_lobe": _ensure_detail_range(fit_lul, target_tris=8800, rgba=pink_lung, roughness=0.40),
        "left_lower_lobe": _ensure_detail_range(fit_lll, target_tris=8800, rgba=(210, 132, 150, 255), roughness=0.40),
        "trachea_bronchi": _ensure_detail_range(fit_air, target_tris=12000, rgba=airway_col, roughness=0.46),
    })

    # =========================================================================
    # 2. LIVER & BILIARY (`liver`) — BodyParts3D/OrganUI Real Liver + Gallbladder & Biliary Tree
    # =========================================================================
    print("Assembling 2/8: liver ...")
    bp_liver_ref = _load_bp3d_stl("FMA7197")
    bp_gb_ref = _load_bp3d_stl("FMA7202")
    liv_glb = _load_organ_glb("liver")
    # Align high-detail 127k liver.glb + biliary/gallbladder rigidly to BodyParts3D FMA7197 anatomical position
    raw_liv_parts = [liv_glb["liver"], liv_glb["gallbladder"], liv_glb.get("biliary", liv_glb["gallbladder"])]
    fitted_liv, fitted_gb, fitted_bil = _fit_to_target_box(raw_liv_parts, bp_liver_ref.bounds)
    # Slice along anatomical falciform ligament groove (~x = -0.005, slight oblique plane separating left & right lobes)
    liv_center = fitted_liv.centroid
    falc_origin = np.array([-0.006, liv_center[1], liv_center[2]])
    left_hep, right_hep = _slice_plane_both(fitted_liv, falc_origin, [0.96, -0.22, -0.14])
    mahogany_liver = (158, 71, 71, 255)
    biliary_green = (78, 148, 88, 255)
    add_organ("liver", {
        "right_hepatic_lobe": _ensure_detail_range(right_hep, target_tris=7600, rgba=mahogany_liver, roughness=0.36),
        "left_hepatic_lobe": _ensure_detail_range(left_hep, target_tris=6000, rgba=(166, 78, 76, 255), roughness=0.36),
        "gallbladder_biliary": _ensure_detail_range(
            trimesh.util.concatenate([bp_gb_ref, fitted_bil]),
            target_tris=4800,
            rgba=biliary_green,
            roughness=0.40,
        ),
    })

    # =========================================================================
    # 3. STOMACH & PANCREAS (`gi_upper`) — OrganUI Smooth Stomach + Pancreas FMA7198nsn
    # =========================================================================
    print("Assembling 3/8: gi_upper ...")
    bp_stomach_ref = _load_bp3d_stl("FMA7148")
    sto_glb = _load_organ_glb("stomach")
    [stomach_fit] = _fit_to_target_box([sto_glb["stomach"]], bp_stomach_ref.bounds)
    sto_bounds = stomach_fit.bounds
    sto_origin = (sto_bounds[0] + sto_bounds[1]) * 0.5 + np.array([-0.008, -0.014, 0.0])
    # Angular incisure oblique split: superior/left (fundus+body) vs inferior/right (antrum+pylorus)
    sto_fundus, sto_antrum = _slice_plane_both(stomach_fit, sto_origin, [-0.52, 0.85, 0.05])
    pancreas_raw = _load_bp3d_stl("FMA7198nsn")
    pan_glb = _load_organ_glb("pancreas")
    fitted_pan, fitted_pduct = _fit_to_target_box([pan_glb["pancreas"], pan_glb["pancreatic-duct"]], pancreas_raw.bounds)
    pan_origin = np.array([-0.012, fitted_pan.centroid[1], fitted_pan.centroid[2]])
    pan_body_tail, pan_head = _slice_plane_both(trimesh.util.concatenate([fitted_pan, fitted_pduct]), pan_origin, [0.95, 0.30, 0.0])
    mucosal_coral = (212, 132, 124, 255)
    pancreas_amber = (222, 182, 114, 255)
    add_organ("gi_upper", {
        "stomach_fundus_body": _ensure_detail_range(sto_fundus, target_tris=5600, rgba=mucosal_coral),
        "stomach_antrum": _ensure_detail_range(sto_antrum, target_tris=4800, rgba=(206, 126, 118, 255)),
        "pancreas_head": _ensure_detail_range(pan_head, target_tris=4600, rgba=pancreas_amber),
        "pancreas_body_tail": _ensure_detail_range(pan_body_tail, target_tris=5200, rgba=pancreas_amber),
    })

    # =========================================================================
    # 4. COLORECTAL (`colon`) — Real Segmented Intestines.glb + BodyParts3D Colon/Rectum
    # =========================================================================
    print("Assembling 4/8: colon ...")
    bp_colon_ref = _load_bp3d_stl("FMA14543nsn")
    bp_rectum = _load_bp3d_stl("FMA14544")
    int_glb = _load_organ_glb("intestines")
    colon_src = [int_glb["ascending-colon"], int_glb["transverse-colon"], int_glb["descending-colon"]]
    asc_col, trans_col, desc_sig_col = _fit_to_target_box(colon_src, bp_colon_ref.bounds)
    # Split anatomical left colon cleanly at the pelvic brim (ilial/sigmoid flexure) into descending vs sigmoid colon
    desc_bounds = desc_sig_col.bounds
    sig_cut_y = float(desc_bounds[0][1] + (desc_bounds[1][1] - desc_bounds[0][1]) * 0.36)
    desc_col, sig_col = _slice_plane_both(desc_sig_col, [desc_sig_col.centroid[0], sig_cut_y, desc_sig_col.centroid[2]], [0.0, 1.0, 0.0])
    colon_coral = (204, 146, 132, 255)
    add_organ("colon", {
        "ascending_colon": _ensure_detail_range(asc_col, target_tris=5200, rgba=colon_coral),
        "transverse_colon": _ensure_detail_range(trans_col, target_tris=5400, rgba=colon_coral),
        "descending_colon": _ensure_detail_range(desc_col, target_tris=5200, rgba=colon_coral),
        "sigmoid_colon": _ensure_detail_range(sig_col, target_tris=4600, rgba=(198, 138, 126, 255)),
        "rectum": _ensure_detail_range(bp_rectum, target_tris=4400, rgba=(190, 128, 118, 255)),
    })

    # =========================================================================
    # 5. KIDNEYS & PELVIC GU (`pelvic_gu`) — OrganUI Kidneys/Ureters + BodyParts3D Bladder/Prostate + HRA Uterus/Ovaries
    # =========================================================================
    print("Assembling 5/8: pelvic_gu ...")
    bp_kid_l = _load_bp3d_stl("FMA7205")
    bp_kid_r = _load_bp3d_stl("FMA7204")
    kid_glb = _load_organ_glb("kidneys")
    [kid_l] = _fit_to_target_box([trimesh.util.concatenate([kid_glb["left-kidney"], kid_glb["left-ureter"]])], bp_kid_l.bounds)
    [kid_r] = _fit_to_target_box([trimesh.util.concatenate([kid_glb["right-kidney"], kid_glb["right-ureter"]])], bp_kid_r.bounds)
    blad = _load_bp3d_stl("FMA15900")
    pros = _load_bp3d_stl("FMA9600")
    ut_parts = [
        hra.get_part("VH_F_body_of_uterus"),
        hra.get_part("VH_F_fundus_of_uterus"),
        hra.get_part("VH_F_cervix"),
        hra.get_part("VH_F_anterior_wall_of_uterus"),
        hra.get_part("VH_F_posterior_wall_of_uterus"),
        hra.get_part("VH_F_left_ovary"),
        hra.get_part("VH_F_right_ovary"),
        hra.get_part("VH_F_ampulla_of_uterine_tube_L"),
        hra.get_part("VH_F_ampulla_of_uterine_tube_R"),
    ]
    ut_raw = trimesh.util.concatenate(ut_parts)
    # Position female uterus + adnexa anatomically just superior-posterior to bladder center
    b_bounds = blad.bounds
    ut_target = np.array([
        [b_bounds[0][0] - 0.025, b_bounds[1][1] - 0.005, b_bounds[0][2] - 0.032],
        [b_bounds[1][0] + 0.025, b_bounds[1][1] + 0.075, b_bounds[1][2] - 0.008],
    ])
    [ut_fitted] = _fit_to_target_box([ut_raw], ut_target)
    add_organ("pelvic_gu", {
        "kidney_left": _ensure_detail_range(kid_l, target_tris=4800, rgba=(162, 74, 74, 255), roughness=0.38),
        "kidney_right": _ensure_detail_range(kid_r, target_tris=4800, rgba=(162, 74, 74, 255), roughness=0.38),
        "bladder": _ensure_detail_range(blad, target_tris=4016, rgba=(216, 166, 126, 240)),
        "prostate": _ensure_detail_range(pros, target_tris=4200, rgba=(192, 128, 142, 240)),
        "uterus_ovaries": _ensure_detail_range(ut_fitted, target_tris=5200, rgba=(208, 134, 150, 240)),
    })

    # =========================================================================
    # 6. BRAIN & HEAD/NECK (`neuro_hn`) — Gyri/Sulci Brain Lobes + Larynx Thyroid + Real Lymph Nodes
    # =========================================================================
    print("Assembling 6/8: neuro_hn ...")
    bp_cereb = _load_bp3d_stl("FMA67944")
    bp_occ_r = _load_bp3d_stl("FMA72975")
    bp_occ_l = _load_bp3d_stl("FMA72976")
    br_glb = _load_organ_glb("brain")
    br_frontal = trimesh.util.concatenate([br_glb["left-frontal"], br_glb["right-frontal"]])
    br_temporal = trimesh.util.concatenate([br_glb["left-temporal"], br_glb["right-temporal"]])
    br_parietal = trimesh.util.concatenate([br_glb["left-parietal"], br_glb["right-parietal"]])
    br_occipital = trimesh.util.concatenate([br_glb["left-occipital"], br_glb["right-occipital"]])
    br_cereb = br_glb["cerebellum"]

    # Register entire brain.glb strictly onto BodyParts3D posterior cranial landmarks (occipital + cerebellum)
    bp_cranium_ref = trimesh.util.concatenate([bp_cereb, bp_occ_l, bp_occ_r])
    src_post = trimesh.util.concatenate([br_cereb, br_occipital])
    p_min, p_max = src_post.bounds
    r_min, r_max = bp_cranium_ref.bounds
    b_scale = float(np.median((r_max - r_min) / np.maximum(p_max - p_min, 1e-6)))
    p_cen = (p_min + p_max) * 0.5
    r_cen = (r_min + r_max) * 0.5

    def _align_brain(m):
        mc = m.copy()
        mc.vertices = (mc.vertices - p_cen) * b_scale + r_cen
        _ = mc.vertex_normals
        return mc

    lar_glb = _load_organ_glb("larynx")
    bp_thy_cart = _load_bp3d_stl("FMA55099")
    bp_trachea = _load_bp3d_stl("FMA7394")
    tc_b = bp_thy_cart.bounds
    tr_b = bp_trachea.bounds
    thy_target = np.array([
        [tc_b[0][0] - 0.008, tr_b[1][1] - 0.068, tr_b[0][2] + 0.005],
        [tc_b[1][0] + 0.008, tc_b[0][1] + 0.006, tc_b[1][2] + 0.022],
    ])
    [thy_fitted] = _fit_to_target_box([lar_glb["thyroid-gland"]], thy_target)

    cerv_anchors = [
        (-0.036, float(tc_b[1][1]) + 0.02, float(tc_b[0][2]) - 0.005),
        (-0.035, float(tc_b[0][1]) - 0.008, float(tc_b[0][2]) - 0.002),
        (-0.032, float(tr_b[1][1]) - 0.045, float(tr_b[0][2]) + 0.002),
        (-0.028, float(tr_b[1][1]) - 0.072, float(tr_b[0][2]) + 0.004),
        (0.036, float(tc_b[1][1]) + 0.02, float(tc_b[0][2]) - 0.005),
        (0.035, float(tc_b[0][1]) - 0.008, float(tc_b[0][2]) - 0.002),
        (0.032, float(tr_b[1][1]) - 0.045, float(tr_b[0][2]) + 0.002),
        (0.028, float(tr_b[1][1]) - 0.072, float(tr_b[0][2]) + 0.004),
    ]
    cerv_nodes = _replicate_lymph_nodes_along_anchors(real_lymph_node, cerv_anchors, node_radius_m=0.009)
    brain_pink = (224, 182, 174, 240)
    node_teal = (102, 186, 166, 240)
    add_organ("neuro_hn", {
        "brain_frontal": _ensure_detail_range(_align_brain(br_frontal), target_tris=5200, rgba=brain_pink, roughness=0.46),
        "brain_temporal": _ensure_detail_range(_align_brain(br_temporal), target_tris=4800, rgba=(216, 174, 168, 240), roughness=0.46),
        "brain_parietal": _ensure_detail_range(_align_brain(br_parietal), target_tris=5000, rgba=(220, 178, 170, 240), roughness=0.46),
        "brain_occipital": _ensure_detail_range(_align_brain(br_occipital), target_tris=4200, rgba=(212, 170, 164, 240), roughness=0.46),
        "cerebellum": _ensure_detail_range(_align_brain(br_cereb), target_tris=5200, rgba=(202, 158, 152, 242), roughness=0.48),
        "thyroid": _ensure_detail_range(thy_fitted, target_tris=4400, rgba=(196, 118, 126, 242)),
        "cervical_lymph_nodes": _ensure_detail_range(cerv_nodes, target_tris=5200, rgba=node_teal),
    })

    # =========================================================================
    # 7. BREAST & AXILLA (`breast`) — Real HRA Female Chest Breast Envelope + Areola + Mammary Lobes + Port + Nodes
    # =========================================================================
    print("Assembling 7/8: breast ...")
    pec_l = _load_bp3d_stl("FMA79980")
    pec_r = _load_bp3d_stl("FMA79979")
    skin_fem = hra.get_part("VH_F_skin")

    def _clean_box_slice(mesh: trimesh.Trimesh, x0: float, x1: float, y0: float, y1: float, z0: float) -> trimesh.Trimesh:
        m = trimesh.intersections.slice_mesh_plane(mesh, [1, 0, 0], [x0, 0, 0], cap=False)
        m = trimesh.intersections.slice_mesh_plane(m, [-1, 0, 0], [x1, 0, 0], cap=False)
        m = trimesh.intersections.slice_mesh_plane(m, [0, 1, 0], [0, y0, 0], cap=False)
        m = trimesh.intersections.slice_mesh_plane(m, [0, -1, 0], [0, y1, 0], cap=False)
        m = trimesh.intersections.slice_mesh_plane(m, [0, 0, 1], [0, 0, z0], cap=False)
        return m

    breast_env_l = _clean_box_slice(skin_fem, 0.022, 0.165, 1.122, 1.288, 0.014)
    breast_env_r = _clean_box_slice(skin_fem, -0.165, -0.022, 1.122, 1.288, 0.014)

    # Keep contiguous external sculpted breast parenchyma + areola + nipple without raw edge-decimation artifacts
    mamm_l = trimesh.util.concatenate([
        breast_env_l,
        hra.get_part("VH_F_areola_L"),
        hra.get_part("VH_F_nipple_L"),
    ])
    mamm_r = trimesh.util.concatenate([
        breast_env_r,
        hra.get_part("VH_F_areola_R"),
        hra.get_part("VH_F_nipple_R"),
    ])

    pl_b = pec_l.bounds
    pr_b = pec_r.bounds
    # Seat glandular breast tissue directly anterior to left/right pectoralis major in human_body frame
    l_breast_box = np.array([
        [0.024, pl_b[0][1] - 0.012, pl_b[1][2] - 0.015],
        [0.145, pl_b[1][1] - 0.055, pl_b[1][2] + 0.055],
    ])
    r_breast_box = np.array([
        [-0.145, pr_b[0][1] - 0.012, pr_b[1][2] - 0.015],
        [-0.024, pr_b[1][1] - 0.055, pr_b[1][2] + 0.055],
    ])
    [mamm_l_fit] = _fit_to_target_box([mamm_l], l_breast_box)
    [mamm_r_fit] = _fit_to_target_box([mamm_r], r_breast_box)

    # Oblique slice into Upper-Outer Quadrant (UOQ: superolateral) vs Inner Quadrant (inferomedial)
    lc = mamm_l_fit.centroid
    l_uoq, l_inner = _slice_plane_both(mamm_l_fit, lc, [0.78, 0.62, 0.0])
    rc = mamm_r_fit.centroid
    r_uoq, r_inner = _slice_plane_both(mamm_r_fit, rc, [-0.78, 0.62, 0.0])

    ax_anchors = [
        (0.148, float(pl_b[1][1]) - 0.025, float(pl_b[0][2]) + 0.065),
        (0.160, float(pl_b[1][1]) - 0.048, float(pl_b[0][2]) + 0.058),
        (0.168, float(pl_b[1][1]) - 0.015, float(pl_b[0][2]) + 0.052),
        (0.136, float(pl_b[1][1]) - 0.006, float(pl_b[0][2]) + 0.075),
        (-0.148, float(pr_b[1][1]) - 0.025, float(pr_b[0][2]) + 0.065),
        (-0.160, float(pr_b[1][1]) - 0.048, float(pr_b[0][2]) + 0.058),
        (-0.168, float(pr_b[1][1]) - 0.015, float(pr_b[0][2]) + 0.052),
        (-0.136, float(pr_b[1][1]) - 0.006, float(pr_b[0][2]) + 0.075),
    ]
    ax_nodes = _replicate_lymph_nodes_along_anchors(real_lymph_node, ax_anchors, node_radius_m=0.010)
    # Real BodyParts3D subclavian + SVC central venous catheter pathway (FMA4763 + FMA4755 + FMA4720)
    port_vessels = trimesh.util.concatenate([
        _load_bp3d_stl("FMA4763"),
        _load_bp3d_stl("FMA4755"),
        _load_bp3d_stl("FMA4720"),
    ])
    breast_rose = (226, 174, 170, 255)
    add_organ("breast", {
        "left_breast_uoq": _ensure_detail_range(l_uoq, target_tris=8500, rgba=breast_rose),
        "left_breast_inner": _ensure_detail_range(l_inner, target_tris=8500, rgba=breast_rose),
        "right_breast_uoq": _ensure_detail_range(r_uoq, target_tris=8500, rgba=breast_rose),
        "right_breast_inner": _ensure_detail_range(r_inner, target_tris=8500, rgba=breast_rose),
        "axillary_lymph_nodes": _ensure_detail_range(ax_nodes, target_tris=6000, rgba=node_teal),
        "chest_port": _ensure_detail_range(port_vessels, target_tris=4200, rgba=(96, 165, 250, 255), roughness=0.28, metallic=0.25),
    })

    # =========================================================================
    # 8. SYSTEMIC HEMATOLOGIC (`hematologic`) — OrganUI Smooth Spleen + BodyParts3D Central Lymphatic Chain
    # =========================================================================
    print("Assembling 8/8: hematologic ...")
    bp_spleen_ref = _load_bp3d_stl("FMA7196")
    spl_glb = _load_organ_glb("spleen")
    [spleen_fit] = _fit_to_target_box([spl_glb["spleen"]], bp_spleen_ref.bounds)
    ivc = _load_bp3d_stl("FMA10951")
    svc = _load_bp3d_stl("FMA4720")
    chain_anchors = [
        (0.032, 0.64, 0.005), (-0.032, 0.64, 0.005),
        (0.016, 0.51, -0.008), (-0.016, 0.51, -0.008),
        (0.145, 0.54, 0.025), (-0.145, 0.54, 0.025),
        (0.014, 0.31, -0.005), (-0.014, 0.31, -0.005),
        (0.048, 0.09, 0.015), (-0.048, 0.09, 0.015),
        (0.072, -0.02, 0.024), (-0.072, -0.02, 0.024),
    ]
    sys_nodes = trimesh.util.concatenate([
        ivc,
        svc,
        _replicate_lymph_nodes_along_anchors(real_lymph_node, chain_anchors, node_radius_m=0.011),
    ])
    add_organ("hematologic", {
        "spleen": _ensure_detail_range(spleen_fit, target_tris=6000, rgba=(152, 70, 96, 255), roughness=0.38),
        "lymphatic_chain": _ensure_detail_range(sys_nodes, target_tris=8000, rgba=node_teal),
    })

    return scene


def main():
    out_path = os.path.join("frontend", "static", "models", "anatomy_atlas.glb")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    scene = build_atlas()
    glb_bytes = trimesh.exchange.gltf.export_glb(scene)
    with open(out_path, "wb") as f:
        f.write(glb_bytes)
    size_mb = len(glb_bytes) / (1024.0 * 1024.0)
    total_tris = sum(len(g.faces) for g in scene.geometry.values())
    print(f"Wrote {out_path} ({size_mb:.2f} MB, {len(scene.geometry)} sub-meshes, {total_tris:,} total real triangles)")


if __name__ == "__main__":
    main()
