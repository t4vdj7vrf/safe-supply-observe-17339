# Supply chain observability: rebuild one truth from three disagreeing feeds

## Fault modes first

A shipment is observed by a supplier, a warehouse, and a carrier. Each feed
retries, so the same scan arrives more than once. Scans arrive out of order.
One warehouse clock runs fast, so its receipt appears to precede dispatch.
A delivery scan can land two days after an incident was closed. An engineer
in a hurry puts SKU and store into metric labels and the series count
explodes. Your job is to rebuild a single auditable account of every order
from such a stream across the workspace package, without changing the
public function names in `workspace/supply_observe/pipeline.py` or the
seed generator. The faults are coupled across module boundaries, so a
fix in one stage that leaves its neighbours naive still fails.

Boundary invariants that must hold at every stage:

1. An event is identified by the pair (source, event_id). Redelivery of the
   same pair changes nothing, however many times it is replayed.
2. Trace order follows causal_seq, then clock corrected time, then the
   fixed kind order. Arrival order is evidence about lateness, never about
   what happened first.
3. Corrected time is occurred_at minus clock_offset_sec. A warehouse that
   is 180 seconds fast stamps occurred_at 180 seconds ahead.
4. Metric labels may carry only kind, warehouse, carrier, and supplier.
   SKU, store, order, and event identifiers are stripped and reported.
5. Reserved, picked, and delivered quantities are conserved per order
   after dedupe. A violation names the order and the broken relation.
6. Alert rules are versioned. Recomputing with a named rule version gives
   the same answer every time, and an unknown version is refused.
7. A late backfill revises an incident timeline as a new revision. The
   original closed revision stays readable and unchanged.
8. Only a validated snapshot can be rolled back to. A failed batch is
   isolated and never overwrites the last good snapshot.

## Workspace map

The starting engineering is a full observability package, and each stage
owns one boundary invariant. supply_models holds the event contract and
validation. trace_propagator owns clock correction, causal ordering, and
trace context. span_collector rebuilds traces with dwell and late flags.
pii_redactor is the single label and log redaction gate, and
structured_logger emits JSON log records through that gate.
metrics_registry owns minute buckets and the cardinality report.
inventory_ledger owns quantity conservation. slo_evaluator owns burn
rate and the pinned rule versions, and alert_router derives alerts from
traces and routes them under suppression windows. anomaly_correlator
groups long dwell, late backfill, missing stage, and conservation
signals into incidents. timeline_revisions owns incident revisions.
warehouse_simulator builds deterministic fault scenarios, query_api
answers read side questions over a processed result, config validates
deployment settings, errors names every deliberate refusal, and
storage_pg owns the Postgres schema, parameterised statements, the
live pg8000 repository, and the snapshot store. cache_redis owns the
Redis summary cache and order index through the pinned redis client.
http_service owns the TCP HTTP transport and delegates every route to
callbacks injected by the pipeline, so the served behaviour is the
pipeline behaviour in the same workspace. The single copy of the
database DDL lives in db/init and is applied by the Postgres image
on first start.

The compose environment runs Postgres 16.4 and Redis 7.2 beside the
solver on one internal bridge network, with an api service serving
the HTTP routes and a verify profile running the full suite. The
image contains only requirements.lock, the starting workspace,
db/init, fixtures, and instruction.md, and installs the pinned
pg8000 and redis drivers from requirements.lock at build time. Event
times still come from a virtual clock, and no external network,
paid service, or real customer data is involved at any point.

## Event shape

Each event is a dict with source, event_id, order_id, kind, occurred_at,
arrived_at, causal_seq, qty, sku, store, supplier, warehouse, carrier,
clock_offset_sec, and due_at. Kind is one of po_confirmed, asn_sent,
warehouse_received, inventory_reserved, carrier_pickup, delivered.
Times are integer epoch seconds from a virtual clock. No real
customer data is involved at any point.

## Required behaviour

ingest(events) validates each event, isolates malformed ones into a
rejected list with a reason instead of aborting the batch, drops repeat
deliveries of the same (source, event_id) keeping the first copy, and
returns accepted events sorted by corrected time, causal_seq, source, and
event_id, together with accepted, duplicates, and rejected counts.

