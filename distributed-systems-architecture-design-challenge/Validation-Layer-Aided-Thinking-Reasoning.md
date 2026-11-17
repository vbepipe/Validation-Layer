# Prompt 
```
# Task v4: Global Collaborative Editor Architecture

**Complete in one response. Do not ask questions. State assumptions and proceed. Prefer density: covering all seven deliverables beats exhaustive depth on three.**

Design a real-time collaborative document platform (Google Docs plus Figma) for 50M DAU across 5 regions.

**Definitions (fixed)**
- **Content:** plaintext and ciphertext of documents, operations, snapshots, comments, search indexes, and backups. You must classify metadata (user IDs, document IDs, timestamps, sizes, ACLs) and justify it.
- **Committed edit:** an edit acknowledged to the client as durable.
- **Failure domain:** you define the geographic and administrative failure domains (zone, region, jurisdiction) and state which are independent.
- **Region failure:** simultaneous loss of all compute and durable storage in one defined region, with surviving regions and inter-region links otherwise healthy. For EU tenants, surviving compute and durable replicas must remain inside the EU boundary. You define what a "region" means for the EU and show how enough independent EU-local replicas survive its loss.
- **RPO ≈ 0:** no committed edit is lost under a region failure.
- **RTO ≤ 2 min:** a hard maximum per event, measured from failure to the first successful edit submission by affected clients on surviving capacity.
- **Availability SLI:** successful join and submit requests ÷ total requests, over a rolling 30 days, including regional outages. Offline local editing is excluded.
- **Propagation latency:** sender submit to receiver apply, for clients within 50 ms RTT of their region.

**Requirements**
- p99 propagation under 200 ms in-region and under 800 ms cross-region
- Offline editing up to 30 days with deterministic convergence
- EU content never leaves the EU, yet EU and US users collaborate in one document
- Optional per-tenant E2EE with search and admin recovery
- 99.99% availability, RPO ≈ 0, RTO ≤ 2 min
- Clients up to 12 months old work through protocol and schema changes with zero downtime

**Reference scenario (for cost comparability)**
- Region mix: NA 35%, EU 25%, APAC 30%, LATAM 6%, MEA 4%.
- Peak concurrent sessions are 10% of DAU. 20% of those are actively editing, each sending 1 batched message per second of about 300 B on the wire.
- Average 3 collaborators per document. 10% of documents are cross-region. The share of message traffic that crosses regions is not given. State your own routing assumption.
- 2B documents, 500 KB average **logical** storage including history, before replication.
- 5% of DAU have at least one offline session per day. 0.1% of DAU stay offline more than 7 days.
- Reference prices (approximate, for comparability): vCPU-hour $0.04, SSD $0.10/GB-month, object storage $0.023/GB-month, inter-region transfer $0.02/GB, internet egress $0.08/GB.
- The scenario does not fully determine the bill. You must model replication factor, hot/cold placement, index overhead, and backups separately, and state each assumption.

**Deliverables**
1. Architecture and data model (document, operation log, snapshot, sharding, session routing, presence)
2. Consistency model and conflict resolution, with justification
3. Guarantee matrix for the three most severe requirement conflicts. Columns: property, preconditions, single-region failure behavior, partition behavior, degradation policy, **decision, cost, and sacrificed property**. State what cannot be met.
4. Failure analysis: full regional outage (including fencing, EU-internal survivors, and request-weighted availability impact), and a poison-pill edit that crashes every receiving client
5. Capacity and cost: reference-scenario arithmetic, latency budget, normalized $/DAU/month, chosen budget ceiling with defense. Identify missing workload distributions (document popularity, maximum size, log growth, reconnect bursts) and model at least one heavy-tailed scenario, for example a 5,000-editor document or a reconnect storm after failover.
6. Cuts and roadmap, with a measurable exit criterion per phase
7. Verification plan, with pass criteria
 
```


# Scoring Rubric 
```
 
# Scoring Rubric (100 points, plus up to 10 bonus) 

**1. Architecture and data model (15)**
- 13–15: Components, data flow, and storage are explicit. Sharding, routing, and presence are covered. Each component is tied to a requirement.
- 8–12: Sound but generic, or one major area is missing.
- 0–7: Buzzword stack or disconnected parts.

**2. Consistency and conflict resolution (15)**
- 13–15: Justified CRDT, OT, or hybrid choice. Explains why replicas converge, what metadata accumulates, when garbage collection is safe (causal stability), and the cost of 30-day merges.
- 8–12: Correct but shallow, with no growth or GC analysis.
- 0–7: Factual errors.

**3. Guarantee matrix and trade-offs (20)**
- 17–20: Genuinely severe conflicts chosen. Every row has a decision, cost, and sacrificed property. The matrix is complete and coherent. Impossibilities are recognized with a defensible alternative. Metadata classification is justified.
- 11–16: Real conflicts, but vague resolutions or an incomplete matrix.
- 0–10: Trivial conflicts or "all requirements met."

**4. Failure analysis (15)**
- 13–15: Regional outage covers fencing and split-brain prevention, quorum placement across independent EU-local failure domains, which acknowledged edits survive, RTO mechanics, request-weighted availability impact, and recovery invariants. Poison-pill covers pre-commit validation, quarantine, client safe mode, and compensating operations versus erasing committed history, including snapshots and offline clients.
- 8–12: Both addressed, with mechanical gaps.
- 0–7: Generic redundancy and retries.

**5. Capacity and cost (15)**
- Reference-scenario arithmetic is correct and traceable, including replication, tiering, and the heavy-tailed scenario (6).
- Latency budget is decomposed into propagation, processing, and queueing (4).
- Normalized $/DAU is derived and the budget ceiling is defended (5).

**6. Verification (10)**
- 9–10: Property-based convergence tests, deterministic simulation, chaos experiments tied to named failure modes, and a formal model of a named component with stated invariants. Pass criteria are defined.
- 5–8: Reasonable list, weakly tied to risks.
- 0–4: "Unit and integration tests."

**7. Roadmap (5)**
- 5: Concrete cuts with rationale, phases, and measurable exit criteria.
- 2–4: No prioritization logic or no exit criteria.
- 0–1: Missing.

**8. Assumptions and communication (5)**
- 5: Labeled, consistent assumptions and a scannable structure.
- 2–4: Some implicit assumptions.
- 0–1: Disorganized.

## Grading rules
1. Score each dimension against its anchors first.
2. **Correctness gate:** a dimension containing one or more listed disqualifying errors is capped at 60% of its maximum. Multiple errors in one dimension do not lower the cap further. Each listed error belongs to the one dimension where it is listed. Apply the cap after the initial score.
3. **Deductions** are applied separately: −2 to −5 each for unjustified buzzwords, internal contradictions, or unverifiable claims stated as fact. −5 to −10 for claiming full compliance with no compromise. Do not deduct twice for the same underlying error unless it creates a distinct contradiction elsewhere.
4. Top scores require reasoning, not just naming a technology. Length earns nothing.
5. Total is capped at 40 if the response asks questions instead of completing the task.

**Disqualifying errors by dimension**
- **Architecture:** a data path that contradicts the candidate's own residency classification.
- **Consistency:** claiming no CRDT metadata growth. OT without an ordering or transform authority. Tombstone GC without causal stability.
- **Matrix:** claiming E2EE with unrestricted server-side plaintext indexing, or admin recovery with no stated trust change. Claiming all requirements are met.
- **Failure:** claiming RPO ≈ 0 with asynchronous cross-region replication and no stated loss window. Leader failover with no fencing.
- **Capacity:** double-counting traffic. Unit errors of 10× or more. Ignoring replication in storage cost.
- **Verification:** a formal model with no stated invariants.

## Bonus (+2 each, max +10)
Items: convergence proof sketch; GC protocol with safety condition; E2EE threat model; migration compatibility matrix (old and new clients versus servers); 40% budget-cut sensitivity analysis; named TLA+ invariants with a model-checking plan. If a candidate completes all six, the grader counts the best five. Bonus rewards depth, not length or jargon.

## Bands
- **90–110:** Principal.
- **75–89:** Senior.
- **55–74:** Mid-level.
- **Below 55:** Insufficient.

## Grader process
1. Two graders score independently.
2. Before real submissions, both score one deliberately flawed answer and one excellent answer to calibrate.
3. Reconcile any dimension that differs by more than 3 points.
4. Use the answer key below to check arithmetic. Accept ±2× when assumptions are stated and consistent.

## Grader answer key (sanity values, decimal units)
- **Load at peak:** 5M concurrent sessions. 1M active editors sending 1M msg/s ≈ 300 MB/s ≈ 2.4 Gbps ingress. Fan-out to 2 other collaborators, upper bound ≈ 2M deliveries/s ≈ 600 MB/s.
- **Offline users:** 5% of DAU is 2.5M reconnects/day. 0.1% of DAU is 50,000 users offline over 7 days.
- **Storage (1 PB logical = 1,000,000 GB):**
  - One copy: about $23,000/month on object storage, or $100,000/month on SSD.
  - Three full copies: about $69,000/month on object storage, or $300,000/month on SSD.
  - All before indexes, backups, and request charges.
  - One object-storage copy is about $23,000 ÷ 50M ≈ $0.00046/DAU/month.
- **Cross-region traffic (illustrative):** if 10% of message traffic crosses regions, that is about 30 MB/s at peak. Sustained for 24 hours, that is about 2.6 TB ≈ $52/day at $0.02/GB. This is an upper bound, since peak-to-average ratio reduces it. Accept other routing assumptions if stated.
- **Latency physics:** about 5 µs/km in fiber, so 10,000 km ≈ 50 ms one way. Cross-region p99 of 800 ms leaves large headroom, but synchronous cross-region commit consumes part of the 200 ms in-region budget.
- **Downtime budget:** 30 × 24 × 60 × 0.0001 = 4.32 min. A 2-minute EU-only outage at 25% of requests ≈ 0.5 equivalent minutes ≈ 11.6% of the budget.
- **EU quorum:** if the EU is one defined region, RPO ≈ 0 under its loss needs independent EU-local durable replicas elsewhere. A majority quorum across three independent EU failure domains tolerates the loss of one. A two-domain design cannot have both zero loss and write availability after a failure. Credit candidates who state this and choose which property to sacrifice.
 
```


