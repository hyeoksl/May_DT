import argparse
import json
from pathlib import Path

import numpy as np

from common import dump_json, load_yaml, mkdir


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    args = parser.parse_args()

    try:
        from sionna.rt import PathSolver, PlanarArray, Receiver, Transmitter, load_scene
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            "Sionna is not installed in the host uv environment. "
            "Install it in this project environment before running raytrace."
        ) from exc

    cfg = load_yaml(Path(args.config))
    artifacts = cfg["runtime"]["artifacts"]
    poses = json.loads(Path(artifacts["poses_json_host"]).read_text(encoding="utf-8"))
    scene = load_scene(artifacts["mitsuba_xml_host"], merge_shapes=False)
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
