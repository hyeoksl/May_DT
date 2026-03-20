import json
from copy import deepcopy
from pathlib import Path

import yaml


def load_yaml(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def dump_yaml(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")


def dump_json(path: Path, payload: dict | list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def mkdir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def ensure_exists(path: Path, label: str) -> None:
    if not path.exists():
        raise FileNotFoundError(f"{label} not found: {path}")


def map_host_to_container(host_path: Path, workspace_host: Path, workspace_container: str) -> str:
    host_path = host_path.resolve()
    workspace_host = workspace_host.resolve()
    rel = host_path.relative_to(workspace_host)
    return str(Path(workspace_container) / rel)


def map_container_to_host(container_path: str, workspace_host: Path, workspace_container: str) -> Path:
    rel = Path(container_path).relative_to(Path(workspace_container))
    return (workspace_host / rel).resolve()


def build_effective_config(raw_cfg: dict, cfg_path: Path, run_dir: Path) -> dict:
    cfg = deepcopy(raw_cfg)
    paths = cfg.setdefault("paths", {})
    workspace_host = Path(paths["workspace_host"]).resolve()
    workspace_container = paths["workspace_container"]
    output_root_host = Path(paths["output_root"]).resolve()

    scene_usd_host = paths.get("scene_usd_host")
    scene_usd_container = paths.get("scene_usd_container")
    if scene_usd_host:
        scene_usd_host = Path(scene_usd_host).resolve()
        scene_usd_container = scene_usd_container or map_host_to_container(
            scene_usd_host, workspace_host, workspace_container
        )
    elif scene_usd_container:
        scene_usd_host = map_container_to_host(scene_usd_container, workspace_host, workspace_container)
    else:
        raise KeyError("Set either paths.scene_usd_host or paths.scene_usd_container")

    mapping_yaml_host = Path(
        paths.get("mapping_yaml_host", workspace_host / "mapplings/usd_merial_to_radio.yaml")
    ).resolve()

    runtime = {
        "config_path_host": str(cfg_path.resolve()),
        "config_path_container": map_host_to_container(cfg_path.resolve(), workspace_host, workspace_container),
        "workspace_host": str(workspace_host),
        "workspace_container": workspace_container,
        "output_root_host": str(output_root_host),
        "run_dir_host": str(run_dir.resolve()),
        "run_dir_container": map_host_to_container(run_dir.resolve(), workspace_host, workspace_container),
        "logs_dir_host": str((run_dir / "logs").resolve()),
        "logs_dir_container": map_host_to_container((run_dir / "logs").resolve(), workspace_host, workspace_container),
        "scene_usd_host": str(scene_usd_host),
        "scene_usd_container": str(scene_usd_container),
        "mapping_yaml_host": str(mapping_yaml_host),
        "mapping_yaml_container": map_host_to_container(mapping_yaml_host, workspace_host, workspace_container),
    }

    replicator_rel = cfg.get("capture", {}).get("output_rel", "replicator")
    export_rel = cfg.get("export", {}).get("output_rel", "export")
    mitsuba_rel = cfg.get("bridge", {}).get("output_rel", "mitsuba")
    sionna_rel = cfg.get("sionna", {}).get("output_rel", "sionna")

    runtime["artifacts"] = {
        "replicator_dir_host": str((run_dir / replicator_rel).resolve()),
        "replicator_dir_container": map_host_to_container((run_dir / replicator_rel).resolve(), workspace_host, workspace_container),
        "poses_json_host": str((run_dir / replicator_rel / "poses" / "poses.json").resolve()),
        "poses_json_container": map_host_to_container((run_dir / replicator_rel / "poses" / "poses.json").resolve(), workspace_host, workspace_container),
        "capture_manifest_host": str((run_dir / replicator_rel / "capture_manifest.json").resolve()),
        "capture_manifest_container": map_host_to_container((run_dir / replicator_rel / "capture_manifest.json").resolve(), workspace_host, workspace_container),
        "sample_index_host": str((run_dir / replicator_rel / "samples" / "index.json").resolve()),
        "sample_index_container": map_host_to_container((run_dir / replicator_rel / "samples" / "index.json").resolve(), workspace_host, workspace_container),
        "export_dir_host": str((run_dir / export_rel).resolve()),
        "export_dir_container": map_host_to_container((run_dir / export_rel).resolve(), workspace_host, workspace_container),
        "export_mesh_dir_host": str((run_dir / export_rel / "meshes").resolve()),
        "export_mesh_dir_container": map_host_to_container((run_dir / export_rel / "meshes").resolve(), workspace_host, workspace_container),
        "export_manifest_host": str((run_dir / export_rel / "scene_manifest.json").resolve()),
        "export_manifest_container": map_host_to_container((run_dir / export_rel / "scene_manifest.json").resolve(), workspace_host, workspace_container),
        "dataset_manifest_host": str((run_dir / "dataset_manifest.json").resolve()),
        "mitsuba_dir_host": str((run_dir / mitsuba_rel).resolve()),
        "mitsuba_xml_host": str((run_dir / mitsuba_rel / "scene.xml").resolve()),
        "radio_map_host": str((run_dir / mitsuba_rel / "radio_material_map.json").resolve()),
        "scene_build_manifest_host": str((run_dir / mitsuba_rel / "scene_build_manifest.json").resolve()),
        "sionna_dir_host": str((run_dir / sionna_rel).resolve()),
        "sionna_csi_dir_host": str((run_dir / sionna_rel / "csi").resolve()),
        "sionna_summary_host": str((run_dir / sionna_rel / "csi" / "summary.json").resolve()),
    }

    cfg["runtime"] = runtime
    return cfg
