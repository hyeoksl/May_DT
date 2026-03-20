import argparse
import json
from pathlib import Path

import numpy as np
from sionna.rt import PathSolver, PlanarArray, Receiver, Transmitter, load_scene

from common import dump_json, load_yaml, mkdir


def apply_radio_materials(scene, material_map: dict[str, str]) -> None:
    for obj_name, radio_name in material_map.items():
        obj = scene.get(obj_name)
        if obj is None:
            continue
        radio_material = scene.get(radio_name)
        if radio_material is not None:
            obj.radio_material = radio_material


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    args = parser.parse_args()

    cfg = load_yaml(Path(args.config))
    artifacts = cfg["runtime"]["artifacts"]
    poses = json.loads(Path(artifacts["poses_json_host"]).read_text(encoding="utf-8"))
    radio_map = json.loads(Path(artifacts["radio_map_host"]).read_text(encoding="utf-8"))

    scene = load_scene(artifacts["mitsuba_xml_host"], merge_shapes=False)
    apply_radio_materials(scene, radio_map)
    scene.frequency = cfg["sionna"]["frequency_hz"]

    scene.tx_array = PlanarArray(**cfg["sionna"]["tx_array"])
    scene.rx_array = PlanarArray(**cfg["sionna"]["rx_array"])
    scene.add(Transmitter(name="tx", position=cfg["sionna"]["tx_position"]))

    solver = PathSolver()
    csi_dir = mkdir(Path(artifacts["sionna_csi_dir_host"]))
    summary = []

    for pose in poses:
        receiver = Receiver(name=f'rx_{pose["index"]}', position=pose["position"])
        scene.add(receiver)
        paths = solver(
            scene=scene,
            max_depth=cfg["sionna"]["max_depth"],
            los=True,
            specular_reflection=True,
            diffuse_reflection=False,
            refraction=True,
            synthetic_array=False,
            seed=41,
        )
        a, tau = paths.cir()
        a_np = np.array(a)
        tau_np = np.array(tau)
        csi_path = csi_dir / f'{pose["index"]:06d}.npz'
        np.savez_compressed(csi_path, a=a_np, tau=tau_np)
        summary.append(
            {
                "index": pose["index"],
                "position": pose["position"],
                "a_shape": list(a_np.shape),
                "tau_shape": list(tau_np.shape),
                "csi_file": str(csi_path),
            }
        )
        scene.remove(receiver.name)

    dump_json(Path(artifacts["sionna_summary_host"]), summary)


if __name__ == "__main__":
    main()
