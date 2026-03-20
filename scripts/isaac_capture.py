import argparse
from pathlib import Path

from common import dump_json, load_yaml, mkdir


def _load_stage(omni, simulation_app, stage_path: str) -> None:
    ctx = omni.usd.get_context()
    if not ctx.open_stage(stage_path):
        raise RuntimeError(f"Failed to open stage: {stage_path}")
    for _ in range(120):
        simulation_app.update()
        if ctx.get_stage() is not None:
            return
    raise RuntimeError(f"Stage did not finish loading: {stage_path}")


def _ensure_xform(stage, prim_path: str, UsdGeom):
    prim = stage.GetPrimAtPath(prim_path)
    if prim and prim.IsValid():
        return prim
    return UsdGeom.Xform.Define(stage, prim_path).GetPrim()


def _set_pose(stage, prim_path: str, position, quat_wxyz, UsdGeom, Gf) -> None:
    prim = stage.GetPrimAtPath(prim_path)
    if not prim or not prim.IsValid():
        raise RuntimeError(f"Prim does not exist: {prim_path}")
    xformable = UsdGeom.Xformable(prim)
    xformable.ClearXformOpOrder()
    xformable.AddTranslateOp().Set(Gf.Vec3d(*position))
    xformable.AddOrientOp().Set(Gf.Quatd(quat_wxyz[0], quat_wxyz[1], quat_wxyz[2], quat_wxyz[3]))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    args = parser.parse_args()

    cfg = load_yaml(Path(args.config))
    runtime = cfg["runtime"]
    capture_cfg = cfg["capture"]

    from isaacsim import SimulationApp

    simulation_app = SimulationApp({"headless": True})

    import numpy as np
    import omni
    import omni.kit.commands
    import omni.replicator.core as rep
    from pxr import Gf, UsdGeom

    _load_stage(omni, simulation_app, runtime["scene_usd_container"])
    stage = omni.usd.get_context().get_stage()

    sensors_root = capture_cfg.get("sensors_root", "/World/Sensors")
    _ensure_xform(stage, sensors_root, UsdGeom)

    camera_cfg = capture_cfg["camera"]
    camera_path = camera_cfg.get("prim_path", f"{sensors_root}/Camera")
    if not stage.GetPrimAtPath(camera_path):
        UsdGeom.Camera.Define(stage, camera_path)

    camera_rp = rep.create.render_product(camera_path, camera_cfg["resolution"])
    writer = rep.WriterRegistry.get("BasicWriter")
    output_dir = mkdir(Path(runtime["artifacts"]["replicator_dir_container"]))
    writer.initialize(
        output_dir=str(output_dir / "rgb"),
        rgb=True,
        distance_to_camera=True,
        semantic_segmentation=True,
        colorize_semantic_segmentation=True,
    )
    writer.attach([camera_rp])

    lidar_cfg = capture_cfg["lidar"]
    _, lidar = omni.kit.commands.execute(
        "IsaacSensorCreateRtxLidar",
        path=lidar_cfg.get("prim_path", f"{sensors_root}/Lidar"),
        parent=None,
        config=lidar_cfg["profile"],
        translation=tuple(lidar_cfg.get("initial_translation", [0.0, 0.0, 0.0])),
        orientation=Gf.Quatd(1, 0, 0, 0),
    )
    lidar_rp = rep.create.render_product(lidar.GetPath(), [1, 1])
    lidar_annot = rep.AnnotatorRegistry.get_annotator("RtxSensorCpuIsaacCreateRTXLidarScanBuffer")
    lidar_annot.attach([lidar_rp])

    lidar_dir = mkdir(output_dir / "lidar")
    poses_dir = mkdir(output_dir / "poses")
    timeline = omni.timeline.get_timeline_interface()
    timeline.play()

    poses_log = []
    for index, pose in enumerate(capture_cfg["measurement_poses"]):
        position = pose["position"]
        quat_wxyz = pose["quat_wxyz"]

        _set_pose(stage, camera_path, position, quat_wxyz, UsdGeom, Gf)
        _set_pose(stage, str(lidar.GetPath()), position, quat_wxyz, UsdGeom, Gf)

        for _ in range(capture_cfg.get("settle_frames", 4)):
            rep.orchestrator.step()
        rep.orchestrator.step()

        lidar_data = lidar_annot.get_data()
        lidar_path = lidar_dir / f"{index:06d}.npz"
        np.savez_compressed(lidar_path, **{key: value for key, value in lidar_data.items()})

        poses_log.append(
            {
                "index": index,
                "position": position,
                "quat_wxyz": quat_wxyz,
                "lidar_file": str(lidar_path),
                "lidar_relpath": str(lidar_path.relative_to(output_dir)),
                "lidar_fields": sorted(lidar_data.keys()),
            }
        )

    timeline.stop()
    simulation_app.close()
    dump_json(poses_dir / "poses.json", poses_log)


if __name__ == "__main__":
    main()
