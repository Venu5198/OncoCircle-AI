"""Build OncoCircle AI's Female Full-Body Outer Skin GLB (`frontend/static/models/female_skin.glb`)
from real sculpted Human Reference Atlas Visible Human Female anatomy (`VH_F_skin` + areola/nipple).

Normalized to Y-up height 2.0 centered at X=0, Y in [-1.0, +1.0], facing +Z so it aligns directly
onto `human_body.glb`'s internal skeleton, organs, and vessels in `bodymap3d.js`.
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


def build_female_skin_glb(out_path: str = "frontend/static/models/female_skin.glb") -> None:
    hra = FemaleAtlasLoader()
    skin = hra.get_part("VH_F_skin")
    areola_l = hra.get_part("VH_F_areola_L")
    nipple_l = hra.get_part("VH_F_nipple_L")
    areola_r = hra.get_part("VH_F_areola_R")
    nipple_r = hra.get_part("VH_F_nipple_R")

    # Clean & decimate outer body shell for crisp WebGL performance (~34k tris)
    skin.update_faces(skin.nondegenerate_faces())
    skin.update_faces(skin.unique_faces())
    if len(skin.faces) > 34000:
        dec = skin.simplify_quadric_decimation(face_count=34000)
        if len(dec.faces) >= 20000 and float(np.linalg.norm(dec.extents)) <= float(np.linalg.norm(skin.extents)) * 1.05:
            skin = dec

    def _dec(m: trimesh.Trimesh, n: int) -> trimesh.Trimesh:
        mc = m.copy()
        mc.update_faces(mc.nondegenerate_faces())
        if len(mc.faces) > n:
            d = mc.simplify_quadric_decimation(face_count=n)
            if len(d.faces) >= 400:
                mc = d
        return mc

    combined = trimesh.util.concatenate([
        skin,
        _dec(areola_l, 900),
        _dec(nipple_l, 500),
        _dec(areola_r, 900),
        _dec(nipple_r, 500),
    ])

    # Normalize to standing height 2.0, X=0, Y in [-1.0, +1.0], Z centered
    b_min, b_max = combined.bounds
    size = np.maximum(b_max - b_min, 1e-6)
    center = (b_min + b_max) * 0.5
    scale = 2.0 / float(size[1])
    combined.vertices = (combined.vertices - center) * scale
    combined.merge_vertices()
    _ = combined.vertex_normals

    mat = trimesh.visual.material.PBRMaterial(
        baseColorFactor=[0.84, 0.78, 0.75, 1.0],
        roughnessFactor=0.58,
        metallicFactor=0.02,
    )
    combined.visual = trimesh.visual.TextureVisuals(material=mat)

    scene = trimesh.Scene()
    scene.graph.update(frame_to="skin", frame_from="world")
    scene.add_geometry(combined, node_name="female_skin", geom_name="female_skin", parent_node_name="skin")

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    glb_bytes = trimesh.exchange.gltf.export_glb(scene)
    with open(out_path, "wb") as f:
        f.write(glb_bytes)
    mb = len(glb_bytes) / (1024.0 * 1024.0)
    print(f"Wrote {out_path} ({mb:.2f} MB, {len(combined.faces):,} tris, bounds={combined.bounds.round(3).tolist()})")


if __name__ == "__main__":
    build_female_skin_glb()
