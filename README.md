# 🍅 Tomato Live

### Concurrent Order Dispatch, Real-Time Tracking & AI-Powered Support

Tomato Live is a backend system designed for a food delivery platform
handling 50,000 daily orders in a city.

It combines asynchronous rider dispatch, concurrency-safe order assignment,
real-time tracking, secure payment processing and AI-powered customer support.

## Performance Highlights

| Metric | Local Load Test Result |
|---|---:|
| Riders simulated | 100 |
| Orders submitted | 300 |
| Orders successfully assigned | 300 |
| Orders successfully delivered | 300 |
| Duplicate assignments | 0 |
| Final capacity violations | 0 |
| Duplicate response violations | 0 |
| Errors | 0 |
| Median dispatch latency | 0.96 seconds |
| Simulation completion time | 95.2 seconds |

The test submitted 300 orders over 90 seconds using simulated rider
movement and accelerated delivery completion.

These results represent local load testing, not real-world delivery
times or a production SLA.

## System Architecture

```mermaid
flowchart TD
    C[Customer]
    R[Restaurant]
    D[Rider]
    P[Mock Payment Provider]

    C -->|Place order / Ask support| API
    R -->|Update order status| API
    D -->|GPS pings / Accept offers| API
    P -->|Signed webhook| API

    API[FastAPI Backend]

    subgraph PG[PostgreSQL]
        DB[(Users, Orders, Payments, Offers)]
        Q[(Dispatch Jobs Queue)]
    end

    API -->|Transactional data| DB
    API -->|Enqueue READY orders| Q
    API <-->|Location and presence| REDIS[(Redis GEO)]

    Q -->|Claim jobs| W1[Dispatch Worker 1]
    Q -->|Claim jobs| W2[Dispatch Worker 2]

    W1 -->|Find nearby riders| REDIS
    W2 -->|Find nearby riders| REDIS

    W1 -->|Create offers safely| DB
    W2 -->|Create offers safely| DB

    API <-->|Tool calling| AI[Groq AI]
    API --> T[Verified Order Facts Tool]
    T --> DB
    T --> REDIS

    API --> SSE[SSE Tracking Gateway]
    SSE -->|Live status, location and ETA| C
```

## Technology Stack

| Technology | Purpose |
|---|---|
| Python | Backend programming |
| FastAPI | REST APIs and OpenAPI documentation |
| PostgreSQL | Persistent transactional data and dispatch queue |
| Redis | Geospatial search, rider presence and rate limiting |
| SQLAlchemy | Asynchronous database operations |
| Alembic | Database migrations |
| JWT | Authentication and role-based authorization |
| SSE | Real-time customer tracking |
| Groq | AI tool calling |
| Docker Compose | Containerized application infrastructure |

## Core Features

### 1. Authentication and Authorization

- JWT-based authentication.
- Customer, restaurant, rider and admin roles.
- Resource ownership verification.
- Request validation and consistent API error responses.
- Environment-controlled actor creation for competition evaluation.

### 2. Order Lifecycle

```mermaid
flowchart LR
    A[PLACED] --> B[ACCEPTED]
    B --> C[READY]
    C --> D[PICKED_UP]
    D --> E[DELIVERED]
    A --> F[CANCELLED]
    B --> F
```

- Illegal state transitions are rejected.
- Restaurant acceptance requires successful payment.
- Idempotency keys prevent duplicate order creation.
- Reusing the same key and request returns the existing order.
- Reusing the same key with a different payload returns HTTP 409.
- Order events maintain an audit trail.
- Pickup and delivery require authorized rider assignment.

### 3. Asynchronous Dispatch

When a restaurant marks an order READY:

1. A dispatch job is created in PostgreSQL.
2. An independent worker claims the job.
3. Redis GEO identifies nearby online riders.
4. The worker checks rider availability and remaining capacity.
5. The nearest eligible rider receives an offer.
6. The rider has 30 seconds to accept.
7. Expired offers are rejected and dispatch is retried.

Dispatch processing runs outside the HTTP request lifecycle.

The order status update and dispatch job creation occur
within the same database transaction.

### 4. Concurrency Safety

The dispatch system uses multiple layers of protection:

