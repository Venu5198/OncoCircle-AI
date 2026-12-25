"""Build OncoCircle AI's Complete Female 3D Body GLB (`frontend/static/models/female_body.glb`)
strictly from real sculpted Human Reference Atlas Visible Human Female anatomy (`atlas-female.json`):
  - `skin`     : VH_F_skin + areola + nipple
  - `skeleton` : matching VH_F female skull, spine, ribs/clavicles/sternum, pelvis, arms/hands, legs/feet
  - `organs`   : matching VH_F lungs, bronchi, heart, liver, gallbladder, stomach, colon, intestines, kidneys, bladder, uterus/ovaries
  - `vessels`  : matching VH_F aorta + pulmonary + vena cava trunk vessels

Every layer shares one unified transformation (Y-up height 2.0, X centered at 0, facing +Z),
ensuring zero bone/limb protrusion across every X-Ray slider value (0% to 100%).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import numpy as np
import trimesh

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.build_anatomy_atlas import FemaleAtlasLoader  # noqa: E402


def _simplify_cap(mesh: trimesh.Trimesh, max_faces: int, min_faces: int = 350) -> trimesh.Trimesh:
    m = mesh.copy()
    m.update_faces(m.nondegenerate_faces())
    m.update_faces(m.unique_faces())
    if len(m.faces) > max_faces:
        dec = m.simplify_quadric_decimation(face_count=max_faces)
        orig_span = float(np.linalg.norm(m.extents))
        dec_span = float(np.linalg.norm(dec.extents))
        if len(dec.faces) >= min_faces and dec_span <= orig_span * 1.06:
            m = dec
    return m


def _combine_parts(hra: FemaleAtlasLoader, part_ids: list[str], max_faces: int) -> trimesh.Trimesh | None:
    meshes = []
    for pid in part_ids:
        try:
            m = hra.get_part(pid)
            if len(m.faces) > 0:
                meshes.append(m)
        except Exception:
            continue
    if not meshes:
        return None
    combo = trimesh.util.concatenate(meshes)
    return _simplify_cap(combo, max_faces=max_faces)


def build_female_body_glb(out_path: str = "frontend/static/models/female_body.glb") -> None:
    hra = FemaleAtlasLoader()
    parts = hra.meta.get("parts", [])

    # 1. Sculpted Female Outer Skin
    skin_raw = _simplify_cap(hra.get_part("VH_F_skin"), max_faces=28000, min_faces=18000)
    skin_mesh = trimesh.util.concatenate([
        skin_raw,
        _simplify_cap(hra.get_part("VH_F_areola_L"), 700, 200),
        _simplify_cap(hra.get_part("VH_F_nipple_L"), 400, 150),
        _simplify_cap(hra.get_part("VH_F_areola_R"), 700, 200),
        _simplify_cap(hra.get_part("VH_F_nipple_R"), 400, 150),
    ])

    # Shared standing normalization computed strictly from VH_F_skin
    b_min, b_max = skin_mesh.bounds
    size = np.maximum(b_max - b_min, 1e-6)
    center = (b_min + b_max) * 0.5
    scale = 2.0 / float(size[1])

    def _norm(m: trimesh.Trimesh, rgba=(220, 210, 200, 255), rough=0.55) -> trimesh.Trimesh:
        mc = m.copy()
        mc.vertices = (mc.vertices - center) * scale
        mc.merge_vertices()
        _ = mc.vertex_normals
        mat = trimesh.visual.material.PBRMaterial(
            baseColorFactor=[rgba[0] / 255.0, rgba[1] / 255.0, rgba[2] / 255.0, rgba[3] / 255.0],
            roughnessFactor=rough,
            metallicFactor=0.02,
        )
        mc.visual = trimesh.visual.TextureVisuals(material=mat)
        return mc

    scene = trimesh.Scene()
    for sys_grp in ("skin", "skeleton", "organs", "vessels"):
        scene.graph.update(frame_to=sys_grp, frame_from="world")

    scene.add_geometry(_norm(skin_mesh, (230, 207, 193, 255), 0.52), node_name="female_skin", geom_name="female_skin", parent_node_name="skin")

    # 2. Matching Visible Human Female Skeleton grouped cleanly by anatomical region
    skip_skel_words = ("tooth", "gingiva", "molar", "incisor", "premolar", "canine", "ligament", "enthesis", "meniscus", "perichond", "cartilage", "sesamoid", "alveolar")
    skel_buckets: dict[str, list[str]] = {
        "ribs_sternum": [],
        "spine": [],
        "pelvis": [],
        "skull": [],
        "arms_hands": [],
        "legs_feet": [],
    }
    for p in parts:
        if p.get("system") != "skeletal":
            continue
        pid = p["id"]
        pname = (p.get("name") or pid).lower()
        if any(w in pname for w in skip_skel_words):
            continue
        if any(w in pname for w in ("rib", "sternum", "xiphoid", "clavicle", "manubrium")):
            skel_buckets["ribs_sternum"].append(pid)
        elif any(w in pname for w in ("vertebra", "sacrum", "coccyx")):
            skel_buckets["spine"].append(pid)
        elif any(w in pname for w in ("ilium", "ischium", "pubis", "pelvis", "acetabul")):
            skel_buckets["pelvis"].append(pid)
        elif any(w in pname for w in ("femur", "tibia", "fibula", "patella", "calcaneus", "talus", "metatars", "tarsal", "toe", "cuboid", "navicular", "cuneiform", "fibularis")):
            skel_buckets["legs_feet"].append(pid)
        elif any(w in pname for w in ("humerus", "radius", "ulna", "scapula", "metacarp", "carpal", "finger", "thumb", "lunate", "capitate", "hamate", "scaphoid", "triquet", "trapezi", "pisiform")):
            skel_buckets["arms_hands"].append(pid)
        else:
            skel_buckets["skull"].append(pid)

    skel_caps = {"ribs_sternum": 6500, "spine": 5500, "pelvis": 4500, "skull": 4500, "arms_hands": 6500, "legs_feet": 6500}
    for grp_name, pids in skel_buckets.items():
        m = _combine_parts(hra, pids, max_faces=skel_caps[grp_name])
        if m is not None and len(m.faces) > 0:
            scene.add_geometry(_norm(m, (238, 232, 220, 255), 0.62), node_name=grp_name, geom_name=grp_name, parent_node_name="skeleton")

    # 3. Matching Visible Human Female Internal Organs
    organ_defs: dict[str, tuple[list[str], int, tuple[int, int, int, int]]] = {
        "lung_l": ([p["id"] for p in parts if p.get("system") == "respiratory" and ("left_" in p["id"].lower() or "_l" in p["id"].lower() or "lingula" in p["id"].lower()) and "bronch" not in p["id"].lower() and "cartilage" not in p["id"].lower()], 2800, (217, 138, 156, 255)),
        "lung_r": ([p["id"] for p in parts if p.get("system") == "respiratory" and ("right_" in p["id"].lower() or "_r" in p["id"].lower()) and "bronch" not in p["id"].lower() and "cartilage" not in p["id"].lower()], 2800, (217, 138, 156, 255)),
        "bronchi": (["VH_F_trachea", "VH_F_carina", "VH_F_right_main_bronchus", "VH_F_left_main_bronchus"], 1800, (207, 216, 227, 255)),
        "heart": (["VH_F_left_ventricle", "VH_F_right_ventricle", "VH_F_left_cardiac_atrium", "VH_F_right_cardiac_atrium", "VH_F_interventricular_septum"], 2200, (194, 65, 76, 255)),
        "liver": ([p["id"] for p in parts if p.get("system") == "digestive" and any(w in p["id"].lower() for w in ("segment", "quadrate_lobe", "caudate_lobe", "diaphragmatic_surface_of_liver"))], 2600, (158, 71, 71, 255)),
        "gallbladder": (["VH_F_gallbladder"], 900, (77, 148, 88, 255)),
        "stomach": (["G_FJ2564", "G_FJ2563"], 2000, (212, 132, 124, 255)),
        "colon": (["VH_F_ascending_colon", "VH_F_hepatic_flexure_of_colon", "VH_F_transverse_colon", "VH_F_splenic_flexure_of_colon", "VH_F_descending_colon", "VH_F_sigmoid_colon", "VH_F_caecum", "VH_F_rectum"], 3200, (204, 146, 132, 255)),
        "small_intestine": (["VH_F_duodenum_superior", "VH_F_duodenum_descending", "VH_F_duodenum_horizontal", "VH_F_duodenum_ascending", "VH_F_jejenum", "VH_F_ileum", "VH_F_ileum_terminal"], 2800, (222, 165, 145, 255)),
        "kidney_l": (["VH_F_outer_cortex_of_kidney_L", "VH_F_hilum_of_kidney_L"], 1200, (162, 74, 74, 255)),
        "kidney_r": (["VH_F_outer_cortex_of_kidney_R", "VH_F_hilum_of_kidney_R"], 1200, (162, 74, 74, 255)),
        "bladder": (["VH_F_fundus_of_urinary_bladder_dome", "VH_F_fundus_of_urinary_bladder_base", "VH_F_urinary_bladder_neck_smooth_muscle"], 1200, (216, 166, 126, 255)),
        "uterus_ovaries": (["VH_F_body_of_uterus", "VH_F_fundus_of_uterus", "VH_F_cervix", "VH_F_anterior_wall_of_uterus", "VH_F_posterior_wall_of_uterus", "VH_F_left_ovary", "VH_F_right_ovary", "VH_F_ampulla_of_uterine_tube_L", "VH_F_ampulla_of_uterine_tube_R"], 1800, (208, 134, 150, 255)),
    }
    for org_name, (pids, cap, rgba) in organ_defs.items():
        m = _combine_parts(hra, pids, max_faces=cap)
        if m is not None and len(m.faces) > 0:
            scene.add_geometry(_norm(m, rgba, 0.42), node_name=org_name, geom_name=org_name, parent_node_name="organs")

    # 4. Matching Visible Human Female Trunk Vessels
    aorta_m = _combine_parts(hra, [
        "VH_F_ascending_aorta", "VH_F_aortic_arch", "VH_F_descending_aorta_a", "VH_F_descending_aorta_b",
        "VH_F_brachiocephalic_artery_a", "VH_F_brachiocephalic_artery_b",
        "VH_F_left_subclavian_artery_a", "VH_F_left_subclavian_artery_b",
        "VH_F_pulmonary_trunk", "VH_F_pulmonary_artery_L", "VH_F_pulmonary_artery_R",
    ], max_faces=2000)
    if aorta_m is not None and len(aorta_m.faces) > 0:
        scene.add_geometry(_norm(aorta_m, (210, 56, 72, 255), 0.36), node_name="aorta", geom_name="aorta", parent_node_name="vessels")

    veins_m = _combine_parts(hra, [
        "VH_F_superior_vena_cava", "VH_F_inferior_vena_cava_a", "VH_F_inferior_vena_cava_b",
        "VH_F_left_common_iliac_vein", "VH_F_right_common_iliac_vein",
    ], max_faces=1800)
    if veins_m is not None and len(veins_m.faces) > 0:
        scene.add_geometry(_norm(veins_m, (59, 130, 214, 255), 0.36), node_name="veins_thorax", geom_name="veins_thorax", parent_node_name="vessels")

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    glb_bytes = trimesh.exchange.gltf.export_glb(scene)
    with open(out_path, "wb") as f:
        f.write(glb_bytes)
    mb = len(glb_bytes) / (1024.0 * 1024.0)
    total_tris = sum(len(g.faces) for g in scene.geometry.values())
    print(f"Wrote {out_path} ({mb:.2f} MB, {len(scene.geometry)} parts, {total_tris:,} tris)")


if __name__ == "__main__":
    build_female_body_glb()
