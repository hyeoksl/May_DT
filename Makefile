ISAAC_CONTAINER ?= isaac-sim
WORKSPACE ?= /workspace/May_DT
CFG ?= $(WORKSPACE)/configs/scene.yaml

capture:
	docker exec $(ISAAC_CONTAINER) bash -lc '\
		cd $(WORKSPACE) && \
		./python.sh scripts/isaac_capture.py --config $(CFG)'

export_scene:
	docker exec $(ISAAC_CONTAINER) bash -lc '\
		cd $(WORKSPACE) && \
		./python.sh scripts/usd_export.py --config $(CFG)'

build_mitsuba:
	uv run python scripts/usd_to_mitsuba_manifest.py --config configs/scene.yaml

raytrace:
	uv run python scripts/run_sionna_rt.py --config configs/scene.yaml

all: capture export_scene build_mitsuba raytrace