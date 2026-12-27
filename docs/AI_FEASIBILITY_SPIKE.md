# Phase 1: AI Feasibility Spike Report

**Date:** 2026-12-27
**Goal:** Validate pre-trained, zero-cost, local CPU YOLO models for Kitchen Hygiene QA before locking `docs/PRD.md` (`v1.1`) and designing the system architecture.

---

## 1. Environment & Compatibility Findings

- **Runtime Tested:** Python `3.14.7` (matching `pyproject.toml` and `Dockerfile`) on Apple Silicon CPU (`device="cpu"`).
- **Packages:** `ultralytics`, `torch`, `torchvision`, `opencv-python`, `huggingface-hub`, `pillow` all installed and executed cleanly on **Python 3.14.7** — no Python downgrade needed.

---

## 2. Candidate Models Evaluated (Real Benchmarks)

All models were downloaded from Hugging Face Hub, warmed up for 1 pass, and benchmarked over 5 timed CPU runs on a `640x480` RGB image, plus tested on 2 real kitchen chef photos (`chef_kitchen_1.jpg`, `chef_kitchen_2.jpg`) at `conf=0.25`.

| Model Repo (`best.pt`) | Size | Exact Classes | CPU Latency (Mean / p95) | Real Kitchen Photo Detections | Verdict |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`KhawlaQuraan/hairnet-gloves-yolov8-v5`** | `83.65 MB` | `Bare Hand`, `Hairnet`, `Glove`, `Bare Hair` | `601.04 ms` / `607.47 ms` | `chef_1`: `Bare Hair (0.7662)`<br>`chef_2`: `Bare Hand (0.7073)`, `Bare Hand (0.4863)` | **Selected (GO)** |
| `keremberke/yolov8s-protective-equipment-detection` | `21.46 MB` | `glove`, `goggles`, `helmet`, `mask`, `no_glove`, `no_goggles`, `no_helmet`, `no_mask`, `no_shoes`, `shoes` | `44.12 ms` / `42.55 ms` | `chef_1`: `[]`<br>`chef_2`: `[]` | Rejected (industrial PPE domain mismatch; 0 kitchen detections) |
| `Hexmon/vyra-yolo-ppe-detection` | `49.64 MB` | `Fall-Detected`, `Gloves`, `Goggles`, `Hardhat`, `Ladder`, `Mask`, `NO-Gloves`, `NO-Goggles`, `NO-Hardhat`, `NO-Mask`, `NO-Safety Vest`, `Person`, `Safety Cone`, `Safety Vest` | `88.34 ms` / `89.97 ms` | `chef_1`: `NO-Safety Vest (0.3205)`<br>`chef_2`: `NO-Safety Vest (0.5017)` | Rejected (construction PPE; no hairnet class, missed bare hands) |

---

## 3. Decision & Locked Model Contract (`v1`)

**Decision:** **GO** with **`KhawlaQuraan/hairnet-gloves-yolov8-v5`** (`best.pt`) as the primary local inference model inside `inference-grpc`.

### Why This Model Fits v1
1. **Kitchen-Domain Accuracy:** Unlike general industrial/construction PPE models, it detected actual `Bare Hair` and `Bare Hand` on real kitchen chef photos.
2. **Exact v1 Scope Alignment:** Covers the top two food-safety hygiene rules (`no_gloves` and `no_hairnet`) plus compliant classes (`Glove`, `Hairnet`) for visual QA verification.
3. **CPU Feasibility:** `~601 ms` mean latency (`~1.6 FPS` on CPU). Sampling **1 frame every 2 seconds** (`0.5 FPS`) per active kitchen leaves comfortable CPU headroom without needing a GPU or paid Cloud APIs.

### Model Contract (Interface to Rule Engine)
- **Input:** RGB/JPEG frame bytes via `gRPC DetectFrame`.
- **Default Confidence Threshold:** `0.45` (configurable per environment/kitchen; filters weak `0.25` noise while retaining clear detections like `0.486+` / `0.707+`).
- **Class-to-Rule Mapping:**
  - `Bare Hand` → Violation rule **`no_gloves`** (Severity: `high`)
  - `Bare Hair` → Violation rule **`no_hairnet`** (Severity: `medium`)
  - `Glove` / `Hairnet` → Compliant detections (drawn on snapshot in green for QA context, do not trigger violations).
- **CI / Offline Fallback:** Deterministic `VisionDetector` fallback remains active when weights are disabled/unavailable in unit tests.
