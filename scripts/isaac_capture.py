import argparse
import math
import shutil
import traceback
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
    translate_op = None
    orient_op = None
    for op in xformable.GetOrderedXformOps():
        op_name = op.GetOpName()
        if op_name == "xformOp:translate" and translate_op is None:
            translate_op = op
        elif op_name == "xformOp:orient" and orient_op is None:
            orient_op = op

    if translate_op is None:
        translate_op = xformable.AddTranslateOp()
    if orient_op is None:
        orient_op = xformable.AddOrientOp()

    translate_op.Set(Gf.Vec3d(*position))
    orient_type = str(orient_op.GetAttr().GetTypeName())
    if orient_type == "quatd":
        orient_op.Set(Gf.Quatd(quat_wxyz[0], quat_wxyz[1], quat_wxyz[2], quat_wxyz[3]))
    else:
        orient_op.Set(Gf.Quatf(quat_wxyz[0], quat_wxyz[1], quat_wxyz[2], quat_wxyz[3]))


def _quat_multiply(q1: list[float], q2: list[float]) -> list[float]:
    w1, x1, y1, z1 = q1
    w2, x2, y2, z2 = q2
    return [
        w1*w2 - x1*x2 - y1*y2 - z1*z2,
        w1*x2 + x1*w2 + y1*z2 - z1*y2,
        w1*y2 - x1*z2 + y1*w2 + z1*x2,
        w1*z2 + x1*y2 - y1*x2 + z1*w2,
    ]


def _quat_from_euler_deg(yaw_deg: float = 0.0, pitch_deg: float = 0.0, roll_deg: float = 0.0) -> list[float]:
    yaw = math.radians(yaw_deg) / 2.0
    pitch = math.radians(pitch_deg) / 2.0
    roll = math.radians(roll_deg) / 2.0
    cy, sy = math.cos(yaw), math.sin(yaw)
    cp, sp = math.cos(pitch), math.sin(pitch)
    cr, sr = math.cos(roll), math.sin(roll)
    return [
        cr * cp * cy + sr * sp * sy,
        sr * cp * cy - cr * sp * sy,
        cr * sp * cy + sr * cp * sy,
        cr * cp * sy - sr * sp * cy,
    ]


def _quat_conjugate(q: list[float]) -> list[float]:
    return [q[0], -q[1], -q[2], -q[3]]


def _rotate_vector_by_quat(vector: list[float], quat_wxyz: list[float]) -> list[float]:
    v_quat = [0.0, vector[0], vector[1], vector[2]]
    rotated = _quat_multiply(_quat_multiply(quat_wxyz, v_quat), _quat_conjugate(quat_wxyz))
    return rotated[1:]


def _derive_camera_views(anchor_pose: dict, camera_view_cfg: dict | None) -> list[dict]:
    if not camera_view_cfg or not camera_view_cfg.get("views"):
        if camera_view_cfg and camera_view_cfg.get("mode") == "sweep":
            radii = camera_view_cfg.get("radii", [0.8, 1.4])
            heights = camera_view_cfg.get("heights", [0.0, 0.35])
            samples_per_ring = camera_view_cfg.get("samples_per_ring", 8)
            arc_degrees = camera_view_cfg.get("arc_degrees", 300.0)
            start_yaw_deg = camera_view_cfg.get("start_yaw_deg", -150.0)
            roll_offset_deg = camera_view_cfg.get("roll_offset_deg", 0.0)
            anchor_position = anchor_pose["position"]
            anchor_quat = anchor_pose["quat_wxyz"]
            views = []
            for radius in radii:
                for height in heights:
                    for sample_idx in range(samples_per_ring):
                        if samples_per_ring == 1:
                            sweep_yaw = start_yaw_deg
                        else:
                            sweep_yaw = start_yaw_deg + (arc_degrees * sample_idx / (samples_per_ring - 1))
                        theta = math.radians(sweep_yaw)
                        offset_local = [radius * math.cos(theta), radius * math.sin(theta), height]
                        world_offset = _rotate_vector_by_quat(offset_local, anchor_quat)
                        camera_position = [anchor_position[i] + world_offset[i] for i in range(3)]
                        inward_yaw = math.degrees(math.atan2(-offset_local[1], -offset_local[0]))
                        inward_pitch = math.degrees(
                            math.atan2(-offset_local[2], math.hypot(offset_local[0], offset_local[1]))
                        )
                        delta_quat = _quat_from_euler_deg(
                            yaw_deg=inward_yaw + camera_view_cfg.get("yaw_bias_deg", 0.0),
                            pitch_deg=inward_pitch + camera_view_cfg.get("pitch_bias_deg", 0.0),
                            roll_deg=roll_offset_deg,
                        )
                        views.append(
                            {
                                "view_name": f"orbit_r{radius:.2f}_h{height:.2f}_{sample_idx:02d}",
                                "position": camera_position,
                                "quat_wxyz": _quat_multiply(anchor_quat, delta_quat),
                                "offset_local_xyz": offset_local,
                                "yaw_offset_deg": inward_yaw,
                                "pitch_offset_deg": inward_pitch,
                                "roll_offset_deg": roll_offset_deg,
                            }
                        )
            return views
        return [
            {
                "view_name": "center",
                "position": anchor_pose["position"],
                "quat_wxyz": anchor_pose["quat_wxyz"],
                "offset_local_xyz": [0.0, 0.0, 0.0],
                "yaw_offset_deg": 0.0,
                "pitch_offset_deg": 0.0,
                "roll_offset_deg": 0.0,
            }
        ]

    views = []
    anchor_position = anchor_pose["position"]
    anchor_quat = anchor_pose["quat_wxyz"]
    for view_index, view_cfg in enumerate(camera_view_cfg["views"]):
        local_offset = view_cfg.get("offset_local_xyz", [0.0, 0.0, 0.0])
        world_offset = _rotate_vector_by_quat(local_offset, anchor_quat)
        camera_position = [anchor_position[i] + world_offset[i] for i in range(3)]
        delta_quat = _quat_from_euler_deg(
            yaw_deg=view_cfg.get("yaw_offset_deg", 0.0),
            pitch_deg=view_cfg.get("pitch_offset_deg", 0.0),
            roll_deg=view_cfg.get("roll_offset_deg", 0.0),
        )
        camera_quat = _quat_multiply(anchor_quat, delta_quat)
        views.append(
            {
                "view_name": view_cfg.get("name", f"view_{view_index:02d}"),
                "position": camera_position,
                "quat_wxyz": camera_quat,
                "offset_local_xyz": local_offset,
                "yaw_offset_deg": view_cfg.get("yaw_offset_deg", 0.0),
                "pitch_offset_deg": view_cfg.get("pitch_offset_deg", 0.0),
                "roll_offset_deg": view_cfg.get("roll_offset_deg", 0.0),
            }
        )
    return views


