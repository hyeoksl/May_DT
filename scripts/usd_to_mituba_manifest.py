import argparse
import html
import json
from pathlib import Path

from common import dump_json, ensure_exists, load_yaml, map_container_to_host, mkdir


RADIO_MATERIAL_PRESETS = {
    "itu_concrete": {
        "relative_permittivity": 5.24,
        "conductivity": 0.0462,
    },
    "itu_glass": {
        "relative_permittivity": 6.27,
        "conductivity": 0.0043,
    },
    "itu_metal": {
        "relative_permittivity": 1.0,
        "conductivity": 10000000.0,
    },
    "itu_wood": {
        "relative_permittivity": 1.99,
        "conductivity": 0.0047,
    },
    "itu_plastic": {
        "relative_permittivity": 2.56,
        "conductivity": 0.0002,
    },
    "itu_drywall": {
        "relative_permittivity": 2.94,
        "conductivity": 0.0116,
    },
}


def _material_ref_name(radio_material: str) -> str:
    return f"mat-{radio_material}"


def _match_rule(mesh: dict, rules: list[dict]) -> str | None:
    material_name = (mesh.get("material_name") or "").lower()
    semantic_labels = [label.lower() for label in mesh.get("semantic_labels", [])]
    prim_path = (mesh.get("prim_path") or "").lower()

    for rule in rules:
        material_terms = [value.lower() for value in rule.get("match_material_name", [])]
        if material_terms and any(term in material_name for term in material_terms):
            return rule["radio"]

        semantic_terms = [value.lower() for value in rule.get("match_semantic_label", [])]
        if semantic_terms and any(term in semantic_labels for term in semantic_terms):
            return rule["radio"]

        prim_terms = [value.lower() for value in rule.get("match_prim_path", [])]
        if prim_terms and any(term in prim_path for term in prim_terms):
            return rule["radio"]
    return None


def _scene_xml(meshes: list[dict]) -> str:
    lines = ['<scene version="3.0.0">']
    emitted_materials = set()
    for mesh in meshes:
        radio_material = mesh["radio_material"]
        if radio_material in emitted_materials:
            continue
        emitted_materials.add(radio_material)
        preset = RADIO_MATERIAL_PRESETS.get(radio_material, RADIO_MATERIAL_PRESETS["itu_concrete"])
        lines.extend(
            [
                f'  <bsdf type="radio-material" id="{html.escape(_material_ref_name(radio_material), quote=True)}">',
                f'    <float name="relative_permittivity" value="{preset["relative_permittivity"]}"/>',
                f'    <float name="conductivity" value="{preset["conductivity"]}"/>',
                "  </bsdf>",
            ]
        )

    for mesh in meshes:
        shape_id = html.escape(mesh["id"], quote=True)
        filename = html.escape(mesh["obj_path"], quote=True)
        material_ref = html.escape(_material_ref_name(mesh["radio_material"]), quote=True)
        lines.extend(
            [
                f'  <shape type="obj" id="{shape_id}">',
                f'    <string name="filename" value="{filename}"/>',
                f'    <ref id="{material_ref}"/>',
                "  </shape>",
            ]
        )
    lines.append("</scene>")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    args = parser.parse_args()

    cfg = load_yaml(Path(args.config))
    runtime = cfg["runtime"]
    artifacts = runtime["artifacts"]
    workspace_host = Path(runtime["workspace_host"])
    workspace_container = runtime["workspace_container"]

    export_manifest_path = Path(artifacts["export_manifest_host"])
    ensure_exists(export_manifest_path, "Export manifest")
    export_manifest = json.loads(export_manifest_path.read_text(encoding="utf-8"))

    mapping = load_yaml(Path(runtime["mapping_yaml_host"]))
    mkdir(Path(artifacts["mitsuba_dir_host"]))

    meshes = []
    radio_map = {}
    for mesh in export_manifest["meshes"]:
        if not mesh.get("exported"):
            continue
        radio_name = _match_rule(mesh, mapping.get("rules", [])) or mapping.get("default", "concrete")
        radio_name = f"itu_{radio_name.removeprefix('itu_')}"
        mesh_for_xml = dict(mesh)
        obj_path = Path(mesh["obj_path"])
        if str(obj_path).startswith(workspace_container):
            obj_path = map_container_to_host(str(obj_path), workspace_host, workspace_container)
        mesh_for_xml["obj_path"] = str(obj_path)
        mesh_for_xml["radio_material"] = radio_name
        meshes.append(mesh_for_xml)
        radio_map[mesh["id"]] = radio_name

    if not meshes:
        raise RuntimeError("No exported meshes were available for Mitsuba scene creation")

    mitsuba_xml = Path(artifacts["mitsuba_xml_host"])
    mitsuba_xml.write_text(_scene_xml(meshes), encoding="utf-8")
    dump_json(Path(artifacts["radio_map_host"]), radio_map)
    dump_json(
        Path(artifacts["scene_build_manifest_host"]),
        {
            "source_export_manifest": str(export_manifest_path),
            "mesh_count": len(meshes),
            "mitsuba_xml": str(mitsuba_xml),
            "radio_material_map": radio_map,
        },
    )


if __name__ == "__main__":
    main()