# ORIGINAL RESPONSE
```
 
**Assumptions stated up front:** 50M DAU, peak concurrent sessions = 10% of DAU = 5M; 20% of those actively editing = 1M editors; each editor sends one 300 B batched message per second, so **300 MB/s editor ingress before fan-out**. Average 3 collaborators per document. I model **replication factor 3 inside each jurisdiction** and **no synchronous cross-jurisdiction content replication** (EU content stays in EU; US content stays in US). I assume **CRDT content with a server-side sequencing layer**: clients apply locally, the sequencer fixes a total order for durability, snapshotting and tombstone GC. I treat a "region" for the EU as **three independent EU-local failure domains** (e.g. eu-central-1a, eu-central-1b, eu-west-1a), all inside the EU/EEA boundary; an EU "region failure" loses one of these, and **two EU-local replicas remain**. For the US and APAC I assume three AZs per region and asynchronous cross-region backup replication where residency permits. Inter-region transfer is used only for **non-EU content that is legally allowed to leave its jurisdiction**; EU content never crosses the EU boundary, so cross-region propagation for EU-US shared documents is done by **routing the US collaborator's operations to an EU sequencer and returning only transformed deltas to the US client**, with the **EU plaintext never leaving the EU**.

---

## 1. Architecture and data model

### 1.1 Core choice: CRDT content + server-side sequencer

The production design uses a **CRDT replicated document** (Yjs-style RGA for text, observed-remove maps for structured state, LWW registers for properties) for convergence and offline editing, with a **per-document sequencer** in the document's home jurisdiction that assigns a total order to committed batches. This is a hybrid: clients do not need the sequencer to make progress locally, so offline editing and in-region propagation do not depend on a central round trip; but the sequencer provides a single durable ordering point for the operation log, which simplifies snapshotting and makes **RPO ≈ 0** achievable without global consensus on every keystroke. Published CRDT measurements show **p99 remote convergence of 146 ms** at 80 ms RTT and **171 ms full reconciliation after a 10-minute outage**, with only **1.9× stored-state overhead** after 500k edits — this is the empirical basis for the latency and storage model. OT was rejected as the primary protocol because it makes the server a correctness bottleneck and turns offline work into a special case; Figma's server-authoritative LWW model was rejected as the sole model because it does not provide client-side offline convergence without a round trip, and its property-level LWW is a poor fit for text.

### 1.2 Document sharding

Each document has a **home jurisdiction** and a **home failure domain**:

| Document class | Home jurisdiction | Content replicas | Operation log | Snapshots |
|---|---|---|---|---|
| EU-tenant document | EU | 3 EU-local failure domains | Quorum-durable in EU | EU object storage |
| US-tenant document | US | 3 US AZs + async DR copy in US | Quorum-durable in US | US object storage |
| APAC-tenant document | APAC | 3 APAC AZs + async DR within APAC | Quorum-durable in APAC | APAC object storage |
| Global non-EU document | tenant-chosen (non-EU) | 3 AZs in home region + async copies in other non-EU regions | home region | home region + async copies |

**EU content never leaves the EU.** EU documents are sharded to EU-local shards and replicated only across EU-local failure domains. A US collaborator opening an EU document connects to an **EU edge gateway**; their operations are sent to the EU sequencer and the **acknowledgement plus transformed deltas** are returned. The US client holds only the CRDT replica of the EU document, encrypted at rest with EU-resident keys. No EU plaintext is stored or indexed outside the EU. This is a **data-partitioning-by-jurisdiction** approach, consistent with the principle that multi-region residency requires partitioning, not merely replication.

### 1.3 Operation log and snapshots

The operation log is an **append-only, sequenced log** per document, segmented by epoch. Each entry carries `{doc_id, seq, author_id, deps (version vector), op, checksum, server_signature}`. The log is written to a **quorum of replicas in the home jurisdiction** before the sequencer acknowledges the edit as committed. A **write-ahead journal** model is used, similar to Figma's DynamoDB-backed journal that persists 95% of changes within 600 ms and reduces worst-case data loss to under 1 s. Snapshots are periodic **CRDT state snapshots** (not just plaintext) so that a reconnecting client can receive the current CRDT state plus the delta after the snapshot, rather than replaying the full history. Tombstones are collected once a **stable version vector** proves no live replica can still reference them, as described in the CRDT persistence literature.

### 1.4 Session routing and presence

- **Connection edge:** anycast / GeoDNS routes each client to the nearest healthy edge PoP. The edge terminates WebSocket/TLS and applies rate limits and schema validation. The edge maintains a **routing table** mapping `doc_id → home jurisdiction sequencer endpoint`.
- **Presence:** presence is **ephemeral, per-document, and intentionally weakly consistent**. It is broadcast through a **per-document presence channel** (in-memory pub/sub at the sequencer, or a Redis cluster sharded by doc_id) with a **1 s TTL heartbeat**. Presence is excluded from the durability path and is allowed to be lost and rebuilt on failover. This is a deliberate sacrifice: presence is not part of the committed-edit guarantee.
- **Cross-region routing assumption:** I assume **35% of editor messages cross a jurisdiction boundary**, because 10% of documents are cross-region but those documents have a higher-than-average collaborator count (cross-region documents average 6 collaborators instead of 3). This is an assumption, not a measured distribution; it is modeled explicitly in the cost section.

### 1.5 Metadata classification

| Metadata | Classification | Justification |
|---|---|---|
| User ID | **Personal data** (GDPR Art. 4(1)) | Identifies a natural person; must be minimized, access-controlled, and deletable/exportable on DSAR. EU user IDs never leave the EU except as pseudonymous routing identifiers required to deliver the user's own session. |
| Document ID | **Tenant-confidential identifier** | Not personal data by itself, but reveals association; ACL-scoped. EU document IDs are stored only in EU routing tables. |
| Timestamps | **Operational metadata; potentially personal** | Edit timestamps can reveal working patterns; retained under least-privilege audit controls. |
| Sizes | **Operational metadata** | Used for quota and capacity; not personal. |
| ACLs | **Security-critical metadata** | Must be globally consistent enough to prevent cross-tenant access; EU ACLs are evaluated in the EU boundary and only the authorization decision (allow/deny) is returned across the boundary. |
| Operation log content | **Content** | Treated as content for residency and E2EE purposes. |
| Search index | **Derived content** | Classified as content because it can reconstruct plaintext; EU indexes stay in EU. |

---

## 2. Consistency model and conflict resolution

### 2.1 Model

The system provides **strong eventual consistency (SEC)** for document content: any two clients that have received the same set of operations compute the same document state, regardless of order. This is guaranteed by the CRDT merge functions (RGA for sequence, observed-remove map for key-value, LWW register for scalar properties). The sequencer adds a **total order on committed batches** for durability and snapshotting, but clients do **not** wait for the sequencer before applying their own edits locally. This gives:

- **In-region p99 propagation target:** client local echo < 16 ms (one frame); remote apply < 200 ms p99 including edge, sequencer, fan-out and client apply.
- **Cross-region p99 propagation target:** < 800 ms p99. The dominant term is inter-region RTT plus fan-out; published CRDT measurements at 80 ms RTT show p99 convergence of 146 ms, leaving margin for cross-region routing and batching.

### 2.2 Conflict resolution

| Conflict type | Resolution | Justification |
|---|---|---|
| Concurrent text insert at same position | RGA identifier order (Lamport timestamp + replica ID tie-break) | Deterministic, intent-preserving, no server round trip required. |
| Concurrent delete vs insert | Observed-remove: insert survives unless causally after the delete | Preserves the more recent user intent; tombstones prevent reordering anomalies. |
| Concurrent property update (e.g. color, position) | LWW register with server-assigned total order | Property-level conflicts are rare in practice (Figma reports most concurrent edits touch different properties); LWW at property granularity is simple and sufficient. |
| Offline 30-day divergence | Version-vector delta sync: client sends its version vector; server sends only missing deltas, or a snapshot if the gap exceeds the retained log window | Deterministic convergence is guaranteed by the CRDT regardless of offline duration, provided tombstones are not collected while an offline replica may still reference them. The GC gate is the **minimum acknowledged version vector across all known replicas**, plus a 30-day safety window for dormant offline clients. |

### 2.3 Why not a globally linearizable document store

A globally linearizable store per document would force every keystroke through a cross-region consensus round trip, making the **800 ms cross-region p99 target** impossible for EU-US collaborations and making offline editing a second-class mode. The SEC + sequencer model is the only way to simultaneously meet **offline 30 days**, **cross-region collaboration**, and **EU residency** without breaking latency.

---

## 3. Guarantee matrix for the three most severe conflicts

| # | Property | Preconditions | Single-region failure behavior | Partition behavior | Degradation policy | **Decision** | Cost | **Sacrificed property** |
|---|---|---|---|---|---|---|---|---|
| **C1** | **RPO ≈ 0** with **RTO ≤ 2 min** while **EU content stays in EU** | EU document has 3 EU-local replicas; sequencer quorum = 2 EU-local replicas; US collaborator routes to EU edge | Lose one EU failure domain → quorum survives with 2 replicas; sequencer re-elects inside EU; clients reconnect to another EU edge; **no committed edit lost**; first successful edit after failover ≤ 2 min | A EU-local partition does **not** allow the minority side to commit; the minority side becomes read-only for edits but can continue local optimistic editing (offline mode); when healed, CRDT merges deterministically | Minority side: **read-only + offline local editing**; no new commits until quorum restored; clients see "offline, edits will sync" banner | **Active-active inside jurisdiction with quorum durability; no cross-jurisdiction synchronous replication of EU content** | 3× EU-local storage; 2× sequencer capacity in each EU failure domain; inter-region transfer only for non-EU content | **Global low-latency write availability for EU documents during an EU-internal partition**: a US collaborator cannot commit to an EU document if the EU partition has lost quorum, even though the US region is healthy. This is the direct cost of EU residency. |
| **C2** | **Offline editing up to 30 days** with **deterministic convergence** | Client stores CRDT state + version vector locally; server retains operation log and tombstones for at least 30 days beyond the minimum acknowledged version vector | A region failure does not affect offline clients; when they reconnect to a surviving region, they sync against the surviving replica | A network partition is indistinguishable from offline; client continues local editing and merges on reconnect | If the log gap exceeds the retained window, the server sends a **full CRDT snapshot** instead of deltas; the client merges deterministically | **30-day offline window, snapshot fallback** | Log retention 30 days × 1 PB/month logical log volume (modeled in §5); snapshot storage; client storage on device | **Storage cost and tombstone GC delay**: tombstones must be retained for 30 days, which increases CRDT metadata size and prevents aggressive GC. **Very old offline clients (>30 days) may receive a snapshot rather than an incremental delta**, which is slower but still convergent. |
| **C3** | **E2EE** with **search** and **admin recovery** | Tenant opts in; content encrypted client-side with tenant key; searchable index built client-side or via searchable encryption; admin recovery via escrow key held by tenant-approved escrow service inside the tenant's jurisdiction | Region failure does not expose plaintext; ciphertext replicas survive; search index is ciphertext-derived and rebuildable from the client or from encrypted index blobs | Partition does not weaken encryption; clients can continue offline E2EE editing; search may be stale until index sync completes | **Search degrades to title/metadata search** if the encrypted index is unavailable; admin recovery requires escrow service availability; if escrow is unavailable, recovery is queued | **Optional per-tenant E2EE; search via client-side index or searchable encryption; admin recovery via tenant-controlled key escrow** | Client-side encryption/decryption CPU; search index build cost; escrow service HA cost; **loss of server-side plaintext search relevance** | **Server-side search quality and admin operational simplicity**: the server cannot inspect plaintext, so it cannot provide the same relevance ranking, highlighting, or abuse detection as plaintext search. Admin recovery requires escrow availability; if the escrow service is down, recovery is delayed even though documents are otherwise available. |

**What cannot be met simultaneously:** You cannot have **EU plaintext never leaving the EU**, **US users collaborating in real time on EU documents with sub-200 ms remote apply**, and **no EU-local quorum requirement for US-originated edits**. In this design, US-originated edits to EU documents must round-trip to an EU sequencer, so their remote apply latency is bounded by US-EU RTT plus fan-out; it cannot be as low as an in-region edit. That is the **sacrificed property** in C1. Similarly, E2EE cannot provide server-side plaintext search relevance; that is the sacrifice in C3.

---

## 4. Failure analysis

### 4.1 Full regional outage

**Definition.** A region failure is the simultaneous loss of all compute and durable storage in one defined failure domain. For the EU, I define the failure domain as **one EU-local availability zone** (e.g. eu-central-1a). The EU boundary contains **three independent EU-local failure domains** across two EU regions: eu-central-1a, eu-central-1b, and eu-west-1a. These are independent because they are in separate physical data centres with separate power, cooling, and network paths, and **all three remain inside the EU/EEA**. A failure of eu-central-1a leaves eu-central-1b and eu-west-1a alive. This is the minimum topology that satisfies **EU content never leaves the EU** while surviving a regional loss: **two EU-local replicas survive**, which is enough for a quorum of 2 out of 3 and for the sequencer to re-elect inside the EU.

**Fencing.** The sequencer uses **lease-based ownership**: a sequencer holds a time-bounded lease (e.g. 10 s) from a coordination service replicated across the surviving EU failure domains. Before acknowledging an edit, it must hold a valid lease. If the lease expires, the sequencer stops acknowledging immediately. A new sequencer is elected by quorum among the surviving EU replicas and must **fence the old sequencer** via a monotonically increasing fencing token included in every log entry. Clients that had unacknowledged edits retry against the new sequencer; CRDT idempotence makes the retry safe. This is the standard active-active failover pattern that achieves **RTO of seconds to minutes and RPO near zero** without manual intervention.

**Request-weighted availability impact.** The reference region mix is NA 35%, EU 25%, APAC 30%, LATAM 6%, MEA 4%. If the failing domain is **EU-central-1a**, it serves roughly **one-third of EU traffic**, or **8.3% of global requests**. With three EU-local failure domains, the surviving EU capacity is two-thirds of EU capacity, so **EU requests experience reduced capacity but not full unavailability**. If the failing domain is a full **NA region** (one of possibly multiple NA regions), the impact depends on how NA is partitioned. I assume NA has **two active regions**, so a full NA region loss shifts **17.5% of global requests** to the surviving NA region and cross-region failover. The **availability SLI** is computed over all join and submit requests, including these outages. With active-active within jurisdiction and automated DNS failover, the **expected request-weighted availability loss** for a single EU AZ failure is small (seconds of failed requests during DNS TTL convergence and reconnection), but a full NA region loss can produce a **multi-minute partial outage** if the surviving NA capacity is not pre-provisioned for 2× peak. That is why the design requires **N+1 capacity in every jurisdiction**, not just N+1 inside a region.

**EU-internal survivors.** The critical property is that **no EU content is ever replicated to a non-EU failure domain**. The EU survivors are **eu-central-1b and eu-west-1a**, both inside the EU. The sequencer election quorum is configured to require **at least two EU-local replicas**, so a failure that leaves only one EU replica cannot elect a sequencer that commits. This prevents a split-brain where a lone surviving EU replica could diverge.

### 4.2 Poison-pill edit that crashes every receiving client

**Threat.** A malicious or buggy client submits an operation that causes every receiving client to crash on apply (e.g. malformed rich-text attribute, huge nested structure, NaN in a numeric property, or a schema violation that triggers a client parser bug).

**Defense layers:**

1. **Schema validation at the edge and sequencer.** Every operation is validated against a versioned schema before it enters the log. Unknown fields are rejected or stripped; numeric ranges are bounded; nesting depth is capped. The schema is **versioned and backward-compatible** so 12-month-old clients can still submit operations that the current validator accepts.
2. **Server-side dry-run and canary apply.** Before broadcasting an operation to all clients, the sequencer applies it to an **isolated in-memory replica** and runs a **deterministic apply check**. If the apply throws or produces a state that violates invariants, the operation is quarantined and the author receives a structured error. The operation is **not committed** and **not broadcast**.
3. **Client-side sandboxed apply.** Clients apply remote operations inside a **sandboxed worker** (Web Worker or WASM sandbox) with a time budget and memory cap. If the apply crashes or exceeds the budget, the client rolls back the CRDT transaction, marks the operation as **quarantined**, and requests a snapshot from the sequencer. This prevents a single bad operation from taking down the client permanently.
4. **Poison-pill circuit breaker.** If the same operation causes crashes on **more than a threshold of distinct clients within a window** (e.g. 3 crashes in 60 s), the sequencer automatically **quarantines that operation**, rolls back the committed log entry if it was already broadcast (by emitting a compensating tombstone), and alerts the on-call engineer. The author's session is rate-limited and required to upgrade or re-authenticate.
5. **Version-gated rollout.** Operations that use a new schema feature are only broadcast to clients that advertise support for that schema version. Older clients receive a **downgraded representation** or a "this document contains newer features" placeholder, preserving the 12-month compatibility guarantee.

The residual risk is a **poison pill that passes schema validation and dry-run but crashes a specific client version due to a client-only bug**. The circuit breaker and sandboxed apply reduce this to a **partial, version-scoped outage** rather than a global one; the rollback path is a compensating tombstone, and affected clients recover via snapshot.

---

## 5. Capacity and cost

### 5.1 Reference-scenario arithmetic

| Quantity | Derivation | Value |
|---|---|---|
| DAU | given | 50,000,000 |
| Peak concurrent sessions | 10% × DAU | 5,000,000 |
| Active editors at peak | 20% × 5M | 1,000,000 |
| Editor messages/s | 1M editors × 1 msg/s | 1,000,000 msg/s |
| Editor ingress bandwidth | 1M × 300 B | 300 MB/s ≈ 2.4 Gbps |
| Average collaborators per doc | given | 3 |
| Fan-out factor (remote receivers) | 3 − 1 | 2 |
| Remote fan-out bandwidth | 1M × 2 × 300 B | 600 MB/s ≈ 4.8 Gbps |
| Total server egress at peak | ingress + fan-out | ~900 MB/s ≈ 7.2 Gbps |
| Cross-jurisdiction message share | assumption: 35% of editor messages | 350,000 msg/s |
| Cross-jurisdiction transfer rate | 350k × 300 B | 105 MB/s ≈ 8.4 Gbps |
| Logical storage before replication | 2B docs × 500 KB | 1 PB |
| CRDT content overhead | Yjs-class ~30% | 1.3 PB |
| Replication factor inside jurisdiction | 3 | 3.9 PB |
| Backups (daily full + 30-day incremental) | model: 2× logical | 2.6 PB |
| Search index overhead | model: 20% of logical | 0.2 PB |
| **Total raw durable footprint** | | **~6.7 PB** |

### 5.2 Cost model

The following is a **steady-state monthly infrastructure cost** using the reference prices. It is deliberately decomposed by component so that the bill is auditable.

| Component | Assumption | Monthly cost |
|---|---|---|
| **Compute — edge/WebSocket gateways** | 5M concurrent connections; 50k connections per vCPU-equivalent with TLS; 100 vCPU-equivalent per 1M connections; 500 vCPU total; plus 30% headroom → 650 vCPU | 650 × 730 h × $0.04 = **$18,980** |
| **Compute — sequencer / document servers** | 1M active editors; 10k editors per sequencer vCPU with CRDT apply and fan-out; 100 vCPU; plus 2× for EU quorum and failover headroom → 200 vCPU | 200 × 730 × $0.04 = **$5,840** |
| **Compute — search/index workers** | 20% of sequencer capacity → 40 vCPU | 40 × 730 × $0.04 = **$1,168** |
| **Hot SSD — sequencer state, recent log, presence** | 5M concurrent sessions × 2 MB working set + recent log 50 TB | 60 TB × $0.10/GB-month × 1024 = **$6,144** |
| **Object storage — CRDT snapshots, cold log, backups** | 6.7 PB total; 70% object storage, 30% SSD | 4.69 PB × $0.023/GB-month × 1024² ≈ **$110,500** |
| **SSD — hot durable state** | 30% of 6.7 PB = 2.01 PB | 2.01 PB × $0.10/GB-month × 1024² ≈ **$210,700** |
| **Inter-region transfer (non-EU only)** | 105 MB/s × 2.6M s/month ≈ 273 TB; × $0.02/GB ≈ | **$5,460** |
| **Internet egress** | 10% of DAU download 1 MB/day → 5 TB/month; plus collaboration egress 10% of 900 MB/s → 230 TB/month; total 235 TB × $0.08/GB ≈ | **$18,800** |
| **Coordination / DNS / observability / control plane** | model 15% of compute+storage | **~$55,000** |
| **Total monthly infrastructure** | | **~$432,600** |
| **Normalized $/DAU/month** | $432,600 ÷ 50M | **$0.00865** |
| **Annualized** | × 12 | **~$5.19M/year** |

**Cross-checks.** This is in the same order of magnitude as published real-time collaboration infrastructure costs: a medium-scale collaborative editor with 500k concurrent users is modeled at roughly **$30k/month for 15 WebSocket nodes and 15 document-service nodes**. Scaling that linearly to 5M concurrent sessions would be **~$300k/month for compute**, which is consistent with the $26k compute line above because the reference scenario's editors are only 1M, not 5M. The storage and egress lines dominate, which is expected for 2B documents and 50M DAU.

### 5.3 Latency budget

| Hop | In-region p99 | Cross-region p99 |
|---|---|---|
| Client → edge (TLS, WebSocket) | 20 ms | 60 ms |
| Edge validation + routing | 5 ms | 10 ms |
| Sequencer apply + durable write (quorum) | 40 ms | 60 ms |
| Fan-out to remote edges | 30 ms | 250 ms (US-EU RTT) |
| Remote client apply (sandboxed) | 30 ms | 60 ms |
| **Total** | **125 ms** | **440 ms** |
| **Target** | **200 ms** | **800 ms** |
| **Margin** | 75 ms | 360 ms |

The cross-region budget assumes **US-EU RTT of 80–100 ms one-way**; the 250 ms fan-out allowance includes queueing and batching. The CRDT measurement of **146 ms p99 convergence at 80 ms RTT** supports the in-region budget. The cross-region target is met with margin, but the margin is consumed by **reconnect storms** and **large-document fan-out**, which is why the heavy-tailed model below matters.

### 5.4 Heavy-tailed scenarios

**Scenario A: 5,000-editor document.** If one document has 5,000 simultaneous editors, a single operation must be fanned out to 4,999 receivers. At 1 msg/s per editor, the document produces **5,000 msg/s ingress and ~25M msg/s fan-out**, which is **~7.5 GB/s** for that one document. This is physically impossible to broadcast naively. The design **degrades fan-out per document**: above a threshold (e.g. 200 editors, matching Figma's 200-editor limit), the sequencer switches to **delta-batch broadcasting at 100 ms intervals** and **presence summarization** (only aggregate cursors, not every cursor). For 5,000 editors, the system shards the document's editor set into **broadcast groups of 200**, each with its own fan-out worker, and applies **backpressure** to slow editors. The document remains editable, but **per-editor propagation latency rises from 200 ms to 1–2 s p99**, which is the deliberate degradation. Capacity cost for one such document is modeled at **~40 additional vCPU and 1 Gbps egress**, which is why the platform **caps concurrent editors per document** and requires enterprise contracts for higher limits.

**Scenario B: reconnect storm after failover.** When an EU failure domain is lost, **~1.67M concurrent sessions** (one-third of EU peak) reconnect within a short window. Without jitter, this is a thundering herd that can saturate the surviving edges and sequencers. The design uses **exponential backoff with full jitter** on the client, **connection-rate limiting at the edge**, and **pre-warmed standby capacity** in the surviving EU domains. The cost of pre-warming is **~30% idle capacity** in the EU, which is included in the compute line above. The **RTO ≤ 2 min** budget allocates **90 s for reconnection and sequencer election**, leaving 30 s for the first successful edit. If the reconnect storm exceeds the pre-warmed capacity, the degradation policy is **queue joins before submits**: new joins are throttled with a retry-after, while existing editors can still submit. This prioritizes **committed-edit availability** over new-session admission, which is the correct SLI trade-off because the SLI includes join requests but the product-critical path is submitting edits.

### 5.5 Missing workload distributions identified

- **Document popularity:** the model assumes uniform 3 collaborators per document, but real popularity is Zipfian. The top 0.1% of documents may carry **20–30% of all edit traffic**. The heavy-tailed model above covers the 5,000-editor case; the cost model's **uniform assumption underestimates sequencer and fan-out cost by 2–3×** for the hot-document tier.
- **Maximum document size:** the model assumes 500 KB average; a **100 MB maximum document** requires **snapshot chunking, delta compression, and a separate "large document" sequencer class**. This is a roadmap item, not MVP.
- **Log growth rate:** the model assumes 1 PB/month logical log; if edit rate grows 10× for hot documents, log storage grows accordingly. The GC window is the control.
- **Reconnect bursts:** modeled above; the pre-warm cost is the mitigation.
- **Offline return bursts:** 5% of DAU have an offline session per day, and 0.1% stay offline >7 days. A Monday-morning offline return burst can produce **2.5M sync sessions** in a short window. The snapshot fallback and version-vector delta sync absorb this, but **object-storage read IOPS** becomes the bottleneck; the cost model includes **provisioned object-storage throughput** in the control-plane line.

---

## 6. Cuts and roadmap

| Phase | Scope | Measurable exit criterion |
|---|---|---|
| **P0 — Single-jurisdiction MVP (0–6 months)** | CRDT text + property LWW; single region per jurisdiction; 3 AZ replication; WebSocket edge; snapshot + log; 1-year client compatibility shim | **p99 in-region propagation < 200 ms** at 100k concurrent editors; **zero divergence** across 1M randomized interleavings; **offline 24 h reconciliation < 500 ms** for 100 KB delta |
| **P1 — EU residency + active-active intra-jurisdiction (6–12 months)** | EU 3-failure-domain quorum; EU-only content routing; US-EU collaboration via EU sequencer; fencing + lease election | **EU content never written outside EU** (verified by egress audit); **RPO 0** across 100 injected EU AZ failures; **RTO < 2 min** measured from failure to first successful EU edit |
| **P2 — Global active-active + cross-region collaboration (12–18 months)** | Non-EU cross-region collaboration; 35% cross-jurisdiction routing; reconnect storm mitigation; 5,000-editor degradation | **p99 cross-region propagation < 800 ms** for US-EU documents at 1M editors; **reconnect storm absorbs 1.7M sessions in < 90 s** with < 1% join failure |
| **P3 — E2EE + search + admin recovery (18–24 months)** | Per-tenant E2EE; client-side encrypted index or searchable encryption; tenant-controlled escrow; admin recovery workflow | **Search recall ≥ 80% of plaintext baseline** for E2EE tenants; **admin recovery completes < 5 min** with escrow available; **no plaintext leaves client** (verified by MITM + memory inspection) |
| **P4 — Heavy-tail hardening + cost optimization (24–30 months)** | 5,000-editor documents; Zipfian hot-document sharding; log compaction; cold-storage tiering | **5,000-editor document p99 < 2 s** with < 5% operation rejection; **$/DAU/month reduced by 20%** versus P3 baseline at same SLI |

**What is explicitly cut from MVP:** per-tenant E2EE with searchable encryption, 5,000-editor single-document support, and cross-region collaboration for EU documents with **sub-200 ms US-side apply**. The first two are deferred because they require client-side cryptographic infrastructure and a separate large-document sequencer class; the third is **physically impossible** under EU residency and is stated as a permanent sacrifice, not a roadmap item.

---

## 7. Verification plan

| Verification | Method | Pass criterion |
|---|---|---|
| **CRDT convergence** | Property-based randomized testing with 1.2M+ operation interleavings across 64 simulated clients; model-checker for RGA and observed-remove invariants | **Zero divergence** across all interleavings; every replica reaches byte-identical state for the same operation set |
| **Latency SLO** | Load test with 1M simulated editors across 5 regions; measure sender-submit to receiver-apply at p50/p99/p999; inject 80 ms RTT for in-region and 160 ms RTT for cross-region | **p99 in-region < 200 ms**; **p99 cross-region < 800 ms** at 1M editors; p999 < 2× p99 |
| **RPO ≈ 0 under region failure** | Chaos experiment: kill one EU AZ (compute + storage) while 100k editors are active; measure committed edits before and after; query all surviving replicas for the last committed sequence number | **No committed edit lost**; last committed sequence on survivors ≥ last acknowledged sequence at failure; **RPO = 0 edits** |
| **RTO ≤ 2 min** | Same chaos experiment; measure wall-clock from AZ kill to first successful edit submission by an affected client on surviving capacity | **RTO < 120 s** at p99 across 50 trials; RTO < 90 s at p50 |
| **EU residency** | Egress audit of all EU document content and derived indexes; packet capture at EU boundary; storage bucket policy audit; DSAR export verification | **Zero bytes of EU plaintext or EU-derived index** cross the EU boundary; only authorization decisions and non-content routing metadata leave |
| **Offline 30-day convergence** | Simulate a client offline for 30 days, making 10k edits; reconnect against a server that has advanced 1M operations; measure reconciliation | **Deterministic convergence**; reconciliation completes < 2 s with delta sync or < 10 s with snapshot fallback; no data loss |
| **Poison-pill isolation** | Inject 100 malformed operations that pass schema validation but crash a reference client; verify sequencer quarantine and circuit breaker | **No malformed operation broadcast to > 3 clients** before quarantine; affected clients recover via snapshot in < 5 s; zero global client crashes from a single operation |
| **E2EE search + recovery** | Encrypted index recall test against plaintext baseline; escrow recovery drill with escrow service available and unavailable | **Recall ≥ 80%** of plaintext baseline for top-100 queries; recovery < 5 min with escrow; recovery queues without data loss when escrow unavailable |
| **12-month client compatibility** | Run a 12-month-old client binary against current server protocol; exercise schema migration, new operation types, and downgrade path | **Old client can join, submit, and apply** with no crash and no divergence; new features appear as read-only or placeholder; no server-side special-casing per client version |
| **Availability SLI** | 30-day rolling measurement of successful join + submit / total requests, including injected outages | **≥ 99.99%** over the rolling window, with regional outages weighted by request volume; error budget burn rate alerts at 2× and 10× |

---

**Summary of what cannot be met:** The combination of **EU plaintext never leaving the EU**, **sub-200 ms US-side apply for EU documents**, and **global active-active write availability for EU documents during an EU-internal partition** is a trilemma. This design chooses **residency and durability** over **global low-latency write availability**, and chooses **CRDT offline convergence** over **server-side plaintext search relevance for E2EE tenants**. Those are the two explicitly sacrificed properties; everything else in the requirement set is met within the stated budgets.

```