- PostgreSQL row-level locking.
- SELECT FOR UPDATE SKIP LOCKED for concurrent workers.
- Unique database constraints on active offers.
- Atomic order assignment and rider capacity updates.
- Capacity reservation through pending offers.
- Expiry validation during offer acceptance.

These mechanisms protect against double assignment and
rider capacity violations.

#### What happens if two workers process orders simultaneously?

Workers claim available dispatch jobs using database locks.
Order and rider rows are locked before assignment-related changes.

Database constraints provide an additional layer of protection.

#### What happens if a rider accepts an expired offer?

The backend verifies the offer expiry during acceptance.
An expired offer is rejected with HTTP 409.

The worker can continue dispatching the order to another eligible rider.

### 5. Rider Location Management

- Rider coordinates are stored in Redis GEO.
- Location updates are expected every 5 seconds.
- Riders are considered offline after 60 seconds without updates.
- Nearby riders are searched within an initial radius of 5 km.
- Offline riders are excluded from dispatch eligibility.

Frequent GPS updates are handled by Redis instead of repeatedly
writing coordinates into PostgreSQL.

Redis pipelines reduce the number of network round trips.

### 6. Real-Time Tracking and ETA

Customers subscribe to their authorized order through
Server-Sent Events (SSE).

Tracking includes:

- Current order status.
- Assigned rider.
- Rider coordinates.
- Rider online/offline status.
- Estimated remaining delivery time.

ETA uses the Haversine distance, an assumed road-distance
multiplier and estimated travel speed.

The tracking stream sends updated snapshots and heartbeat messages.

ETA is unavailable when the rider is offline.

### 7. Secure Payment Processing

The mock payment webhook uses:

- HMAC-SHA256 signature verification.
- Raw request body validation.
- Timestamp verification.
- Payment amount verification.
- Unique payment event identifiers.
- Replay and duplicate payment protection.

Payment confirmation and payment event recording occur atomically.

Successful payment makes an order eligible for restaurant acceptance.
It does not automatically represent restaurant acceptance.

### 8. AI-Powered Customer Support

The support API answers questions such as:

- Where is my order?
- Why is my order late?

Groq tool calling identifies the requested information.

An authorized backend tool retrieves actual order status,
rider location, ETA and operational delay information.

Responses are constructed from verified data rather than
invented order information.

A deterministic fallback is available when the AI provider
is unavailable.

Operational delay classifications include:

- PAYMENT_PENDING
- RESTAURANT_ACCEPTANCE_PENDING
- FOOD_PREPARATION
- RIDER_ASSIGNMENT_PENDING
- RIDER_LOCATION_UNAVAILABLE
- AWAITING_PICKUP
- DELIVERY_IN_PROGRESS
- NO_ACTIVE_DELAY

These classifications identify current operational bottlenecks.
Actual lateness cannot be confirmed without a promised delivery deadline.

## Bonus Feature: Rate Limiting

Redis-based atomic rate limiting protects high-frequency endpoints.

| Endpoint | Limit per user |
|---|---:|
| AI Support | 5 requests/minute |
| Rider Location | 30 requests/minute |

Exceeding the limit returns HTTP 429 with a Retry-After header.

Normal rider location updates every five seconds require
approximately 12 requests per minute.

## API Reference

| Method | Endpoint | Purpose |
|---|---|---|
| POST | /api/eval/actors | Create evaluation actors |
| POST | /api/orders | Create an idempotent order |
| GET | /api/orders/{id} | Retrieve order details |
| POST | /api/orders/{id}/status | Update order status |
| POST | /api/riders/{id}/location | Update rider location |
| GET | /api/riders/{id}/offers | Retrieve active offers |
| POST | /api/riders/{id}/offers/{offerId}/accept | Accept a dispatch offer |
| GET | /api/orders/{id}/track | Live tracking through SSE |
| POST | /api/payments/webhook | Verify and process payment |
| POST | /api/support/ask | AI-powered order support |
| GET | /health | Infrastructure health check |

Interactive API documentation:
http://localhost:8000/docs

## Evaluation Contract

### Create Evaluation Actors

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

Protected endpoints require the appropriate bearer token.

### Create an Order

POST /api/orders

Required headers:

```text
Authorization: Bearer <customer_token>
Idempotency-Key: unique-order-key
Content-Type: application/json
```