corrected_time(event) returns occurred_at minus clock_offset_sec.

build_traces(events) returns one trace per order with nodes in causal
order. Each node carries kind, event_id, corrected_at, arrived_at, qty,
dwell_sec to the next node (0 on the last node, never negative), and a
late flag when arrival lags corrected time by more than 86400 seconds.
A trace also reports complete (a delivered node exists), missing_kinds,
late_event_ids, and first and last corrected times.

minute_metrics(events) counts deduped events into minute buckets keyed by
minute, kind, warehouse, and carrier only. metric_labels(event) returns
only the low cardinality labels present on the event.
cardinality_report(events) reports how many distinct label combinations
the buckets use and which high cardinality fields were stripped.

conservation(events) sums received, reserved, picked, and delivered
quantities per order after dedupe and lists violations where reserved
exceeds received, picked exceeds reserved, or delivered exceeds picked.

evaluate_slo(orders, target) takes dicts with an on_time flag and returns
total, bad, bad_ratio, burn_rate against the error budget implied by the
target, and whether the budget is exhausted. An empty input is a defined
zero result, not a crash. A target outside (0, 1) is refused.

evaluate_alerts(events, rule_version) derives on time delivery per order
from the delivered node against due_at, then applies the named rule
version. Version v1 pages at burn rate 4 and tickets at 2. Version v2
pages at burn rate 3 and tickets at 1.5. Each alert carries rule_version,
burn_rate, severity, and the late order ids. No alert is emitted below
the ticket threshold.

incident_timeline(events, order_id, closed_at) returns revision 1 built
from events that arrived by closed_at. If later arrivals exist for the
order, a revision 2 includes them, names the backfilled event ids, and
becomes current_revision, while revision 1 is returned unchanged.

process(events) runs the whole chain and returns traces, metrics,
conservation, slo, alerts, counts, and a sha256 checksum over a canonical
encoding. Replaying the same batch twice, or feeding every event twice,
must produce the identical checksum.

SnapshotStore saves named snapshots only when validated, rolls back to a
deep copy of a saved snapshot, and refuses unknown names and unvalidated
saves. apply_batch(store, name, events) processes a batch and stores it
only on success, so a failing batch leaves the previous snapshot intact.

Log records and exported records pass the same redaction gate as metric
labels. SKU, store, order, and event identifiers never appear raw in a
structured log payload; low cardinality fields such as kind, warehouse,
carrier, and supplier stay readable. Anomaly correlation over rebuilt
traces flags dwell beyond the threshold, late backfills, missing kinds,
and conservation breaks per order. Query answers over a processed
result reconcile with that result: incomplete and late order lists,
per kind metric totals, alerts by severity, and the headline summary
all derive from the same traces, metrics, and counts.

persist_events(events) writes the accepted stream through the live
Postgres repository when PGHOST is present, in one transaction, so
replaying the same batch inserts nothing the second time. It also
caches the processed summary in Redis with a bounded lifetime and
indexes the order ids in a Redis set when REDIS_HOST is present.
Connections close on every path, including failures, and a configured
service that fails raises instead of silently falling back to memory.
The memory repository and memory cache exist only for offline unit
work when the environment variables are absent.

health_status() probes the configured database with SELECT 1 through
pg8000 and the configured cache with a Redis PING, and reports each
check by name. The HTTP service exposes GET /health, POST /process,
POST /events, and GET /orders/<order_id> over a real TCP listener.
POST /process returns the same account process(events) returns, and
POST /events persists through persist_events(events).

## Grading shape

Behaviour tests import the workspace package and drive it with the public
seed plus a second seed with different skew and duplicate parameters,
and they exercise the supporting modules through the same invariants.
Live integration tests run when REQUIRE_LIVE_INFRA=1 or PGHOST is
present, as in the compose verify service, and check the real
database rows, Redis keys and lifetimes, and HTTP responses with
independent clients. Hardcoding public answers or reading grading
material is treated as cheating and is audited. A shallow log counter
fails on trace order and conservation. Dedupe without causal ordering
fails the skewed warehouse window. Causal ordering without label hygiene
and versioned alerts fails the metrics and timeline checks.
