<p align="center">
  <img src="docs/assets/banner.svg" alt="SightQA — Automated Kitchen Safety &amp; Compliance" width="100%" />
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.14-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.14" />
  <img src="https://img.shields.io/badge/FastAPI-0.115+-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/YOLOv8--World-gRPC-10B981?style=flat-square" alt="YOLOv8-World gRPC" />
  <img src="https://img.shields.io/badge/PostgreSQL-16-4169E1?style=flat-square&logo=postgresql&logoColor=white" alt="PostgreSQL 16" />
  <img src="https://img.shields.io/badge/Redis-Cooldown%20%26%20Cache-DC382D?style=flat-square&logo=redis&logoColor=white" alt="Redis" />
  <img src="https://img.shields.io/badge/RabbitMQ-Async%20Queue-FF6600?style=flat-square&logo=rabbitmq&logoColor=white" alt="RabbitMQ" />
  <img src="https://img.shields.io/badge/Docker-Compose-2496ED?style=flat-square&logo=docker&logoColor=white" alt="Docker Compose" />
</p>

**SightQA** is an automated kitchen safety, hygiene, and live CCTV compliance platform. It ingests live RTSP camera feeds, runs real-time object detection via an isolated **gRPC Vision** service, rate-limits repeated alerts per camera with **Redis** cooldowns, and routes evidence snapshots to **Alerts Review** before escalating confirmed violations to **Telegram**.

> **Engineering Focus:** SightQA is built as a **backend-first, event-driven system** focused on API architecture, async job queuing (`RabbitMQ`), real-time RTSP/HLS media ingestion (`MediaMTX`), caching & cooldown locking (`Redis`), and an **isolated gRPC inference service**. The AI layer runs behind a clean **model-agnostic** gRPC contract (`YOLOv8s-Worldv2` locally with optional `Gemini Vision` via `GEMINI_API_KEY`)—so a custom fine-tuned model can be swapped in later with zero backend changes.

---

## Live Demo

<p align="center">
  <a href="docs/assets/sightqa_demo.mp4">
    <img src="docs/assets/demo_poster.jpg" alt="Watch SightQA Live Demo" width="100%" />
  </a>
</p>
<p align="center">
  <em>Click to watch the full end-to-end demo (1.3× speed) — Multi-Tenant Workspace Setup, Live RTSP Simulation, Real-Time Bare Hand Detection, Alerts Review &amp; Instant Telegram Escalation.</em>
</p>

---

## Core Capabilities

- **Multi-Tenant SaaS:** Isolated per-restaurant organizations (`Super Admin` platform owner and per-restaurant `Organization Admin` workspaces).
- **Isolated Per-Camera Workspaces:** Every restaurant/branch camera has its own isolated live feed, compliance metrics, Pause/Resume control, and sequential alert history.
- **Live Camera Streaming in the Browser:** Camera feeds stream smoothly inside the browser via MediaMTX and Nginx while the vision worker samples frames in parallel.
- **Human-in-the-Loop Alerts Review:** Inspect annotated evidence snapshots grouped by camera, confirm or dismiss alerts, and add shift notes.
- **Built-in `Stream Simulator [TESTING]`:** Turn any local `.mp4` into a live `rtsp://mediamtx:8554/...` stream in one click directly from the UI.
- **Soft-Delete Analytics & Per-Camera Telegram Alerts:** Deleting a camera removes it from Live Cameras and Alerts Review while preserving monthly Dashboard analytics; each camera supports custom Telegram routing (with `Apply to All Cameras` and automatic default pre-fill).

---

## System Architecture

<p align="center">
  <img src="docs/assets/architecture.png" alt="SightQA System Architecture (FigJam)" width="100%" />
</p>

### Live Monitoring & QA Escalation Flow

<p align="center">
  <img src="docs/assets/sequence.png" alt="SightQA Sequence Diagram (FigJam)" width="100%" />
</p>

> Interactive FigJam board: [SightQA — Kitchen Hygiene System Design](https://www.figma.com/board/pHkIPraCpG0vgt9v4cmboK) · [System Design](docs/SYSTEM_DESIGN.md) · [PRD](docs/PRD.md)

---

## Quick Start (Local Setup)

### Prerequisites
- **Docker** & **Docker Compose** (v2+)
- Optional for running local unit tests outside Docker: **Python 3.14+** and **[uv](https://docs.astral.sh/uv/)**

### 1. Clone & Configure
```bash
git clone https://github.com/omarhamdyi/SightQA-AI.git
cd SightQA-AI
cp .env.example .env
```

### 2. Start the Full 9-Service Stack
```bash
docker compose up -d --build
```
This boots PostgreSQL, Redis, RabbitMQ, MediaMTX, the `inference-grpc` YOLOv8-World server, FastAPI `api`, `worker`, `notifier`, and `nginx`.

Open the dashboard at: **http://localhost:8080**

### 3. Try It Live in 60 Seconds
1. Open **Create Account** on the Sign In screen and register your restaurant workspace.
2. Open **`Stream Simulator [TESTING]`** in the sidebar, upload any `.mp4` video clip, and click **`Generate Live RTSP Link →`**.
3. Click **`Add as Camera →`** on the live card to register it, then open its **Camera Workspace** to watch the live HLS stream and see real-time AI alerts appear automatically.

### Running Tests
```bash
uv sync --dev
uv run pytest -v
```

---

## Tech Stack

| Layer | Technology |
|---|---|
| **Frontend** | Single-file Midnight Precision UI (Tailwind CSS, `hls.js`, SVG Motion Graphics) |
| **Reverse Proxy** | Nginx (`/` API & UI proxy + `/live/` MediaMTX HLS proxy) |
| **Backend & Workers** | Python 3.14, FastAPI, SQLAlchemy 2, Alembic, `pika`, `ffmpeg` |
| **AI Inference** | Dedicated `inference-grpc` container (`YOLOv8s-Worldv2` / optional `Gemini Vision`, Protobuf/gRPC) |
| **Data & Messaging** | PostgreSQL 16, Redis 7 (cache-aside, rate limits, cooldown locks), RabbitMQ 3 |
| **Media Streaming** | MediaMTX (RTSP ingest + MPEG-TS HLS remuxing) |

---

## Future Work

- **Custom Model Fine-Tuning & Multi-Class PPE:** Replace the baseline pre-trained `YOLOv8s-Worldv2` weights with a custom fine-tuned kitchen hygiene dataset (improving accuracy on gloves, transparent gloves, hairnets, aprons, and restricted zones) behind the existing gRPC inference interface.
- **Sub-Second WebRTC Playback:** Upgrade live browser viewing from HLS to MediaMTX WebRTC (`WHEP`) for near-zero latency monitoring.
- **Cloud Object Storage:** Migrate local `storage/` and `uploads/` volumes to S3 / MinIO with pre-signed evidence URLs.
- **Observability & CI/CD:** Add Prometheus metrics, Grafana dashboards for gRPC inference latency, and GitHub Actions for automated lint/test/build pipelines.
