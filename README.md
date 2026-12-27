# 🍅 Tomato Live

### Concurrent Food Delivery Dispatch, Real-Time Tracking & AI-Powered Support

Tomato Live is a backend engineering project designed around the requirements
of a food delivery platform handling 50,000 orders per day.

It combines asynchronous dispatch, transactional concurrency protection,
adaptive rider assignment, intelligent route batching, real-time tracking,
secure payments, grounded AI support and live operational monitoring.


## Live Cloud Deployment

Tomato Live is deployed on Railway with independently running
FastAPI, PostgreSQL, Redis and two dispatch worker replicas.

- [Live Operations Centre](https://tomato-live-production-070b7301.up.railway.app/api/ops/dashboard)
- [Interactive API Documentation](https://tomato-live-production-070b7301.up.railway.app/docs)
- [Health Endpoint](https://tomato-live-production-070b7301.up.railway.app/health)

### Verified Cloud Benchmarks

All tests were executed against the deployed Railway backend
with route batching, adaptive surge dispatch and rate limiting enabled.

| Metric | Single Worker | Dual Workers |
|---|---:|---:|
| Simulated riders | 100 | 100 |
| Orders submitted | 300 | 300 |
| Orders delivered | 300 | 300 |
| Completion rate | 100% | 100% |
| Completion deadline | 120s | 120s |
| Actual completion time | 100.49s | 99.46s |
| Average dispatch latency | 2.52s | 2.25s |
| P50 latency | 2.16s | 1.94s |
| P95 latency | 6.00s | 5.49s |
| P99 latency | 7.77s | 7.96s |
| Maximum dispatch latency | 21.55s | 8.92s |
| Duplicate assignments | 0 | 0 |
| Final capacity violations | 0 | 0 |
| Duplicate response violations | 0 | 0 |
| Reported errors | 0 | 0 |

Both deployments successfully completed the required
300-order benchmark within 120 seconds.

The dual-worker run recorded a 10.7% reduction in average
dispatch latency and a 58.6% reduction in maximum latency
compared with the single-worker run.

These are observed results from individual benchmark runs,
not guaranteed scaling improvements or production SLAs.

### Cloud Integration Testing

| Test | Result |
|---|---|
| Order API contract and concurrent idempotency | Passed |
| Authentication and resource authorization | Passed |
| Payment signature and replay protection | Passed |
| Concurrent offer acceptance and rider capacity | Passed |
| Offer expiration and automatic reassignment | Passed |
| Live SSE tracking and dynamic ETA | Passed |
| Grounded AI support and tested prompt injection | Passed |
| Route batching and stale route protection | Passed |
| Adaptive surge dispatch | Passed |
| Rider location rate limiting | Passed |
| Single-worker cloud benchmark | Passed |
| Dual-worker cloud benchmark | Passed |

### Reproduce the Cloud Benchmark

```bash
docker compose run --rm --no-deps \
-e TEST_BASE_URL=https://tomato-live-production-070b7301.up.railway.app \
-e PAYMENT_WEBHOOK_SECRET=whsec_aiopen_r2_test \
-v "$PWD/scripts:/app/scripts:ro" \
api python -m scripts.simulator_cloud \
--riders 100 \
--orders 300 \
--arrival-seconds 90 \
--deadline-seconds 120
```

The cloud simulator verifies delivered order states,
assigned riders and final rider capacity through the deployed API.

### Cloud Evaluation Scope

The deployment is a synthetic competition evaluation environment.
Payments and deliveries are simulated. The evaluation actor
endpoint and known mock payment secret are intentionally enabled
for competition testing and must not be used for real transactions.

The results demonstrate correctness under the tested workloads,
not sustained production-scale throughput.


## Local Performance Highlights

| Metric | Initial Benchmark | All Bonuses Enabled | Extended Stress Test |
|---|---:|---:|---:|
| Riders simulated | 100 | 100 | 100 |
| Orders submitted | 300 | 300 | 1,000 |
| Orders delivered | 300 | 300 | 1,000 |
| Duplicate assignments | 0 | 0 | 0 |
| Final capacity violations | 0 | 0 | 0 |
| Duplicate response violations | 0 | 0 | 0 |
| Reported errors | 0 | 0 | 0 |
| Median dispatch latency | 0.96s | 1.13s | 1.19s |
| Simulation completion | 95.20s | 94.38s | 184.94s |

### Extended Stress Test — Latency Distribution

| Metric | Result |
|---|---:|
| Average | 1.29s |
| P50 | 1.19s |
| P95 | 2.71s |
| P99 | 3.76s |
| Maximum | 8.02s |

The extended test submitted 1,000 orders over 180 seconds,
approximately 5.56 orders per second.

All measurements were obtained during local simulations using
accelerated delivery completion. They are not production SLA guarantees
or proof of sustained 50,000-order daily throughput.

## System Architecture

```mermaid
flowchart TD
    C[Customer]
    R[Restaurant]
    D[Rider]
    P[Mock Payment Provider]

    C --> API[FastAPI Backend]
    R --> API
    D --> API
    P -->|Signed webhook| API

    subgraph PG[PostgreSQL]
        DB[(Users, Orders, Payments, Offers)]
        Q[(Persistent Dispatch Queue)]
    end

    API --> DB
    API -->|Enqueue READY orders| Q
    API <-->|GPS and presence| REDIS[(Redis)]

    Q --> W1[Dispatch Worker 1]
    Q --> W2[Dispatch Worker 2]

    W1 --> ENGINE[Dispatch Decision Engine]
    W2 --> ENGINE

    ENGINE --> BATCH[Route Compatibility]
    ENGINE --> SURGE[Adaptive Search Radius]
    ENGINE --> REDIS
    ENGINE -->|Transactional offers| DB

    API <-->|Tool calling| AI[Groq AI]
    API --> FACTS[Verified Order Facts]
    FACTS --> DB
    FACTS --> REDIS

    API --> SSE[Live Tracking SSE]
    SSE --> C

    API --> OPS[Operations Metrics API]
    OPS --> DASH[Live Operations Centre]
```

## Technology Stack

| Technology | Purpose |
|---|---|
| Python | Backend programming |
| FastAPI | REST APIs and OpenAPI |
| PostgreSQL | Transactions, persistent queue and business data |
| Redis | Geospatial indexing, rider presence and rate limiting |
| SQLAlchemy | Asynchronous database operations |
| Alembic | Database migrations |
| JWT | Authentication and authorization |
| SSE | Live customer tracking |
| Groq | AI tool calling |
| Docker Compose | Container orchestration |
| HTML, CSS, JavaScript | Operations monitoring dashboard |

## Core Requirements

### Authentication and Authorization

- JWT authentication with customer, restaurant, rider and admin roles.
- Resource ownership verification.
- Request validation and consistent error responses.
- Environment-controlled evaluation actor creation.

### Order State Machine

```mermaid
flowchart LR
    A[PLACED] --> B[ACCEPTED]
    B --> C[READY]
    C --> D[PICKED_UP]
    D --> E[DELIVERED]
    A --> F[CANCELLED]
    B --> F
```

- Illegal transitions are rejected.
- Idempotency keys are scoped by customer.
- Atomic insertion and unique constraints prevent duplicate orders.
- Payment is required before restaurant acceptance.
- Order events maintain an audit trail.

### Asynchronous Dispatch

1. Restaurant marks an order READY.
2. Order status and dispatch job are committed atomically.
3. An independent worker claims the job.
4. Redis GEO identifies nearby online riders.
5. Capacity and route eligibility are verified.
6. The rider receives a 30-second offer.
7. Expired or unsuitable offers are rejected and dispatch is retried.

Dispatch executes outside the HTTP request lifecycle.

### Concurrency Protection

- PostgreSQL row-level locks.
- SELECT FOR UPDATE SKIP LOCKED for competing workers.
- Unique constraints on active dispatch offers.
- Atomic order assignment and rider capacity updates.
- Capacity reservation through pending offers.
- Consistent order and rider locking.
- Offer expiry and route compatibility revalidation.

### Rider Location Management

- Redis GEO stores the latest rider coordinates.
- Location pings are expected every five seconds.
- Heartbeat expiry detects riders silent for 60 seconds.
- Redis pipelines reduce network round trips.
- Nearby rider queries exclude offline riders.

### Live Tracking and ETA

Customers subscribe to their order through Server-Sent Events.

Tracking includes:

- Order status.
- Assigned rider.
- Live coordinates.
- Rider online/offline status.
- Estimated remaining delivery time.

ETA is calculated using Haversine distance, a road-distance
multiplier and assumed travel speed.

### Secure Payments

- HMAC-SHA256 webhook signature verification.
- Timestamp validation.
- Raw body verification.
- Payment amount validation.
- Duplicate and replay rejection.
- Atomic payment event recording.

### Grounded AI Support

Groq tool calling identifies the requested order information.

An authorized backend tool retrieves verified order facts.
Responses are constructed using actual order status, location,
ETA and operational delay information.

Delay classifications include:

- PAYMENT_PENDING
- RESTAURANT_ACCEPTANCE_PENDING
- FOOD_PREPARATION
- RIDER_ASSIGNMENT_PENDING
- RIDER_LOCATION_UNAVAILABLE
- AWAITING_PICKUP
- DELIVERY_IN_PROGRESS
- NO_ACTIVE_DELAY

A deterministic fallback is available when the AI provider
is unavailable. No promised delivery SLA is assumed.

## Bonus Features

### 1. Intelligent Route Batching

The dispatch engine evaluates two-order compatibility using:

- Same restaurant and nearby pickup locations.
- Remaining rider capacity.
- Delivery destination compatibility.
- Additional detour thresholds.
- Estimated distance savings.
- Optimized delivery sequence.

Compatibility is checked during offer creation and revalidated
under database locking during acceptance.

A rider-facing endpoint exposes recommended pickup and delivery stops.

#### Verified Example

| Metric | Estimated Distance |
|---|---:|
| Separate deliveries | 6.64 km |
| Combined delivery route | 3.80 km |
| Estimated distance saved | 2.85 km |
| Estimated reduction | 42.86% |

This is a synthetic geographical-distance example.
Savings are calculated using unrounded values, not actual road traffic.

### 2. Surge-Aware Dispatch

The system evaluates:

- Local waiting order demand.
- Available rider carrying slots.
- Pending reservations.
- Dispatch waiting time.

The normal search radius is 5 km. When eligible nearby riders
are unavailable and surge conditions justify expansion, the
search can extend to 8 km.

Nearest-rider preference, capacity constraints and route
compatibility remain enforced.

This implements adaptive rider assignment, not surge pricing.

### 3. Redis Rate Limiting

| Endpoint | Limit |
|---|---:|
| AI support | 5 requests per minute per user |
| Rider location | 30 requests per minute per user |

Redis-backed atomic counters enforce request limits.
Excess requests return HTTP 429 and Retry-After.

## Live Operations Centre

Dashboard: http://localhost:8000/api/ops/dashboard

The dashboard refreshes aggregate backend metrics every ten seconds:

- Total orders and completed deliveries.
- Active order pipeline.
- Pending offers and queued dispatch jobs.
- Online riders and available carrying slots.
- Duplicate assignment orders.
- Current capacity violations.
- Recorded historical stress test results.

Live statistics are retrieved from PostgreSQL and Redis.
Historical benchmark results are labelled separately.

The dashboard exposes aggregate demo metrics only and is
disabled by default outside competition use.

## API Reference

| Method | Endpoint | Purpose |
|---|---|---|
| POST | /api/eval/actors | Create evaluation actors |
| POST | /api/orders | Idempotent order creation |
| GET | /api/orders/{id} | Retrieve order |
| POST | /api/orders/{id}/status | Update order status |
| POST | /api/riders/{id}/location | Ingest rider coordinates |
| GET | /api/riders/{id}/offers | Retrieve active offers |
| POST | /api/riders/{id}/offers/{offerId}/accept | Accept offer |
| GET | /api/riders/{id}/route | Recommended delivery route |
| GET | /api/orders/{id}/track | SSE live tracking |
| POST | /api/payments/webhook | Verify payment |
| POST | /api/support/ask | Grounded AI support |
| GET | /api/ops/metrics | Aggregate operational metrics |
| GET | /api/ops/dashboard | Operations dashboard |
| GET | /health | Infrastructure health |

Swagger documentation: http://localhost:8000/docs

## Evaluation Contract

### Test Logins and Evaluation Actor Creation

This backend uses JWT-based authentication.

For competition evaluation, test customers, restaurants
and riders can be generated through POST /api/eval/actors.

The endpoint returns actor IDs and JWT tokens for authenticated
API requests. No predefined username or password is required.

The evaluation endpoint is enabled on the deployed cloud instance.

POST /api/eval/actors

```json
{
  "riders": 2,
  "restaurants": 1,
  "customers": 2,
  "near": {
    "lat": 28.6139,
    "lng": 77.2090
  },
  "rider_capacity": 2
}
```

Returns actor IDs, JWT tokens and rider capacities.

### Order Creation

POST /api/orders

Required headers:

```text
Authorization: Bearer <customer_token>
Idempotency-Key: unique-order-key
Content-Type: application/json
```

```json
{
  "restaurant_id": "RESTAURANT_UUID",
  "total": 500,
  "pickup_lat": 28.6139,
  "pickup_lng": 77.2090,
  "delivery_lat": 28.6300,
  "delivery_lng": 77.2200
}
```

Order responses include id, status and total.

### Payment Webhook

POST /api/payments/webhook

```json
{
  "id": "payment-event-001",
  "type": "payment.succeeded",
  "data": {
    "order_id": "ORDER_UUID",
    "amount": 500
  }
}
```

Signature format:

```text
X-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256>
```

The signed message is the timestamp, a period, and the exact
raw request body.

### Live Tracking

```bash
curl -N \
-H "Authorization: Bearer $CUSTOMER_TOKEN" \
http://localhost:8000/api/orders/ORDER_UUID/track
```

### AI Support

POST /api/support/ask

```json
{
  "order_id": "ORDER_UUID",
  "question": "Where is my order?"
}
```

## Getting Started

### Prerequisites

- Docker
- Docker Compose
- Git

### Environment Setup

On first-time setup:

```bash
cp .env.example .env
```

Configure database credentials, database URL, Redis URL,
JWT secret and optional Groq API credentials.

Generate a JWT signing secret:

```bash
openssl rand -hex 32
```

For competition evaluation and demonstration:

```env
ENABLE_EVAL_ACTORS=true
PAYMENT_WEBHOOK_SECRET=whsec_aiopen_r2_test
ENABLE_ROUTE_BATCHING=true
ENABLE_SURGE_DISPATCH=true
ENABLE_PUBLIC_OPS_DASHBOARD=true
```

Never commit the actual .env file or private credentials.

The known webhook secret, public dashboard and evaluation actor
endpoint are intended for synthetic competition testing only.

### Start the Application

```bash
docker compose up --build -d --scale worker=2
```

### Access Locally

- Swagger: http://localhost:8000/docs
- Operations Centre: http://localhost:8000/api/ops/dashboard
- Health: http://localhost:8000/health

Database migrations execute during API startup.

## Automated Testing

| Test | Script | Result |
|---|---|---|
| Concurrent dispatch and capacity | test_race.py | Passed |
| Offer expiry and reassignment | test_offer_expiry.py | Passed |
| Payment replay and signature security | test_payment_security.py | Passed |
| Worker outage recovery | test_worker_recovery.py | Passed |
| Route optimization unit tests | test_batching_algorithm.py | Passed |
| Live batching and stale route rejection | test_live_batching.py | Passed |
| Surge-aware dispatch | test_surge_dispatch.py | Passed |
| Rate limiting | test_rate_limit.py | Passed |
| Concurrent order idempotency and API contract | test_order_contract.py | Passed |
| 300-order simulation with bonuses | simulator.py | Passed |
| 1,000-order extended stress test | simulator.py | Passed |

### Run an Integration Test

```bash
docker compose run --rm --no-deps \
-v "$PWD/scripts:/app/scripts:ro" \
api python -m scripts.test_race
```

Replace the module name to run other API integration tests.

### Worker Recovery Test

Run locally with the API available:

```bash
python3 scripts/test_worker_recovery.py
```

This intentionally stops and restarts local dispatch workers.
Do not run it against an active production environment.

### Competition Benchmark

```bash
docker compose run --rm --no-deps \
-v "$PWD/scripts:/app/scripts:ro" \
api python -m scripts.simulator \
--riders 100 \
--orders 300 \
--arrival-seconds 90 \
--deadline-seconds 120
```

### Extended Stress Test

```bash
docker compose run --rm --no-deps \
-v "$PWD/scripts:/app/scripts:ro" \
api python -m scripts.simulator \
--riders 100 \
--orders 1000 \
--arrival-seconds 180 \
--deadline-seconds 240
```
## Feature Status

| Feature | Status |
|---|---|
| JWT authentication and role authorization | Implemented and tested |
| Order lifecycle and idempotency | Implemented and tested |
| Asynchronous rider dispatch | Implemented and tested |
| Concurrent assignment protection | Implemented and tested |
| Rider capacity enforcement | Implemented and tested |
| Offer expiry and automatic reassignment | Implemented and tested |
| GPS tracking and rider presence | Implemented and tested |
| SSE live tracking and estimated ETA | Implemented and tested |
| Payment webhook security | Implemented and tested |
| Grounded AI customer support | Implemented and tested |
| Intelligent route batching (Bonus) | Implemented and tested |
| Adaptive surge dispatch (Bonus) | Implemented and tested |
| Redis rate limiting (Bonus) | Implemented and tested |
| Persistent worker recovery | Tested locally |
| Horizontal dispatch worker scaling | Tested locally and on cloud |
| Live Operations Centre | Deployed and verified |
| 300-order competition benchmark | Passed locally and on cloud |
| 1,000-order extended benchmark | Passed locally |

## Engineering Decisions

- Persistent dispatch jobs survive worker unavailability.
- PostgreSQL transactions protect assignment correctness.
- Redis handles high-frequency rider location data.
- Independent workers support horizontal dispatch scaling.
- Route checks protect against inefficient batching.
- Adaptive radius searching reduces waiting when nearby capacity is unavailable.
- Feature flags allow independent feature enablement.
- Percentile measurements expose dispatch tail latency.
- Operational metrics provide visibility into system state.

## Current Limitations and Future Enhancements

- Production authentication, registration and payment-provider integration.
- Traffic-aware navigation and route-aware customer ETA.
- Recommended delivery sequences are not enforced navigation.
- SSE uses periodic snapshots; Pub/Sub can improve larger-scale fan-out.
- Dedicated presence indexes and cached metrics for larger dashboards.
- Promised delivery deadlines and SLA monitoring.
- Sustained production-scale throughput benchmarking.
- Distributed tracing and centralized observability.

## AI Usage Log

| Tool | Purpose |
|---|---|
| ChatGPT | Architecture brainstorming and implementation assistance |
| ChatGPT | Debugging, code review and test case generation |
| ChatGPT | Documentation and deployment troubleshooting |
| Groq | Tool-grounded AI customer support |

AI-generated suggestions were reviewed and validated through
local and cloud testing.

## Author

**Vartika Das**

Built for the Tomato Live backend engineering competition.

*Designed for correctness under concurrency, intelligent dispatch,
resilient operations and transparent customer experiences.*