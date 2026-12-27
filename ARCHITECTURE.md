# Tomato Live — System Architecture

## 1. Overview

Tomato Live is an asynchronous food delivery backend designed
around the competition scenario of 50,000 orders per day.

The system separates API request handling from background
dispatch processing, combining transactional correctness with
low-latency rider discovery.

## 2. Architecture Diagram

```mermaid
flowchart TD
    C[Customer] --> API[FastAPI Backend]
    R[Restaurant] --> API
    D[Rider] --> API
    P[Mock Payment Provider] -->|Signed webhook| API

    subgraph PG[PostgreSQL]
        DB[(Users, Orders, Payments, Offers, Events)]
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

## 3. Technology Choices

| Component | Technology | Reason |
|---|---|---|
| API | FastAPI | Async request handling and OpenAPI documentation |
| Database | PostgreSQL | Transactions, locking and durable business records |
| Geospatial storage | Redis | Fast proximity searches and rider presence |
| ORM | SQLAlchemy | Asynchronous database access |
| Migrations | Alembic | Version-controlled database schema |
| Authentication | JWT | Role-based and resource-scoped authorization |
| Tracking | SSE | Server-to-client live status updates |
| AI support | Groq | Tool-grounded customer support responses |
| Deployment | Docker and Railway | Reproducible services and horizontal worker scaling |

## 4. Logical Data Model

| Entity | Responsibility |
|---|---|
| Users | Identity and authorization roles |
| Riders | Rider identity, capacity and active order count |
| Orders | Customer, restaurant, assigned rider, payment and lifecycle state |
| Payments | Payment event processing and replay protection |
| Offers | Time-limited rider assignment proposals |
| Order events | Audit history of order transitions and assignments |
| Dispatch jobs | Persistent dispatch work and retry scheduling |

An order belongs to a customer and restaurant and may be
assigned to a rider. Orders can have multiple assignment offers
and lifecycle events but must not receive duplicate successful
assignments.

The persistent dispatch queue associates jobs with orders
requiring dispatch processing.

Redis separately maintains rider locations, presence and
rate-limiting counters.

## 5. Order Lifecycle

```mermaid
stateDiagram-v2
    [*] --> PLACED
    PLACED --> ACCEPTED
    ACCEPTED --> READY
    READY --> PICKED_UP
    PICKED_UP --> DELIVERED
    PLACED --> CANCELLED
    ACCEPTED --> CANCELLED
```

Payment verification is required before restaurant acceptance.
READY orders enter the persistent dispatch queue. Rider
assignment is recorded transactionally before pickup.

## 6. Dispatch and Concurrency

1. A restaurant marks a paid order READY.
2. The backend persists a dispatch job.
3. A dispatch worker claims eligible work using PostgreSQL
   row-level locking and SKIP LOCKED.
4. Redis identifies nearby online riders.
5. Dispatch evaluates rider capacity, route compatibility
   and adaptive search radius.
6. A time-limited offer is created transactionally.
7. Rider acceptance revalidates the offer and available
   capacity before committing the assignment.
8. Expired offers are reassigned through the retry mechanism.
9. Successful delivery releases rider capacity.

Two independently running dispatch workers share the
persistent queue without requiring process-local coordination.

## 7. Intelligent Dispatch

### Route Batching

Compatible orders may share a rider when capacity and
route constraints permit.

Haversine distance estimates are used to compare separate
and combined delivery routes. Compatibility is revalidated
during offer acceptance to prevent stale routing decisions.

### Surge-Aware Dispatch

The search radius may expand from 5 km to a bounded
maximum of 8 km when nearby capacity is insufficient.

Capacity restrictions remain enforced during surge conditions.

## 8. Security

- JWT authentication and resource ownership checks.
- Customer-scoped order idempotency.
- HMAC-SHA256 webhook verification.
- Timestamp validation and payment replay protection.
- Transactional assignment and capacity checks.
- Redis-backed per-user rate limiting.
- Private database and Redis connectivity.
- Environment-controlled evaluation and dashboard access.

The public evaluation endpoint and mock payment secret are
intended only for synthetic competition testing.

## 9. AI Support and Live Tracking

Customer tracking uses SSE to publish order status, rider
location and estimated arrival information.

ETA is estimated using geographical distance and assumed
travel speed rather than a live traffic provider.

The AI support path retrieves authorized order facts through
backend tools. Responses are grounded in available order data,
without inventing promised delivery deadlines.

## 10. Engineering Trade-offs

| Decision | Benefit | Trade-off |
|---|---|---|
| PostgreSQL dispatch queue | Durable jobs and transactional coordination | Polling and database overhead |
| Redis geospatial indexing | Fast rider discovery | Presence requires expiration and refresh |
| Haversine routing | Lightweight compatibility calculations | Does not represent actual road traffic |
| SSE snapshots | Simple one-way live tracking | Larger fan-out may need Pub/Sub |
| Transactional locking | Assignment correctness under concurrency | Lock contention can affect tail latency |
| Independent workers | Horizontal dispatch scaling | Requires shared-state coordination |
| Grounded AI tools | Reduced unsupported responses | Dependent on data availability and model service |

## 11. Deployment and Validation

The cloud deployment consists of a FastAPI service,
PostgreSQL, Redis and two dispatch worker replicas on Railway.

The dual-worker cloud benchmark completed 300 simulated
deliveries with 100 riders in 99.46 seconds.

Recorded duplicate assignments, final capacity violations,
duplicate response violations and reported errors were zero.

The extended local benchmark completed 1,000 simulated
deliveries in 184.94 seconds.

These synthetic benchmarks validate the tested workloads,
not sustained production-scale throughput.

## 12. Future Enhancements

- Traffic-aware routing and ETA.
- Event-driven tracking with Redis Pub/Sub.
- Production authentication and payment-provider integration.
- Distributed tracing and centralized observability.
- Sustained throughput and resilience benchmarking.
- Delivery SLA and promised deadline monitoring.
