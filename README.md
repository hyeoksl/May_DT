## Isaac Sim to Sionna RT Pipeline

Run the full host-orchestrated pipeline with:

```bash
uv run python scripts/orchestrate.py --config configs/scene.yaml
```

Stages:

1. `scripts/isaac_capture.py` inside Isaac Sim for RGB, depth, semantic segmentation, and RTX LiDAR capture.
2. `scripts/usd_export.py` inside Isaac Sim to export USD meshes into OBJ and write `scene_manifest.json`.
3. `scripts/usd_to_mituba_manifest.py` on the host to assign radio materials and build `scene.xml`.
4. `scripts/run_sionna_rt.py` on the host to solve paths and save CSI at the LiDAR measurement poses.

The sample config assumes this mount pairing:

- Host: `/home/hhk/workspace/May_DT`
- Container: `/workspace/May_DT`

Each run writes to `data/runs/<scene_name>/<timestamp>/` and produces:

- `replicator/poses/poses.json`
- `replicator/lidar/*.npz`
- `export/meshes/*.obj`
- `export/scene_manifest.json`
- `mitsuba/scene.xml`
- `mitsuba/radio_material_map.json`
- `sionna/csi/*.npz`
- `sionna/csi/summary.json`
- `run_manifest.json`

`mapplings/usd_merial_to_radio.yaml` remains the material mapping source. The misspelled path is preserved to match the current workspace layout.