def _build_image_sample_record(sample_dir: Path, output_dir: Path, sample_id: str, anchor_index: int, view: dict) -> dict:
    record = {
        "sample_id": sample_id,
        "anchor_index": anchor_index,
        "view_name": view["view_name"],
        "position": view["position"],
        "quat_wxyz": view["quat_wxyz"],
        "offset_local_xyz": view["offset_local_xyz"],
        "yaw_offset_deg": view["yaw_offset_deg"],
        "pitch_offset_deg": view["pitch_offset_deg"],
        "roll_offset_deg": view["roll_offset_deg"],
        "sample_dir": str(sample_dir),
        "sample_relpath": str(sample_dir.relative_to(output_dir)),
    }

    rgb_dir = output_dir / "rgb"
    latest_rgb = sorted(rgb_dir.glob("rgb_*.png"))
    latest_depth = sorted(rgb_dir.glob("distance_to_camera_*.npy"))
    latest_seg = sorted(rgb_dir.glob("semantic_segmentation_*.png"))
    latest_seg_labels = sorted(rgb_dir.glob("semantic_segmentation_labels_*.json"))

    if latest_rgb:
        record["rgb_file"] = str(latest_rgb[-1])
        record["rgb_relpath"] = str(latest_rgb[-1].relative_to(output_dir))
    if latest_depth:
        record["distance_to_camera_file"] = str(latest_depth[-1])
        record["distance_to_camera_relpath"] = str(latest_depth[-1].relative_to(output_dir))
    if latest_seg:
        record["semantic_segmentation_file"] = str(latest_seg[-1])
        record["semantic_segmentation_relpath"] = str(latest_seg[-1].relative_to(output_dir))
    if latest_seg_labels:
        record["semantic_segmentation_labels_file"] = str(latest_seg_labels[-1])
        record["semantic_segmentation_labels_relpath"] = str(latest_seg_labels[-1].relative_to(output_dir))
    return record


