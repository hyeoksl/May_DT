import argparse
import re
from pathlib import Path

from common import dump_json, load_yaml, mkdir


def _safe_name(value: str) -> str:
    normalized = re.sub(r"[^A-Za-z0-9_]+", "_", value.strip("/"))
    return normalized or "mesh"


def _extract_semantics(prim) -> list[str]:
    labels = []
    for prop_name in prim.GetPropertyNames():
        if "semantic" not in prop_name.lower():
            continue
        attr = prim.GetAttribute(prop_name)
        if not attr:
            continue
        value = attr.Get()
        if isinstance(value, str):
            labels.append(value)
        elif isinstance(value, (tuple, list)):
            labels.extend(str(item) for item in value)
    return sorted({label for label in labels if label})


def _extract_material_info(prim, UsdShade) -> dict:
    material, _ = UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial()
    if material and material.GetPrim().IsValid():
        material_prim = material.GetPrim()
        return {
            "material_path": str(material_prim.GetPath()),
            "material_name": material_prim.GetName(),
        }
    return {
        "material_path": None,
        "material_name": None,
    }


def _write_obj(mesh, xform_cache, target_path: Path) -> bool:
    points = mesh.GetPointsAttr().Get()
    face_counts = mesh.GetFaceVertexCountsAttr().Get()
    face_indices = mesh.GetFaceVertexIndicesAttr().Get()
    if not points or not face_counts or not face_indices:
        return False

    xform = xform_cache.GetLocalToWorldTransform(mesh.GetPrim())
    target_path.parent.mkdir(parents=True, exist_ok=True)
    with target_path.open("w", encoding="utf-8") as handle:
        handle.write("# Exported from USD mesh\n")
        for point in points:
            world = xform.Transform(point)
            handle.write(f"v {world[0]} {world[1]} {world[2]}\n")

        cursor = 0
        for face_size in face_counts:
            face = [int(face_indices[cursor + offset]) + 1 for offset in range(face_size)]
            cursor += face_size
            if len(face) < 3:
                continue
            for tri_index in range(1, len(face) - 1):
                handle.write(f"f {face[0]} {face[tri_index]} {face[tri_index + 1]}\n")
    return True


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    args = parser.parse_args()

    cfg = load_yaml(Path(args.config))
    runtime = cfg["runtime"]

    from isaacsim import SimulationApp

    simulation_app = SimulationApp({"headless": True})

    import omni
    from pxr import Usd, UsdGeom, UsdShade

    ctx = omni.usd.get_context()
    if not ctx.open_stage(runtime["scene_usd_container"]):
        raise RuntimeError(f"Failed to open stage: {runtime['scene_usd_container']}")
    for _ in range(120):
        simulation_app.update()
        if ctx.get_stage() is not None:
            break

    stage = ctx.get_stage()
    if stage is None:
        raise RuntimeError("USD stage is unavailable")

    export_dir = mkdir(Path(runtime["artifacts"]["export_dir_container"]))
    mesh_dir = mkdir(Path(runtime["artifacts"]["export_mesh_dir_container"]))
    root_prim_path = cfg.get("export", {}).get("root_prim", "/World")
    root_prim = stage.GetPrimAtPath(root_prim_path)
    if not root_prim or not root_prim.IsValid():
        raise RuntimeError(f"Export root prim does not exist: {root_prim_path}")

    xform_cache = UsdGeom.XformCache()
    meshes = []
    for prim in Usd.PrimRange(root_prim):
        if not prim.IsA(UsdGeom.Mesh):
            continue
        mesh = UsdGeom.Mesh(prim)
        mesh_id = _safe_name(str(prim.GetPath()))
        obj_path = mesh_dir / f"{mesh_id}.obj"
        exported = _write_obj(mesh, xform_cache, obj_path)
        meshes.append(
            {
                "id": mesh_id,
                "prim_path": str(prim.GetPath()),
                "obj_path": str(obj_path),
                "obj_relpath": str(obj_path.relative_to(export_dir)),
                "exported": exported,
                "semantic_labels": _extract_semantics(prim),
                **_extract_material_info(prim, UsdShade),
            }
        )

    dump_json(
        Path(runtime["artifacts"]["export_manifest_container"]),
        {
            "scene_name": cfg["scene_name"],
            "scene_usd": runtime["scene_usd_host"],
            "root_prim": root_prim_path,
            "mesh_count": len(meshes),
            "export_root": str(export_dir),
            "mesh_dir": str(mesh_dir),
            "meshes": meshes,
        },
    )
    simulation_app.close()


if __name__ == "__main__":
    main()
