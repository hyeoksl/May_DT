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

The default config is intentionally conservative for headless GPU stability:

- Isaac is pinned to `CUDA_VISIBLE_DEVICES=0`
- camera resolution defaults to `640x360`
- only RGB plus LiDAR are enabled by default
- warm-up is reduced to one saved sample per pose

The sample config assumes this mount pairing:

- Host: `/home/hhk/workspace/May_DT`
- Container: `/workspace/May_DT`

Each run writes to `data/runs/<scene_name>/<timestamp>/` and produces:

- `dataset_manifest.json`
- `replicator/capture_manifest.json`
- `replicator/anchors/index.json`
- `replicator/anchors/<anchor_id>/anchor.json`
- `replicator/samples/index.json`
- `replicator/samples/<sample_id>/sample.json`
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

The capture stage is now dataset-oriented:

- one LiDAR anchor per measurement pose
- multiple camera image samples per anchor through `capture.camera_views`
- per-anchor metadata in `replicator/anchors/<anchor_id>/anchor.json`
- per-image metadata in `replicator/samples/<sample_id>/sample.json`
- run-level dataset discovery in `dataset_manifest.json`
- stable references from capture to exported geometry and ray-tracing outputs

For 3D Gaussian mapping, `capture.camera_views` can now auto-generate orbit sweeps around each anchor using radii, height bands, arc span, and samples-per-ring instead of fixed hand-authored camera offsets.
