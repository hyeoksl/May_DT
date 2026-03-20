import argparse
import hashlib
import os
import shlex
import subprocess
import sys
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from common import build_effective_config, dump_json, dump_yaml, ensure_exists, load_yaml, mkdir


@dataclass
class StepResult:
    name: str
    command: str
    returncode: int
    started_at: str
    finished_at: str
    stdout_log: str
    stderr_log: str


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run_cmd(
    cmd: list[str],
    step_name: str,
    logs_dir: Path,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    fail_fast: bool = True,
) -> StepResult:
    mkdir(logs_dir)
    started = now_iso()
    stdout_log = logs_dir / f"{step_name}.stdout.log"
    stderr_log = logs_dir / f"{step_name}.stderr.log"

    with stdout_log.open("w", encoding="utf-8") as out, stderr_log.open("w", encoding="utf-8") as err:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            env=env,
            stdout=out,
            stderr=err,
            text=True,
        )

    result = StepResult(
        name=step_name,
        command=shlex.join(cmd),
        returncode=proc.returncode,
        started_at=started,
        finished_at=now_iso(),
        stdout_log=str(stdout_log),
        stderr_log=str(stderr_log),
    )
    if proc.returncode != 0 and fail_fast:
        raise RuntimeError(
            f"Step '{step_name}' failed with exit code {proc.returncode}. "
            f"See {stdout_log} and {stderr_log}."
        )
    return result


def docker_exec_cmd(container_name: str, inner_cmd: str) -> list[str]:
    return ["docker", "exec", container_name, "bash", "-lc", inner_cmd]