Example request:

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

The signed message is the timestamp followed by a period
and the exact raw request body.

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

Create the environment file on first-time setup:

```bash
cp .env.example .env
```

Configure the database credentials, database URL,
Redis URL and JWT secret.

Generate a secure JWT signing secret:

```bash
openssl rand -hex 32
```

For competition evaluation:

```env
ENABLE_EVAL_ACTORS=true
PAYMENT_WEBHOOK_SECRET=whsec_aiopen_r2_test
```

Configure a Groq API key to enable AI tool calling.

The actual .env file must never be committed to GitHub.

Evaluation mode and the publicly known mock payment secret
are intended only for competition testing.
Disable evaluation mode and replace the test secret outside
the competition environment.

### Start the Application

```bash
docker compose up --build -d --scale worker=2
```

Verify the running containers:

```bash
docker compose ps
```

### Access the Application

- API: http://localhost:8000
- Swagger: http://localhost:8000/docs
- Health: http://localhost:8000/health

Database migrations execute during API startup.

## Testing

Enable evaluation mode before running the test scripts.

### Dispatch Concurrency Test

```bash
docker compose run --rm --no-deps \
-v "$PWD/scripts:/app/scripts:ro" \
api python -m scripts.test_race
```

Validates:

- Competing order assignments.
- Duplicate acceptance rejection.
- Rider capacity enforcement.
- Capacity reuse after delivery.

### Small-Scale Simulation

```bash
docker compose run --rm --no-deps \
-v "$PWD/scripts:/app/scripts:ro" \
api python -m scripts.simulator \
--riders 10 --orders 20 --arrival-seconds 10
```

### Large-Scale Simulation

```bash
docker compose run --rm --no-deps \
-v "$PWD/scripts:/app/scripts:ro" \
api python -m scripts.simulator \
--riders 100 --orders 300 --arrival-seconds 90
```

### Rate Limiting Test

```bash
docker compose run --rm --no-deps \
-v "$PWD/scripts:/app/scripts:ro" \
api python -m scripts.test_rate_limit
```

## Test Results

| Test | Result |
|---|---|
| Duplicate order prevention | Passed |
| Unauthorized access rejection | Passed |
| Illegal state transition rejection | Passed |
| Forged payment rejection | Passed |
| Duplicate payment rejection | Passed |
| Concurrent assignment safety | Passed |
| Rider capacity enforcement | Passed |
| Live location and ETA updates | Passed |
| AI grounding and prompt injection test | Passed |
| Rate limiting | Passed |
| 100-rider, 300-order simulation | Passed |

## Load Test Comparison

| Metric | Small Test | Large Test |
|---|---:|---:|
| Riders | 10 | 100 |
| Orders | 20 | 300 |
| Orders delivered | 20 | 300 |
| Duplicate assignments | 0 | 0 |
| Final capacity violations | 0 | 0 |
| Errors | 0 | 0 |
| Median dispatch latency | 0.95s | 0.96s |
| Simulation completion time | 14.04s | 95.2s |

These measurements were recorded during local development.
The large-scale benchmark preceded the addition of rate limiting.

## Design Decisions and Trade-offs

- PostgreSQL is the source of truth for transactional business data.
- Redis handles frequently changing location and presence information.
- A persistent database-backed queue preserves committed dispatch jobs
  when workers restart.
- Independent workers allow dispatch processing to scale horizontally.
- Database transactions prioritize correctness during concurrent requests.
- SSE provides lightweight, unidirectional customer tracking.
- AI responses prioritize factual accuracy over unrestricted generation.

## Current Limitations and Future Enhancements

- SSE currently uses periodic snapshots; Redis Pub/Sub can improve
  tracking fan-out at larger scale.
- ETA is distance-based rather than traffic-aware.
- Multi-order carrying capacity is supported, but optimized route
  batching is not yet implemented.
- Surge-aware rider assignment.
- Promised delivery deadlines and SLA monitoring.
- Production login, registration and payment-provider integration.
- Advanced observability dashboards and alerting.
- Production-scale infrastructure benchmarking.

## Author

**Vartika Das**

Built for the Tomato Live backend engineering competition.

*Designed for correctness under concurrency, reliable dispatch
and transparent customer experiences.*