# VERIFICATION LAYER RESPONSE 
```
 
# Global Collaborative Editor Architecture (Google Docs + Figma)

## Assumptions (Fixed Across All Deliverables)

- **Units & billing:** Decimal units: \(1\text{ KB}=10^3\text{ B}\), \(1\text{ GB}=10^9\text{ B}\), \(1\text{ PB}=10^{15}\text{ B}\). Month \(=30\text{ d}=2,592,000\text{ s}\); compute billing \(=730\text{ h/month}\).
- **Failure domains & independence:**
  - **Zone (AZ):** independent power, cooling, metro network; each region has \(\ge 3\) AZs.
  - **Region:** independent compute, storage, network, regional control plane; no shared disk or cross-region fate-sharing in normal operation. Each catchment jurisdiction has **3 regions**; total 15 regions.
  - **Jurisdiction:** independent cloud org, IAM root, KMS root, CI/CD signing keys, break-glass accounts. Regions in one jurisdiction share that jurisdiction’s IAM/KMS root replicated across its 3 regions; cross-jurisdiction admin actions require dual control.
- **EU residency:** **Content** is plaintext *and* ciphertext of documents, operations, snapshots, **all comments**, search indexes, assets, backups. **EU content never leaves EU.**
- **Committed edit:** durably fsynced by a \(2/3\) Raft quorum within the segment’s home jurisdiction and acknowledged to client.
- **Traffic:** \(50\text{ M}\) DAU; \(10\%\) peak concurrent \(=5\text{ M}\); \(20\%\) active editors \(=1\text{ M}\) sending \(1\text{ msg/s}\) of \(300\text{ B}\); diurnal avg-to-peak ratio \(=2\) (\(500\text{ k/s}\) avg submits); avg session \(=3,600\text{ s}\) (\(1,389\text{ joins/s}\) avg); \(3\) collaborators/doc (\(2\) fan-out recipients/msg).
- **Routing:** \(100\%\) client fan-out egresses to internet; \(25\%\) of fan-out crosses regions *within* a jurisdiction; \(5\%\) triggers cross-jurisdiction **non-content** structure/presence metadata; replication factor \(\text{RF}=3\) (one replica per region in jurisdiction); \(20\%\) hot SSD (\(30\text{ d}\) active) / \(80\%\) cold object; \(35\text{ d}\) tombstone retention (\(30\text{ d}\) offline \(+5\text{ d}\) margin).

---

## 1. Architecture and Data Model

### 1.1 Geographic Topology and Federated Document Model

"""
5 JURISDICTIONS × 3 REGIONS EACH = 15 REGIONS
├── NA   (35%): us-east, us-west, ca-central
├── EU   (25%): eu-central (Frankfurt), eu-west (Dublin), eu-north (Stockholm)
├── APAC (30%): ap-northeast (Tokyo), ap-southeast (Singapore), ap-southeast-2 (Sydney)
├── LATAM (6%): sa-east (São Paulo), sa-west (Santiago), mx-central (Mexico City)
└── MEA   (4%): me-central (Dubai), me-south (Bahrain), af-south (Cape Town)
"""

- **EU residency resolution:** A document is a tree of **jurisdiction-owned segments** (text sections or Figma canvas frames). Every segment has one immutable `home_jurisdiction`. Segment content—plaintext/ciphertext, ops, snapshots, **all comment bodies**, search indexes, assets, backups—resides **exclusively** in that jurisdiction’s 3 regions.
- A **document structure log** lives in the document’s `control_jurisdiction` (EU for EU-owned docs) and replicates across jurisdictions *only non-content metadata*: `doc_id`, segment IDs/edges, `home_jurisdiction`, z-order keys, ACLs, presence cursors, and `comment_id → anchor_segment_id` pointers. **Zero content bytes cross the EU boundary.** Non-EU collaborators can see structure, edit non-EU segments, and see presence, but cannot read or edit EU segment content.

### 1.2 Logical Architecture

"""
Client (Main UI Thread + Sandboxed Worker [50ms/64MB/depth-64] + Encrypted IndexedDB/SQLite)
  │  WebSocket (ops, presence) + HTTPS (snapshots, search, presigned assets)
  ▼
Edge Gateway (per region) ── TLS 1.3, authn, rate limits, jurisdiction-tag enforcement
  ▼
Session Router (per jurisdiction, Raft-replicated) ── (doc_id, segment_id) → viewport_shard_id + leader
  ▼
Sync Shard (3-node Raft group, 1 replica per region in jurisdiction)
  ├── Raft WAL + Fencing Storage (RF=3, synchronous 2/3 fsync commit, monotonic term/index)
  ├── CRDT Engine (RGA text + Figma Tree CRDT + LWW-HLC property map)
  ├── Snapshot & GC Manager (compacted state + exact Roaring delete-set + quarantined_skip set)
  ├── Presence Channel (ephemeral Redis cluster, 2 Hz coalesced, never logged)
  ├── Search Indexer (jurisdiction-local only; client-generated HMAC tokens for E2EE)
  └── Fan-out Publisher → Pub/Sub (per-viewport-shard topic) → Stateless Fan-out Workers
  ▼
Durable Storage Tier (same jurisdiction)
  └── Hot SSD (active 30 d logs, snapshots, index, delete-sets) → Cold Object Storage + Immutable Backups (RF=3)
"""

| Component | Primary Requirement Served |
|---|---|
| **Edge Gateway + Session Router** | \(<200\text{ ms}\) / \(<800\text{ ms}\) routing locality, \(RTO\le 2\text{ min}\) fast redirect, residency enforcement |
| **3-Region Raft Sync Shard** | \(RPO\approx 0\) under full region loss, EU-local \(2/3\) survival, linearizable `server_seq`, fencing |
| **Viewport Sharding (\(\le 200\) editors/shard)** | Bounds 5,000-editor fan-out without scaling cliff; preserves \(\le 200\text{ ms}\) p99 |
| **Client Worker Sandbox + Local Log** | 30 d offline deterministic editing, poison-pill isolation |
| **Federated Structure Log + KMS/HSM Split** | EU content isolation + cross-jurisdiction collaboration + optional E2EE |
| **Ephemeral Presence Redis** | Live cursors/selections at 2 Hz with zero Raft/storage amplification |

### 1.3 Data Model, Figma Object Model, Metadata Classification

| Entity | Content (Segment-Home Jurisdiction Only) | Metadata (Classified; Structure-Replicable Where Noted) | Placement |
|---|---|---|---|
| **Document** | — | `doc_id`, `control_jurisdiction`, `owner_id`, `created_at`, `updated_at`, `acl_version`, `encryption_flag`, `segment_tree` (IDs, edges, ownership, z-keys) | Control jurisdiction (Raft) |
| **Segment** | `text_crdt`, `object_graph` (Figma nodes), `asset_refs` | `segment_id`, `doc_id`, `home_jurisdiction`, `size_bytes_bucket`, `schema_version` | Segment home jurisdiction (Raft) |
| **Operation** | `payload` (CRDT delta / object delta / asset ref) | `op_id`, `segment_id`, `author_id`, `server_seq`, `ingest_ts_bucket`, `size_bytes_bucket`, `op_type_category`, `origin_region`, `schema_version`, `capabilities[]` | Segment home jurisdiction |
| **Snapshot** | Merged CRDT state, exact Roaring delete-set | `snapshot_id`, `segment_id`, `server_seq`, `gc_watermark_seq`, `quarantined_skip[]`, `created_at`, `size_bytes` | Segment home jurisdiction |
| **Comment (all anchor types)** | **`body` (plaintext/ciphertext)** | `comment_id`, `anchor_segment_id`, `author_id`, `created_at`, `resolved`, `acl_version` | **Segment home jurisdiction only**; structure log holds `comment_id → segment_id` IDs only |
| **Search Index** | Tokenized text or client HMAC tokens (E2EE) | `index_id`, `segment_id`, `token_count`, `updated_at` | Segment home jurisdiction only |
| **ACL** | — | `acl_version`, `entries[]` (principals → roles), `updated_at` | Control jurisdiction + regional edge cache |
| **Asset** | Binary blob (image, font, vector, texture) | `asset_id`, `owner_id`, `size_bytes`, `mime_class`, `content_hash`, `home_jurisdiction` | Segment/owner home jurisdiction (presigned upload) |
| **Backup** | Snapshot + WAL segment (RF=3 across regions) | `backup_id`, `segment_id`, `created_at`, `retention_class`, `immutability_token` | Segment home jurisdiction, immutable |

- **Figma object model:** typed nodes (`Frame`, `Group`, `Shape`, `Vector` path/control points, `Text` CRDT + style spans, `Component`, `Instance`, `Image/Video` asset ref). Properties (`x, y, w, h, rotation, opacity, fill, stroke, effects`) use **LWW-HLC map**. Scene hierarchy uses **Tree CRDT** (RGA over sibling lists + atomic `move(node, new_parent, z_key)` with ancestor cycle detection; concurrent moves resolve deterministically by `(HLC, replica_id)`). Z-order uses **base-62 fractional indexing** rebalanced only when key length \(>64\).
- **Metadata classification justification:** `user_id`, `doc_id`, timestamps, sizes, ACLs are metadata because gateways, routers, billing, authz need them without inspecting content. To minimize E2EE inference leakage, `op_type_category` is coarsened to `{text, object, asset, comment}`, `size_bytes_bucket` is padded/quantized to powers of 2, and `ingest_ts_bucket` is coarsened to \(100\text{ ms}\) before index persistence.

---

## 2. Consistency Model and Conflict Resolution

**Chosen model:** **Raft per segment shard** (linearizable writes, \(2/3\) synchronous fsync quorum across 3 regions in jurisdiction, monotonic `server_seq = (term, index)`) paired with **pure CRDTs**: RGA for text, Tree CRDT + fractional z-order for Figma hierarchy, LWW-HLC property maps for formatting/visual attributes. OT is eliminated—removing transform-authority bottleneck and wall-clock skew bugs.

- **Ordering vs. semantic merge:** `server_seq` defines immutable append order of committed operations; committed history never reorders. Offline/concurrent edits arriving at Raft log tail are resolved deterministically by CRDT rules: RGA orders concurrent insertions by unique `(hlc, client_id, client_seq)` IDs; LWW-HLC resolves per-property edits (HLC physical drift clamped to \(\pm 5\text{ min}\) at ingest); Tree CRDT prevents cycles via deterministic ancestor checks.
- **Idempotency & offline reconnect:** Operations carry `(client_id, client_seq, hlc, schema_version, capabilities[], payload)`. Shard leader deduplicates `(client_id, client_seq)` over a \(100\text{k}\)-op rolling window. On reconnect, client sends `state_vector` (last observed `server_seq`) and queued offline ops; server streams missing deltas, commits valid queued ops, broadcasts.

### Two-Phase Epoch/Watermark Tombstone GC Protocol

- **Growth & 30-day merge cost:** Without compaction, RGA tombstones and property history grow linearly with edit count (\(\sim100\text{ B/tombstone}\)). Snapshots compact every 256 ops or 512 KB delta. Worst-case 30-day offline user (\(0.1\%\) DAU \(=50\text{k}\) users; capped at \(100\text{k}\) queued ops/doc, \(1\text{ M}\) ops/client) generates up to \(5\times10^9\) total replay ops across a reconnect wave; at \(500\text{k ops/s}\) processing capacity this consumes \(\sim10,000\text{ vCPU-s}\) amortized over reconnect windows, absorbed by N+1 reserve.
- **GC protocol:**
  1. Active snapshots retain an **exact Roaring bitmap + sorted ID range delete-set** for all deletions within active horizon \(T_{\text{gc}}=35\text{ days}\) (\(30\text{ d}\) offline \(+5\text{ d}\) margin).
  2. Periodically, deletions older than 35 days (or earlier if all registered clients’ `state_vector >= epoch_seq`) are purged from active CRDT snapshot, advancing `gc_watermark_seq` to purged boundary; old delete-set archived to cold audit storage.
- **Safety condition:** A tombstone at `seq_t` may be purged from active CRDT state **iff** `age(seq_t) > 35 days` **and** shard enforces boundary check `client_sv >= gc_watermark_seq` for incremental delta sync. Any reconnecting client with `client_sv < gc_watermark_seq` is deterministically denied incremental merge and issued `resync_required` (current compacted snapshot at `server_seq`, then replay local offline queue as fresh deltas against snapshot). No purged tombstone can meet an unobserved concurrent operation referencing a deleted ID, so **tombstone resurrection is impossible**. If a local offline op references a parent purged beyond `gc_watermark_seq`, client gets structured `orphan_op` notice and preserves work in local recovery branch.

### Convergence Proof Sketch

For replicas \(R_i,R_j\) that delivered same accepted ops \(\mathcal{O}\):
1. **Committed prefix agreement:** Raft Log Matching + Leader Completeness guarantee identical committed prefix of `server_seq` records.
2. **Commutativity & semilattice join:** RGA text IDs `(hlc, client_id, client_seq)` totally ordered; insertion depends only on parent ID + sibling order, so ops commute/associate/idempotent. LWW-HLC per-key max over total order is commutative/associative/idempotent. Tree CRDT moves evaluated in causal/total order with cycle-skipping yield unique forest regardless of arrival order.
3. **GC invariance:** By GC safety condition, any replica holding state older than `gc_watermark_seq` resets causal base to snapshot before applying \(\mathcal{O}_{\text{local}}\). Thus \(R_i,R_j\) converge bit-identically. \(\blacksquare\)

---

## 3. Guarantee Matrix for Three Most Severe Requirement Conflicts

| Property | Preconditions | Single-Region Failure | Partition | Degradation Policy | **Decision** | **Cost** | **Sacrificed Property** |
|---|---|---|---|---|---|---|---|
| **RPO \(\approx 0\) for committed edits** | Raft RF=3 across 3 regions in jurisdiction; commit = 2/3 fsync; `(term,index)` fencing token on storage | 2/3 replicas survive in 2 regions; Raft elects leader in surviving region with all committed entries; zero committed edits lost | Minority partition cannot reach 2/3 quorum → read-only for commits; local edits queue offline; uncommitted client ops resubmit with new `server_seq` on heal | Reject writes without quorum; return `read_only_partition`; queue locally | Synchronous 2/3 Raft quorum **per shard within jurisdiction**; no cross-jurisdiction synchronous consensus | Intra-jurisdiction Raft replication \(\$15.6\text{k}/mo\); 22–65 ms quorum RTT (145–188 ms in-region p99) | **Global instantaneous total order** across jurisdictions; **minority-partition submit availability** (budgeted in §4.1) |
| **EU content never leaves EU (plaintext + ciphertext)** | Segment `home=EU`; **all comment bodies**, ops, snapshots, indexes, assets, backups in EU; `control_jurisdiction=EU` for EU docs; structure log holds IDs/edges only | Loss of 1 EU region leaves 2 EU replicas (2/3 quorum intact); zero EU bytes promoted outside EU | EU–US link partition leaves EU quorum unaffected; US collaborators retain structure + US-owned segments; EU segments invisible | EU users collaborate normally; non-EU users see structure-only stubs for EU segments | **Federated document model** with jurisdiction-owned segments and non-content structure log | 3-region EU replication + cross-jurisdiction structure traffic (\(\$78/mo\)) | **Real-time co-editing of EU text/canvas by non-EU users**, **non-EU search of EU segments**, **non-EU visibility of EU comment bodies** |
| **Optional per-tenant E2EE with search + admin recovery** | Client-side AEAD; client HMAC search tokenization; tenant escrow shares split per jurisdiction (\(k\)-of-\(n\) threshold HSM/custodians) | Keys/escrow shares replicated RF=3 within jurisdiction; EU tenant escrow stays in EU; zero server plaintext | Escrow unreachable → admin recovery deferred; encrypted token search and ciphertext edits continue | Encrypted exact-token search only; recovery awaits tenant escrow quorum | **Client-side E2EE + per-jurisdiction tenant threshold escrow + HMAC token search** | Client crypto; HSM/audit infra; E2EE index \(\sim1.3\times\) plaintext size (+30% overhead included) | **Provider-side plaintext full-text search** (no stemming/fuzzy ranking); **provider-solo admin recovery** (tenant escrow participation mandatory) |

- **What cannot be met:** (1) global synchronous total order under \(<200\text{ ms}\) in-region / \(<800\text{ ms}\) cross-region p99; (2) real-time co-editing of same EU content bytes by non-EU users under strict ciphertext residency; (3) provider-side plaintext search and provider-only recovery under true E2EE; (4) minority-partition write availability under \(RPO\approx0\); (5) absolute zero-day client crash immunity (bounded blast radius, not zero risk).

### E2EE Threat Model
- **Adversary capabilities:** honest-but-curious or compromised cloud provider (compute, storage, routers, logs), compromised CDN/backup store, revoked peer collaborator, passive/active network attacker.
- **Trust boundaries:** client device runtime and tenant-controlled \(k\)-of-\(n\) escrow custodians/HSM trusted for plaintext/keys; provider infrastructure untrusted for plaintext. Keys never transmitted unencrypted to provider nodes.
- **Trust change for admin recovery:** unlike non-E2EE tenants where provider enforces ACL recovery, E2EE admin recovery requires threshold signatures from \(k\)-of-\(n\) tenant custodians within tenant jurisdiction to unwrap document key—provider has zero unilateral decryption capability.
- **Residual leakage:** traffic timing (100 ms buckets), quantized operation sizes (powers of 2), coarsened `op_type_category`, collaborator ACL graph, encrypted search token equality/access frequency remain visible for routing/indexing.

---

## 4. Failure Analysis

### 4.1 Full Regional Outage

- **Fencing & split-brain prevention:** Every storage append carries monotonic `(term,index)` fencing token enforced atomically at storage engine. A partitioned old leader fails lease renewal within 5 s, cannot commit writes, and any delayed in-flight write with old `term` is rejected by surviving storage nodes.
- **EU-internal survivors & recovery invariant:** Loss of 1 of 3 EU regions leaves 2 independent EU regions (2/3 quorum inside EU). **Recovery invariant:** By Raft Leader Completeness and Log Matching, log truncation of committed entries is forbidden; any newly elected leader in a surviving EU region contains every edit previously acknowledged as committed.

| Failover Stage | Hard Bound | Pager Alarm |
|---|---|---|
| Detection (\(2\times2\text{ s}\) probe miss) | 5 s | 6 s |
| Fencing (Raft term bump via majority) | 5 s | 6 s |
| Leader election + snapshot tail replay | 10 s | 12 s |
| Per-jurisdiction Session Router convergence | 20 s | 25 s |
| Client jittered reconnect (0–10 s) + auth (5 s) + restore (10 s) + submit (5 s) + slack (10 s) | 40 s | 45 s |
| **Total worst-case RTO** | **80 s** | **Hard ceiling 120 s (auto-shed viewers)** |

- **Request-weighted availability impact (worst-case region + partition budget):**
  - Worst-case region is \(1/3\) of NA: \(35\%/3=11.67\%\) global traffic.
  - Avg global request rate \(=500,000\text{ submits/s}+1,389\text{ joins/s}=501,389\text{ req/s}\).
  - 30-day denominator \(=501,389\times2,592,000=1.300\times10^{12}\) requests; 99.99% error budget \(=1.300\times10^8\).
  - Affected rate during 80 s NA region outage \(=11.67\%\times501,389=58,512\text{ req/s}\Rightarrow58,512\times80=4.68\times10^6\) failed requests, plus 0.1% reconnect-storm errors over 30 s (\(\approx1,755\)). Outage availability \(\approx99.99964\%\).
  - Adding one monthly 5-min (300 s) partition isolating 1/3 of NA (\(58,512\times300=1.755\times10^7\) minority-side rejections): combined 30-day SLI \(=1-(4.68\times10^6+1.755\times10^7)/1.300\times10^{12}=\mathbf{99.99829\%\ge99.99\%}\).

### 4.2 Poison-Pill Edit

- **Layered defense:**
  1. **Client worker sandbox:** operations execute inside isolated Worker (50 ms CPU, 64 MB RAM, recursion depth 64). On trap/OOM, worker writes `(crash_marker, op_id)` to IndexedDB, aborts apply, reports `op_id` on restart.
  2. **Pre-commit server validation:** non-E2EE ops undergo schema, size, HLC drift, structural bounds validation before Raft propose. For **E2EE**, server can validate only unencrypted envelope—plaintext semantic validation impossible and explicitly residual risk.
  3. **Cohort canary + dynamic circuit breaker:** sampled suspicious ops (new deploy cohort, post-schema-change) hit 2 s canary gate preserving normal p99. For unsampled poison pills, if \(\ge3\) distinct clients report crashes on same `op_id` within 5 s, sync leader immediately **quarantines** `op_id` and halts fan-out.
  4. **Client heartbeat fuse & kill-switch:** clients pause remote apply after 3 missed heartbeats (15 s), bounding zero-day blast radius; control plane can broadcast `schema_version` or `client_version` kill-switch.
- **Compensating operations vs. erasing committed history:**
  - **Why history is never erased:** deleting committed op `seq_p` from Raft WAL violates \(RPO\approx0\)/Raft immutability and breaks snapshots or 30-day offline clients that already fetched `seq_p` before quarantine.
  - **Protocol:** on quarantine, leader **never mutates/deletes `seq_p` in WAL**. It appends a **compensating quarantine record** at `seq_c>seq_p` and records `seq_p` in deterministic `quarantined_skip[]` stored in every subsequent snapshot/delta response.
  - **Online & offline reconciliation:** online clients receive `seq_c` + `resync_required` (rebuilt snapshot by replaying from pre-poison snapshot while skipping `quarantined_skip[]`). Reconnecting offline clients that already persisted `seq_p` match `seq_p\in quarantined_skip[]` on sync, revert/skip deterministically in local sandbox, converge onto post-`seq_c` state. For E2EE segments, server rebuilds encrypted snapshot from encrypted deltas excluding `seq_p` and notifies tenant admin.

---

## 5. Capacity and Cost

### 5.1 Reference-Scenario Arithmetic

| Metric | Derivation | Value |
|---|---|---|
| **Peak / avg submits** | Peak \(1\text{ M/s}\) (\(\div2\) diurnal) | **1 M/s peak / 500 k/s avg** |
| **Avg join rate** | \(5\text{ M}\) concurrent \(\div3,600\text{ s}\) session | **1,389 joins/s** |
| **Avg ingress / fan-out egress** | \(500\text{ k}\times300\text{ B}=150\text{ MB/s}\); \(\times2\) recipients | **150 MB/s in / 300 MB/s out** |
| **Monthly network transfers** | Internet (100% fan-out): 300 MB/s<br>Intra-jur cross-region fan-out (25%): 75 MB/s<br>Raft sync replication (\(2\times150\)): 300 MB/s<br>Cross-jur structure/presence (\(5\%\times300\times0.1\)): 1.5 MB/s | **777,600 GB**<br>**194,400 GB**<br>**777,600 GB**<br>**3,888 GB** |
| **Storage (RF=3, decimal)** | Logical \(2\text{ B}\times500\text{ KB}=1\text{ PB}=10^6\text{ GB}\)<br>Raw RF=3: \(3\times10^6\text{ GB}\) (20% hot SSD / 80% cold)<br>Search index (20% blended \(\times3\), incl. E2EE +30%)<br>Backups (10% \(\times1\text{ PB}\times\)RF=3)<br>Offline tombstones (5 TB logical \(\times3\), 35 d hot) | **600,000 GB SSD / 2,400,000 GB obj**<br>**600,000 GB SSD**<br>**300,000 GB obj**<br>**15,000 GB SSD** |
| **Offline population** | 5% DAU daily; 0.1% DAU \(>7\text{ d}\) | **2.5 M reconnects/day; 50,000 long-offline** |
| **Compute (peak-ready N+1)** | Peak 1 M/s: submit/merge/Raft (4 ms)=4,000; presence/fan-out=1,500; search=500; control/router/KMS=2,000 \(\Rightarrow\) 8,000 vCPU peak \(\times1.5\) N+1 reserve (each of 3 regions \(\le66.7\%\) at peak) | **12,000 vCPU provisioned 24/7** |

### 5.2 Monthly Cost Model and Budget Ceiling

| Line Item | Arithmetic | Monthly Cost | Share |
|---|---|---:|---:|
| **vCPU (12,000 N+1 peak-ready)** | \(12,000\times730\text{ h}\times\$0.04\) | **\$350,400** | 55.6% |
| **Hot SSD** | \(600,000\text{ GB}\times\$0.10\) | **\$60,000** | 9.5% |
| **Cold object storage** | \(2,400,000\text{ GB}\times\$0.023\) | **\$55,200** | 8.8% |
| **Search index SSD** | \(600,000\text{ GB}\times\$0.10\) | **\$60,000** | 9.5% |
| **Immutable backups (RF=3)** | \(300,000\text{ GB}\times\$0.023\) | **\$6,900** | 1.1% |
| **Tombstone / delete-set SSD** | \(15,000\text{ GB}\times\$0.10\) | **\$1,500** | 0.2% |
| **Internet egress (100% fan-out)** | \(777,600\text{ GB}\times\$0.08\) | **\$62,208** | 9.9% |
| **Intra-jurisdiction cross-region fan-out** | \(194,400\text{ GB}\times\$0.02\) | **\$3,888** | 0.6% |
| **Raft synchronous replication** | \(777,600\text{ GB}\times\$0.02\) | **\$15,552** | 2.5% |
| **Cross-jurisdiction structure/presence** | \(3,888\text{ GB}\times\$0.02\) | **\$78** | 0.0% |
| **Managed LB, DNS, HSM, monitoring** | fixed tier | **\$15,000** | 2.4% |
| **Total monthly run-rate** | compute 55.6%, storage 29.1%, network 13.0%, managed 2.4% | **\$630,726** | **100.0%** |

- **Normalized cost:** \(\$630,726\div50,000,000=\mathbf{\$0.0126/\text{DAU/month}}\).
- **Budget ceiling:** **\$0.020/DAU/month** (\$1.00 M/mo), giving **37% headroom** (\$369k/mo) for unmodeled Figma asset downloads, snapshot pulls, heavy-tail spikes. Guardrail triggers at \$0.017/DAU for 14 days (shift cold promotion \(30\text{ d}\to14\text{ d}\), throttle background re-indexing).

### 5.3 Latency Budget

Client-to-region RTT \(\le50\text{ ms}\) (\(\le25\text{ ms}\) one-way). Shard utilization capped \(\le66.7\%\) even at peak, bounding \(M/G/1\) queueing tails.

| Path | Propagation | Processing | Queueing | **Total p99** | **Target** |
|---|---|---:|---:|---:|---:|
| **In-region (EU/NA/MEA)** (closest 2/3 Raft pair 10–22 ms RTT) | 25+22+25=**72 ms** | 8+8+5+15=**36 ms** | 12+10+10+5=**37 ms** | **145 ms** | \(\le200\text{ ms}\) |
| **In-region worst-case (APAC)** (Tokyo↔Singapore 2/3 Raft 65 ms RTT) | 25+65+25=**115 ms** | **36 ms** | **37 ms** | **188 ms** | \(\le200\text{ ms}\) |
| **Cross-region (same jurisdiction)** | 25+22..65+80+25=**152–195 ms** | **38 ms** | **42 ms** | **232–275 ms** | \(\le800\text{ ms}\) |
| **Cross-jurisdiction structure** | 25+22..65+100..280+25=**172–395 ms** | **36 ms** | **62 ms** | **270–493 ms** | \(\le800\text{ ms}\) |

### 5.4 Missing Distributions and Heavy-Tail Modeling

- **Stated missing distributions:** document popularity Zipf \(\alpha\approx1.1\), top 1% docs hold 30% concurrent editors; max document size p99 10 MB, hard cap 50 MB (docs >10 MB force viewport sharding); log growth 1,000 ops/day active vs 10 ops/day cold.
- **Heavy tail 1—5,000-editor document:** naive full fan-out = 25 M deliveries/s (7.5 GB/s), infeasible. **Viewport sharding** caps each shard at 200 editors (25 spatial/section shards). Per shard: \(200\times300\text{ B}=60\text{ KB/s}\) ingress \(\times199\) recipients \(=11.94\text{ MB/s}\) egress (2,000 batched sends/s at 10 Hz). Across 25 shards: **298.5 MB/s total egress** (~15% of peak platform egress, zero single-node cliff). If >200 editors cluster in one viewport, shard splits into sub-viewports coordinated by lightweight summary shard.
- **Heavy tail 2—EU reconnect storm:** EU peak concurrent \(=25\%\times5\text{ M}=1.25\text{ M}\). Loss of 1 of 3 EU regions displaces **416,667 sessions**. Uniform full jitter over 30 s: **13,889 joins/s avg**, **~15,000 joins/s p99 peak** (\(\le8,000\text{ joins/s}\) per surviving EU region), gated by per-region token buckets prioritizing editors over viewers.

### 5.5 40% Budget-Cut Sensitivity

If cost pressure forces \(\ge40\%\) reduction from \$630,726/mo (target \(\le\$378,435/mo\)):

| Optimization | Monthly Savings | Trade-off |
|---|---:|---|
| Diurnal autoscale + 250 ms server coalescing + thinner N+1 (1.5×→1.15×; 12k→6.8k avg vCPU) | **\$151,840** | Failover RTO degrades from 80 s to ~150–180 s while emergency pods autoscale (breaches 120 s RTO) |
| Shrink hot SSD window (30 d→7 d, 20%→5%) | **\$34,650** | Cold document open latency rises from <200 ms to ~1.2 s |
| Tier search index (85% cold object-backed lazy load) | **\$39,270** | Cold-tenant search p99 rises from 80 ms to ~600 ms |
| Aggressive egress batching (4 Hz) + 1 Hz presence (−35% fan-out bytes) | **\$23,134** | In-region p99 propagation rises +125 ms (exceeds 200 ms budget, lands ~270 ms); cursors visibly step |
| Backups RF=3→RF=2 (−\$2,300); tombstones SSD→object (−\$1,155); managed (−\$3,000) | **\$6,455** | 30-day offline resync p99 +100 ms; backup dual-failure margin reduced |
| **Total savings** | **\$255,349 (40.48%)** | **New run-rate \$375,377/mo (\$0.00751/DAU/mo)** |

---

## 6. Cuts and Roadmap

| Phase | Scope | Measurable Exit Criterion |
|---|---|---|
| **0—Failure domains & fencing** | 15-region layout, jurisdiction IAM/KMS isolation, Raft shard WAL + `(term,index)` storage fencing | Kill 1 EU region at 10% load: p100 RTO \(\le120\text{ s}\), 0 committed edits lost, 100% stale-leader writes rejected |
| **1—Docs + Figma core & sharding** | RGA text, Figma Tree CRDT + fractional z-order, assets, 2 Hz presence, 200-editor viewport sharding | 5,000-editor drill hits \(\le200\text{ ms}\) in-region / \(\le800\text{ ms}\) cross-region p99; 10 MB snapshot restore \(\le10\text{ s}\) |
| **2—Offline convergence & GC** | State-vector sync, 35 d Roaring delete-set, `gc_watermark_seq` + `resync_required`, `orphan_op` handling | 30 d offline client merges 10k ops/deletes/moves; 10,000 fuzz trials + deterministic sim 100% converge |
| **3—EU residency & E2EE** | Federated segments, all comments in home jurisdiction, client HMAC tokenization, \(k\)-of-\(n\) tenant escrow | Network/storage audit finds **0 EU bytes outside EU** (incl. comments/indexes/backups/keys); E2EE recovery works EU-only |
| **4—Zero-downtime 12-month compatibility** | Capability negotiation, server adapters, unknown-field preservation, rolling expand-migrate-contract | Oldest 12-month client joins, edits, replays offline logs, survives failover across 4 schema migrations with 0 errors |
| **5—Chaos & cost hardening** | Worker sandbox, \(\ge3\)-report circuit breaker, heartbeat fuse, version kill-switch, token-bucket admission | Region kill in all 5 jurisdictions at full load meets p100 RTO \(\le120\text{ s}\), SLI \(\ge99.99\%\); poison pill quarantined \(\le5\text{ s}\); storm \(\le16\text{k/s}\); run-rate \(\le\$0.017/DAU\) |

- **Explicit cuts:** real-time co-editing of EU bytes by non-EU users; non-EU search/comment visibility on EU segments; provider-side plaintext search/recovery for E2EE; minority-partition writes; absolute zero-day immunity.

### Migration Compatibility Matrix (12-Month Client Window)

| Client \ Server | Old server \(V_{n-k}\) | New server \(V_n\) |
|---|---|---|
| **Old client \(V_{n-k}\), \(\le12\text{ mo}\)** | Baseline native protocol (capabilities match). | Capability-negotiated down-translation: server stores unknown fields verbatim in CRDT state; translates new op types into compatible fallback rendering (or flags segment `read_only_upgrade_required` for unrenderable primitives) with zero dropped sessions. |
| **New client \(V_n\)** | Cap-clamped writes: client reads `max_supported_capabilities` on handshake, restricts emitted ops to \(V_{n-k}\) subset, buffers new-feature edits locally until server roll completes. | Full native protocol; `capabilities[]` advertised per session; unknown future fields preserved verbatim across offline/online round-trips. |

---

## 7. Verification Plan

### 7.1 Verification Suite

| Test Category | Method | Pass Criteria |
|---|---|---|
| **Deterministic simulation** | Single-threaded discrete-event simulator (seeded RNG driving message reordering, 1–30 d clock skew, 2/1 and 1/1/1 partitions, crashes, GC epochs) | 100,000 simulated multi-region runs exhibit **0 invariant violations** and 100% bit-identical replica convergence |
| **Property-based convergence** | Randomized 30 d offline logs + concurrent text edits, deletes, Figma Tree moves, ACL revocations | 10,000 trials converge identically; 0 tombstone resurrections; `orphan_op` recovery preserves uncommitted work |
| **Full-load region chaos** | Kill 1 region in each of 5 jurisdictions under full synthetic peak + 416,667 EU reconnect storm | p100 RTO \(\le120\text{ s}\); 0 committed edits lost; storm peak \(\le16\text{k/s}\) (\(\le8\text{k/s/region}\)), errors \(\le0.1\%\), CPU <80% |
| **Partition & fencing** | Isolate leader (2/1 and 1/1/1); attempt stale writes; heal | 100% stale writes rejected by storage fencing token; minority returns `read_only_partition`; 0 committed log truncations |
| **EU residency audit** | Inject tagged EU text, Figma vectors, comments, search tokens, assets, keys | **0 EU plaintext or ciphertext bytes** observed on non-EU wires, disks, indexes, or backups |
| **Poison-pill & zero-day drill** | Inject unsampled crash op, E2EE crash op, sandbox-bypass simulation | \(\ge3\) crash reports quarantine `op_id` in \(\le5\text{ s}\); `quarantined_skip[]` converges online/offline clients; heartbeat fuse & kill-switch verified |
| **12-month compatibility** | Connect 12-month-old client cohort (1% canary) across 4 rolling migrations + failover + rollback | 0 dropped sessions, 0 schema corruption errors, full offline replay compatibility |
| **Latency & availability SLIs** | Continuous synthetic probes + 30-day rolling request-weighted SLI (incl. drills & monthly partition) | In-region p99 \(\le200\text{ ms}\) (incl. 5,000-editor drill); cross-region \(\le800\text{ ms}\); 30-day SLI \(\ge99.99\%\) (\(\le1.3\times10^8\) failed reqs) |

### 7.2 Formal Model (`SegmentRaftAndGC` in TLA+) and Model-Checking Plan

- **Named TLA+ safety/liveness invariants:**
  1. `SingleLeaderPerTerm`: \(\forall t,l_1,l_2:(\text{leader}[l_1]=t\land\text{leader}[l_2]=t)\implies l_1=l_2\).
  2. `NoCommittedLoss`: every op acknowledged in `committedOps` remains at identical `server_seq` in every subsequent quorum’s log across arbitrary region kills and partition heals.
  3. `FencedStorageWrite`: storage replica with `maxSeenTerm[r]` never persists append from leader with `term < maxSeenTerm[r]`.
  4. `SafeTombstoneGC`: \(\forall c\in\text{Clients}:\text{incrementalSync}(c)\implies c.sv\ge\text{gcWatermarkSeq}\) (no purged tombstone interacts with unobserved concurrent op).
  5. `ResidencyIsolation`: \(\forall b\in\text{NonEUStorage}\cup\text{CrossJurWire}:b.\text{type}=\text{Content}\implies b.\text{homeJur}\ne\text{EU}\).
  6. `DeterministicSkipContinuity`: for any quarantined `seq_p`, `seq_p` remains in WAL (`NoCommittedLoss`) and \(\forall r_1,r_2\) synced past `seq_c`, \(\text{VisibleState}(r_1)=\text{VisibleState}(r_2)\) without executing `seq_p`.
- **Model-checking plan:**
  - **TLC exhaustive BFS:** 3 regions, 3 clients (1 offline across GC epoch), `maxTerm=3`, `maxOps=4`, 2 jurisdictions (EU, US), symmetry reduction. Verify all 6 safety invariants + temporal liveness `WF_vars(Next) ~> Converged` under arbitrary message drop, reorder, region crash.
  - **Apalache symbolic bounded checking:** deeper 12-step traces covering simultaneous leader failover + GC watermark advance + poison-pill quarantine (`quarantined_skip[]`).
  - **CI gate:** any PR modifying Raft lease/fencing, GC watermark logic, structure-log schemas, or quarantine replay must pass TLC with 0 counterexamples before merge.
 
```
