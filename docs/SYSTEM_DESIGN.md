# System & Architecture Design — SightQA Kitchen Hygiene QA

**Version:** `v1.2` (Synced with Live v1 Implementation)
**Interactive FigJam Board:** [SightQA — Kitchen Hygiene System Design](https://www.figma.com/board/pHkIPraCpG0vgt9v4cmboK)
**Related Docs:** [PRD (v1.2)](PRD.md)

---

## 1. System Architecture

SightQA decouples stream ingestion, AI inference, human review, and Telegram notification delivery into independently scalable services:

```mermaid
flowchart LR
    subgraph client ["Clients"]
        webApp["Web Dashboard (Super Admin / Org Admin)"]
    end
    subgraph gateway ["Edge Gateway"]
        nginxProxy["Nginx Reverse Proxy"]
    end
    subgraph service ["Core Services"]
        apiService["FastAPI Backend"]
        workerService["Async Vision Worker"]
        grpcInference["gRPC Vision Service"]
        notifyService["Notification Dispatcher"]
    end
    subgraph datastore ["Data Stores"]
        postgresDb["PostgreSQL 16"]
        redisStore["Redis Cache & Cooldowns"]
        mediaStorage["Local Volume Storage (Clips & Snapshots)"]
    end
    subgraph async ["Message Broker"]
        rabbitMq["RabbitMQ Queue"]
    end
    subgraph external ["External Systems"]
        rtspCameras["Kitchen RTSP / MediaMTX"]
        telegramApi["Telegram Bot API"]
    end

    webApp -->|"HTTP REST & HLS"| nginxProxy
    nginxProxy -->|"Routes /api & UI"| apiService
    nginxProxy -->|"Routes /live HLS"| rtspCameras
    apiService -->|"Reads & Writes"| postgresDb
    apiService -->|"Cache & Rate Limit"| redisStore
    apiService -->|"Serves Snapshots"| mediaStorage
    apiService -.->|"Publishes Confirmed Alerts"| rabbitMq
    rabbitMq -.->|"Consumes Alerts"| notifyService
    workerService -.->|"RTSP: Sample 720p Frames"| rtspCameras
    workerService <-->|"gRPC DetectFrame"| grpcInference
    workerService -->|"Per-Camera Cooldown Locks"| redisStore
    workerService -->|"Writes Violations"| postgresDb
    workerService -->|"Saves Annotated Snapshots"| mediaStorage
    notifyService -->|"Reads Snapshots"| mediaStorage
    notifyService -.->|"sendPhoto / sendMessage"| telegramApi
```

### Service Responsibilities & Ports

| Service | Role | Port / Exposure |
| :--- | :--- | :--- |
| **`nginx`** | Reverse proxy for UI/API (`/`) and MediaMTX live browser streams (`/live/`) | `:8080` (public edge) |
| **`api`** (`FastAPI`) | REST API, JWT + multi-tenant RBAC, organization/camera/violation CRUD, rate limiting, snapshot serving, Stream Simulator (`ffmpeg` -> MediaMTX), enqueues confirmed alerts to RabbitMQ | `:8000` (internal) |
| **`worker`** | Runs continuous live RTSP frame sampling loop (`1280:-2` 720p via `ffmpeg` every `LIVE_SAMPLE_INTERVAL_SECONDS=5s`) + consumes RabbitMQ `video_jobs` (`prefetch_count=1`); applies Rule Engine & per-camera Redis cooldowns | Internal |
| **`notifier`** (`Notification Dispatcher`) | Consumes `notifications` queue from RabbitMQ, reads evidence snapshots from storage, delivers per-camera **Telegram** alerts (`telegram://<chat_id>`) with retries & DLQ | Internal |
| **`inference-grpc`** | Isolated gRPC server (`DetectFrame`): runs local `YOLOv8s-Worldv2` (`~45 ms` CPU) or optional `Gemini Vision` (`gemini-3.5-flash-lite`) when `GEMINI_API_KEY` is set | `:50051` (internal) |
| **`postgres`** (`16-alpine`) | System of record for `organizations`, `users`, `cameras` (with `deleted_at` soft-delete), `violations`, `jobs` | `:5432` (host `5439`) |
| **`redis`** (`7-alpine`) | Per-camera cooldown locks (`SET NX EX 15`), API login rate limiting, violations query cache-aside | `:6379` (internal) |
| **`rabbitmq`** (`3-management`) | Durable queues for `video_jobs` and `notifications` (async Telegram alert delivery) with manual ACKs and DLQ | `:5672` / `:15672` |
| **`mediamtx`** | RTSP server + live HLS remuxer for real cameras and built-in `Stream Simulator [TESTING]` | `:8554` (RTSP), `:8888` (HLS) |

---

## 2. Live Monitoring & Alerts Review Flow

```mermaid
sequenceDiagram
    title Live Monitoring & Telegram Escalation Flow
    participant RTSPCamera
    participant VisionWorker
    participant gRPCVision
    participant Redis
    participant Storage
    participant Postgres
    participant OrgAdmin
    participant FastAPI
    participant RabbitMQ
    participant Notifier
    participant Telegram

    VisionWorker->>RTSPCamera: Sample 720p frame every 5s
    RTSPCamera-->>VisionWorker: Raw JPEG frame
    VisionWorker->>gRPCVision: DetectFrame via gRPC
    gRPCVision-->>VisionWorker: Bare Hand / Glove boxes
    VisionWorker->>Redis: SET cooldown lock NX EX 15
    Redis-->>VisionWorker: Lock acquired
    VisionWorker->>Storage: Save annotated snapshot
    VisionWorker->>Postgres: INSERT violation pending_review
    OrgAdmin->>FastAPI: GET /api/v1/violations
    FastAPI-->>OrgAdmin: Grouped camera alerts + snapshot
    OrgAdmin->>FastAPI: POST /api/v1/violations/id/confirm
    FastAPI->>Postgres: UPDATE status confirmed + staffNote
    FastAPI->>Redis: Invalidate violations cache
    FastAPI-)RabbitMQ: Publish alert event (with alert_channel)
    RabbitMQ-)Notifier: Consume alert event
    Notifier->>Storage: Read snapshot
    Notifier-)Telegram: sendPhoto to camera chat_id
```

---

## 3. Data Model (ERD) & Violation State Machine

```mermaid
erDiagram
    direction LR
    ORGANIZATIONS ||--o{ USERS : owns
    ORGANIZATIONS ||--o{ CAMERAS : owns
    USERS ||--o{ VIOLATIONS : reviews
    CAMERAS ||--o{ VIOLATIONS : triggers
    CAMERAS ||--o{ JOBS : analyzes

    ORGANIZATIONS {
        int id PK
        string name
        string slug UK
        bool isActive
        datetime createdAt
    }
    USERS {
        int id PK
        int organizationId FK "Nullable for super_admin"
        string email UK
        string fullName
        string role "super_admin | admin"
        datetime createdAt
    }
    CAMERAS {
        int id PK
        int organizationId FK
        string name
        string branchName
        string rtspUrl "Masked in responses"
        string alertChannel "telegram://<chat_id>"
        json rulesEnabled "no_gloves (v1)"
        bool isActive
        datetime deletedAt "Soft-delete for analytics"
        datetime createdAt
    }
    VIOLATIONS {
        int id PK
        int cameraId FK
        int jobId FK "Nullable"
        string ruleType "no_gloves"
        string label "Bare Hand"
        float confidence
        string severity "high | medium"
        string snapshotPath
        string status "pending_review | confirmed | dismissed"
        int reviewedBy FK
        string staffNote
        datetime createdAt
    }
```

### Violation Lifecycle State Machine

```mermaid
stateDiagram-v2
    [*] --> pending_review : AI detects Bare Hand + snapshot saved
    pending_review --> confirmed : Admin confirms (optional note) -> Telegram alert sent
    pending_review --> dismissed : Admin marks false positive
    confirmed --> [*] : Retained in Dashboard monthly analytics
    dismissed --> [*] : Retained in Dashboard compliance rate
```

---

## 4. API Contract Summary

- **Auth & Multi-Tenant RBAC (`/api/v1/auth/*`, `/api/v1/platform/*`):**
  - `POST /api/v1/auth/register` (creates an organization + `admin` account), `POST /api/v1/auth/login` (rate-limited), `GET/PATCH /api/v1/auth/me`.
  - `GET /api/v1/platform/overview`, `GET/PATCH /api/v1/platform/organizations/*` (`super_admin` only).
- **Cameras (`/api/v1/cameras`):**
  - `POST /api/v1/cameras` (`admin`) — register camera with masked `rtsp_url` and `alert_channel`.
  - `GET /api/v1/cameras` — list active cameras (`?include_deleted=true` for Dashboard monthly history).
  - `PATCH /api/v1/cameras/{id}` (`admin`) — Pause/Resume (`is_active`) or update `alert_channel`.
  - `DELETE /api/v1/cameras/{id}` (`admin`) — soft-deletes camera (`deleted_at`), hides its alerts from Alerts Review, and preserves its historical alerts for Dashboard analytics.
- **Alerts Review (`/api/v1/violations`):**
  - `GET /api/v1/violations` — filter by `status`, `camera_id`, `include_deleted_cameras` (Redis cache-aside, invalidated on writes).
  - `GET /api/v1/violations/{id}/snapshot` — serve annotated evidence image.
  - `POST /api/v1/violations/{id}/confirm` & `POST /api/v1/violations/{id}/dismiss` (`admin`) — review violation with optional `staff_note`; confirm enqueues Telegram alert to RabbitMQ.
- **Stream Simulator (`/api/v1/simulator`):**
  - `POST /api/v1/simulator/start`, `GET /api/v1/simulator/streams`, `DELETE /api/v1/simulator/streams/{name}`.
- **Observability:**
  - `GET /health/live` & `GET /health/ready`.

---

## 5. Production Failure Modes & Mitigations

| Failure Mode | Mitigation |
| :--- | :--- |
| **RTSP Stream Disconnect / Camera Reboot** | Worker catches `ffmpeg` read errors, logs warning, and retries with exponential backoff (`2s -> 4s -> 8s -> max 60s`) without crashing other cameras. |
| **Worker Crash Mid-Job** | RabbitMQ uses `manual ack` (`basic_ack` only after Postgres commit); unacked jobs are redelivered on worker restart. |
| **Repeated Alerts During Continuous Activity** | Redis `SET cooldown:{camera_id}:{rule_type} 1 NX EX 15` rate-limits alerts to at most 1 per camera per 15-second window. |
| **Secret & Credential Leakage** | RTSP `user:pass@` credentials are masked in API responses/logs; `.env` is gitignored; API fails fast on startup if `ENV=production` uses the default `JWT_SECRET_KEY`. |
| **Telegram API Outage or Slowness** | Alert delivery runs asynchronously via RabbitMQ `notifications` queue with retries + DLQ so confirming an alert in the UI never blocks. |
| **Deleting a Camera Wiping Monthly Metrics** | `DELETE /api/v1/cameras/{id}` sets `deleted_at` instead of hard-deleting historical `violations`, keeping 30-day Dashboard analytics intact. |
