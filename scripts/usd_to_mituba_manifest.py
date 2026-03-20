import argparse
import html
import json
from pathlib import Path

from common import dump_json, ensure_exists, load_yaml, mkdir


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
    for mesh in meshes:
        shape_id = html.escape(mesh["id"], quote=True)
        filename = html.escape(mesh["obj_relpath"], quote=True)
        bsdf_id = html.escape(f"{mesh['id']}_bsdf", quote=True)
        lines.extend(
            [
                f'  <shape type="obj" id="{shape_id}">',
                f'    <string name="filename" value="{filename}"/>',
                f'    <bsdf type="diffuse" id="{bsdf_id}"/>',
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
        meshes.append(mesh)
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