def build_isaac_inner_cmd(
    workspace_container: str,
    python_launcher: str,
    script_path: str,
    config_path: str,
    extra_candidates: list[str] | None = None,
) -> str:
    candidates = [python_launcher]
    candidates.extend(extra_candidates or [])
    candidates.extend(["./python.sh", "/isaac-sim/python.sh", "/isaac-sim/kit/python/bin/python3"])

    checked = []
    checks = []
    for candidate in candidates:
        if candidate in checked:
            continue
        checked.append(candidate)
        quoted = shlex.quote(candidate)
        if "/" in candidate:
            checks.append(
                f'if [ -x {quoted} ]; then ISAAC_PY={quoted}; '
                f'elif [ -f {quoted} ]; then ISAAC_PY={quoted}; fi'
            )
        else:
            checks.append(f'if command -v {quoted} >/dev/null 2>&1; then ISAAC_PY=$(command -v {quoted}); fi')

    checked_display = ", ".join(checked)
    check_chain = "; ".join(f'if [ -z "$ISAAC_PY" ]; then {check}; fi' for check in checks)
    return (
        f"cd {shlex.quote(workspace_container)} && "
        "ISAAC_PY=''; "
        + check_chain
        + "; "
        + f'if [ -z "$ISAAC_PY" ]; then echo \'No Isaac Python launcher found. Checked: {checked_display}\' >&2; exit 127; fi; '
        + f'exec "$ISAAC_PY" {shlex.quote(script_path)} --config {shlex.quote(config_path)}'
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    args = parser.parse_args()

    cfg_path = Path(args.config).resolve()
    raw_cfg = load_yaml(cfg_path)

    scene_name = raw_cfg["scene_name"]
    output_root = Path(raw_cfg["paths"]["output_root"]).resolve()
    workspace_host = Path(raw_cfg["paths"]["workspace_host"]).resolve()
    workspace_container = raw_cfg["paths"]["workspace_container"]
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir = output_root / scene_name / run_id
    logs_dir = run_dir / "logs"
    mkdir(run_dir)
    mkdir(logs_dir)

    cfg = build_effective_config(raw_cfg, cfg_path, run_dir)
    runtime = cfg["runtime"]
    artifacts = runtime["artifacts"]

    ensure_exists(Path(runtime["scene_usd_host"]), "USD scene")
    ensure_exists(Path(runtime["mapping_yaml_host"]), "Radio material mapping")

    bridge_script = workspace_host / cfg["host"]["bridge_script"]
    sionna_script = workspace_host / cfg["host"]["sionna_script"]
    ensure_exists(bridge_script, "Bridge script")
    ensure_exists(sionna_script, "Sionna script")

    container_name = cfg["docker"]["container_name"]
    python_sh = cfg["isaac"]["python_sh"]
    capture_script = cfg["isaac"]["capture_script"]
    export_script = cfg["isaac"]["export_script"]
    python_candidates = cfg["isaac"].get("python_candidates", [])
    isaac_env = {key: str(value) for key, value in cfg["isaac"].get("env", {}).items()}
    fail_fast = cfg.get("options", {}).get("fail_fast", True)

    effective_cfg_path = run_dir / "effective_config.yaml"
    dump_yaml(effective_cfg_path, cfg)

    manifest = {
        "scene_name": scene_name,
        "run_id": run_id,
        "created_at": now_iso(),
        "config_path": str(cfg_path),
        "config_sha256": sha256_file(cfg_path),
        "effective_config_path": str(effective_cfg_path),
        "scene_usd_host": runtime["scene_usd_host"],
        "scene_usd_container": runtime["scene_usd_container"],
        "steps": [],
        "artifacts": runtime["artifacts"],
        "status": "running",
    }

    try:
        if not cfg.get("options", {}).get("skip_capture", False):
            inner = build_isaac_inner_cmd(
                workspace_container=workspace_container,
                python_launcher=python_sh,
                script_path=capture_script,
                config_path=runtime["run_dir_container"] + "/effective_config.yaml",
                extra_candidates=python_candidates,
            )
            manifest["steps"].append(
                asdict(
                    run_cmd(
                        docker_exec_cmd(container_name, inner),
                        "capture",
                        logs_dir,
                        env={**os.environ, **isaac_env},
                        fail_fast=fail_fast,
                    )
                )
            )
            ensure_exists(Path(artifacts["poses_json_host"]), "Capture poses JSON")
            ensure_exists(Path(artifacts["capture_manifest_host"]), "Capture manifest")
            ensure_exists(Path(artifacts["sample_index_host"]), "Capture sample index")

        if not cfg.get("options", {}).get("skip_export", False):
            inner = build_isaac_inner_cmd(
                workspace_container=workspace_container,
                python_launcher=python_sh,
                script_path=export_script,
                config_path=runtime["run_dir_container"] + "/effective_config.yaml",
                extra_candidates=python_candidates,
            )
            manifest["steps"].append(
                asdict(
                    run_cmd(
                        docker_exec_cmd(container_name, inner),
                        "export_scene",
                        logs_dir,
                        env={**os.environ, **isaac_env},
                        fail_fast=fail_fast,
                    )
                )
            )
            ensure_exists(Path(artifacts["export_manifest_host"]), "Export scene manifest")

        if not cfg.get("options", {}).get("skip_bridge", False):
            manifest["steps"].append(
                asdict(
                    run_cmd(
                        [sys.executable, str(bridge_script), "--config", str(effective_cfg_path)],
                        "build_mitsuba",
                        logs_dir,
                        cwd=workspace_host,
                        fail_fast=fail_fast,
                    )
                )
            )

        if not cfg.get("options", {}).get("skip_raytrace", False):
            manifest["steps"].append(
                asdict(
                    run_cmd(
                        [sys.executable, str(sionna_script), "--config", str(effective_cfg_path)],
                        "raytrace",
                        logs_dir,
                        cwd=workspace_host,
                        fail_fast=fail_fast,
                    )
                )
            )

        manifest["status"] = "completed"
        dump_json(
            Path(artifacts["dataset_manifest_host"]),
            {
                "scene_name": scene_name,
                "run_id": run_id,
                "effective_config_path": str(effective_cfg_path),
                "capture_manifest": artifacts["capture_manifest_host"],
                "sample_index": artifacts["sample_index_host"],
                "poses_json": artifacts["poses_json_host"],
                "export_manifest": artifacts["export_manifest_host"],
                "mitsuba_xml": artifacts["mitsuba_xml_host"],
                "radio_material_map": artifacts["radio_map_host"],
                "sionna_summary": artifacts["sionna_summary_host"],
            },
        )
    except Exception as exc:
        manifest["status"] = "failed"
        manifest["error"] = str(exc)
        raise
    finally:
        dump_json(run_dir / "run_manifest.json", manifest)


if __name__ == "__main__":
    main()