def _copy_if_present(record: dict, key: str, output_dir: Path, sample_dir: Path) -> None:
    relpath = record.get(key)
    if not relpath:
        return
    src = output_dir / relpath
    dst = sample_dir / Path(relpath).name
    shutil.copy2(src, dst)
    record[key] = str(dst.relative_to(output_dir))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    args = parser.parse_args()

    cfg = load_yaml(Path(args.config))
    runtime = cfg["runtime"]
    capture_cfg = cfg["capture"]
    dataset_cfg = capture_cfg.get("dataset", {})
    outputs_cfg = capture_cfg.get("outputs", {})
    camera_view_cfg = capture_cfg.get("camera_views", {})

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
        rgb=outputs_cfg.get("rgb", True),
        distance_to_camera=outputs_cfg.get("distance_to_camera", False),
        semantic_segmentation=outputs_cfg.get("semantic_segmentation", False),
        colorize_semantic_segmentation=outputs_cfg.get("colorize_semantic_segmentation", False),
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
    anchors_dir = mkdir(output_dir / "anchors")
    samples_dir = mkdir(output_dir / "samples")
    timeline = omni.timeline.get_timeline_interface()
    timeline.play()

    poses_log = []
    anchor_index = []
    sample_index = []
    image_sample_counter = 0
    for index, pose in enumerate(capture_cfg["measurement_poses"]):
        position = pose["position"]
        quat_wxyz = pose["quat_wxyz"]

        _set_pose(stage, str(lidar.GetPath()), position, quat_wxyz, UsdGeom, Gf)

        for _ in range(capture_cfg.get("settle_frames", 2)):
            simulation_app.update()
        rep.orchestrator.step(rt_subframes=capture_cfg.get("rt_subframes", 1), pause_timeline=False, delta_time=0.0)

        lidar_data = lidar_annot.get_data()
        lidar_path = lidar_dir / f"{index:06d}.npz"
        np.savez_compressed(lidar_path, **{key: value for key, value in lidar_data.items()})

        anchor_dir = mkdir(anchors_dir / f"{index:06d}")
        anchor_record = {
            "anchor_id": f"{index:06d}",
            "index": index,
            "position": position,
            "quat_wxyz": quat_wxyz,
            "lidar_file": str(lidar_path),
            "lidar_relpath": str(lidar_path.relative_to(output_dir)),
            "lidar_fields": sorted(lidar_data.keys()),
            "anchor_relpath": str(anchor_dir.relative_to(output_dir)),
            "camera_views": [],
        }
        if dataset_cfg.get("copy_modalities_into_sample_dirs", True):
            shutil.copy2(lidar_path, anchor_dir / lidar_path.name)
            anchor_record["lidar_relpath"] = str((anchor_dir / lidar_path.name).relative_to(output_dir))

        for view in _derive_camera_views(pose, camera_view_cfg):
            _set_pose(stage, camera_path, view["position"], view["quat_wxyz"], UsdGeom, Gf)
            for _ in range(camera_view_cfg.get("settle_frames", capture_cfg.get("settle_frames", 2))):
                simulation_app.update()
            rep.orchestrator.step(
                rt_subframes=camera_view_cfg.get("rt_subframes", capture_cfg.get("rt_subframes", 1)),
                pause_timeline=False,
                delta_time=0.0,
            )

            sample_id = f"{image_sample_counter:06d}"
            sample_dir = mkdir(samples_dir / sample_id)
            sample_record = _build_image_sample_record(sample_dir, output_dir, sample_id, index, view)
            sample_record["anchor_relpath"] = str(anchor_dir.relative_to(output_dir))
            sample_record["lidar_relpath"] = anchor_record["lidar_relpath"]
            if dataset_cfg.get("copy_modalities_into_sample_dirs", True):
                _copy_if_present(sample_record, "rgb_relpath", output_dir, sample_dir)
                _copy_if_present(sample_record, "distance_to_camera_relpath", output_dir, sample_dir)
                _copy_if_present(sample_record, "semantic_segmentation_relpath", output_dir, sample_dir)
                _copy_if_present(sample_record, "semantic_segmentation_labels_relpath", output_dir, sample_dir)
            dump_json(sample_dir / "sample.json", sample_record)
            sample_index.append(sample_record)
            anchor_record["camera_views"].append(
                {
                    "sample_id": sample_id,
                    "sample_relpath": str(sample_dir.relative_to(output_dir)),
                    "view_name": view["view_name"],
                    "position": view["position"],
                    "quat_wxyz": view["quat_wxyz"],
                }
            )
            image_sample_counter += 1

        dump_json(anchor_dir / "anchor.json", anchor_record)
        anchor_index.append(anchor_record)

        poses_log.append(
            {
                "index": index,
                "position": position,
                "quat_wxyz": quat_wxyz,
                "lidar_file": str(lidar_path),
                "lidar_relpath": anchor_record["lidar_relpath"],
                "lidar_fields": sorted(lidar_data.keys()),
                "anchor_relpath": str(anchor_dir.relative_to(output_dir)),
            }
        )

    dump_json(poses_dir / "poses.json", poses_log)
    dump_json(anchors_dir / "index.json", anchor_index)
    dump_json(samples_dir / "index.json", sample_index)
    dump_json(
        output_dir / "capture_manifest.json",
        {
            "scene_name": cfg["scene_name"],
            "anchor_count": len(anchor_index),
            "image_sample_count": len(sample_index),
            "camera": camera_cfg,
            "camera_views": camera_view_cfg,
            "lidar": {
                "prim_path": lidar_cfg.get("prim_path", f"{sensors_root}/Lidar"),
                "profile": lidar_cfg["profile"],
            },
            "outputs": outputs_cfg,
            "dataset": dataset_cfg,
            "anchors_index": str((anchors_dir / "index.json").relative_to(output_dir)),
            "samples_index": str((samples_dir / "index.json").relative_to(output_dir)),
        },
    )
    writer.detach()
    timeline.stop()
    simulation_app.update()
    simulation_app.close()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        raise SystemExit(1)
