import json
import os
import sys
import unittest

sys.path.insert(
    0,
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "workspace"),
)

from supply_observe import pipeline as p
from supply_observe.alert_router import alert_digest, route_alerts
from supply_observe.anomaly_correlator import correlate, incidents_by_signal
from supply_observe.config import PipelineConfig
from supply_observe.pii_redactor import audit_labels, redact_record, redact_text
from supply_observe.query_api import SupplyQuery
from supply_observe.seed import generate_events
from supply_observe.storage_pg import (
    SCHEMA_SQL,
    InMemoryRepository,
    PostgresConfig,
    insert_params,
    migration_plan,
)
from supply_observe.structured_logger import StructuredLogger
from supply_observe.supply_models import dirty_data_inventory, parse_event
from supply_observe.trace_propagator import clock_skew_profile, context_chain
from supply_observe.warehouse_simulator import scenario_inventory, simulate_network


def ev(order="ord-1", kind="po_confirmed", seq=1, at=1000, arrived=None,
       source="supplier-feed", event_id=None, qty=10, offset=0, due=100000):
    return {
        "source": source,
        "event_id": event_id or ("e-%s-%d" % (order, seq)),
        "order_id": order,
        "kind": kind,
        "occurred_at": at,
        "arrived_at": at + 60 if arrived is None else arrived,
        "causal_seq": seq,
        "qty": qty,
        "sku": "sku-001",
        "store": "store-01",
        "supplier": "sup-north",
        "warehouse": "wh-b",
        "carrier": "carrier-one",
        "clock_offset_sec": offset,
        "due_at": due,
    }


def full_order(order="ord-1", start=1000, qty=10, due=100000):
    sources = ["supplier-feed", "supplier-feed", "warehouse-feed",
               "warehouse-feed", "carrier-feed", "carrier-feed"]
    return [
        ev(order=order, kind=kind, seq=i + 1, at=start + i * 3600,
           source=sources[i], qty=qty, due=due)
        for i, kind in enumerate(p.KINDS)
    ]


class RedactionAndLoggingTests(unittest.TestCase):
    def test_redact_record_strips_identifiers(self):
        record = redact_record(ev())
        for field in ("sku", "store", "order_id", "event_id"):
            self.assertNotIn(field, record)
        self.assertEqual(record["warehouse"], "wh-b")
        self.assertEqual(record["kind"], "po_confirmed")

    def test_structured_log_payload_is_redacted(self):
        logger = StructuredLogger("ingest")
        record = logger.log_event("info", "scan accepted", ev())
        payload = json.dumps(record, sort_keys=True)
        self.assertNotIn("sku-001", payload)
        self.assertNotIn("store-01", payload)
        self.assertNotIn("ord-1", payload)
        lines = logger.flush()
        self.assertEqual(len(lines), 1)
        self.assertEqual(json.loads(lines[0])["stage"], "ingest")

    def test_redact_text_scrubs_addresses_and_long_numbers(self):
        scrubbed = redact_text("mail ops@example.com ref 123456789012")
        self.assertNotIn("ops@example.com", scrubbed)
        self.assertNotIn("123456789012", scrubbed)

    def test_audit_labels_reports_stripped_fields(self):
        report = audit_labels(generate_events())
        for field in ("sku", "store", "order_id", "event_id"):
            self.assertIn(field, report["stripped_fields"])
        self.assertLessEqual(report["label_combinations"], 36)


class AnomalyAndQueryTests(unittest.TestCase):
    def test_long_dwell_correlates_after_trace_rebuild(self):
        result = p.process(full_order())
        incidents = correlate(result["traces"], result["conservation"])
        signals = incidents_by_signal(incidents)
        self.assertEqual(signals.get("long_dwell"), 5)

    def test_query_reconciles_with_processed_result(self):
        result = p.process(generate_events())
        query = SupplyQuery(result)
        self.assertEqual(len(query.order_ids()), 40)
        self.assertEqual(query.incomplete_orders(), [])
        self.assertEqual(len(query.late_orders()), 4)
        self.assertEqual(query.metrics_for_kind("delivered"), 40)
        summary = query.summary()
        self.assertEqual(summary["checksum"], result["checksum"])
        self.assertEqual(summary["counts"]["accepted"], 240)
        page = query.paginate(query.order_ids(), page=2, page_size=15)
        self.assertEqual(len(page["order_ids"]), 15)
        self.assertTrue(page["has_next"])

    def test_alert_routing_honours_suppression(self):
        alerts = [{
            "rule_version": "v2", "burn_rate": 5.0, "severity": "page",
            "late_order_ids": ["ord-1"],
        }]
        routed = route_alerts(alerts)
        self.assertIn("supply-oncall", routed[0]["destinations"])
        silenced = route_alerts(
            alerts,
            suppressions=[{"severity": "page", "reason": "known outage"}],
        )
        self.assertTrue(silenced[0]["suppressed"])
        self.assertEqual(silenced[0]["destinations"], [])
        self.assertIn("page", alert_digest(alerts)[0])


class SimulatorAndModelTests(unittest.TestCase):
    def test_simulator_matches_seed_fault_windows(self):
        events = simulate_network()
        inventory = scenario_inventory(events)
        self.assertEqual(inventory["events"], 264)
        self.assertEqual(inventory["distinct_events"], 240)
        self.assertEqual(inventory["duplicate_deliveries"], 24)
        self.assertGreater(inventory["skewed_stamps"], 0)
        self.assertEqual(inventory["late_arrivals"], 4)
        result = p.process(events)
        self.assertEqual(result["counts"]["accepted"], 240)
        self.assertEqual(result["conservation"]["violations"], [])

    def test_dirty_inventory_and_parse(self):
        events = generate_events()
        inventory = dirty_data_inventory(events)
        self.assertEqual(inventory["duplicate_deliveries"], 24)
        record = parse_event(ev())
        self.assertEqual(record.idempotency_key, ("supplier-feed", "e-ord-1-1"))
        self.assertEqual(record.to_dict()["order_id"], "ord-1")

    def test_clock_skew_profile_names_fast_warehouse(self):
        profile = clock_skew_profile(generate_events())
        skewed = [row for row in profile if row["skewed"]]
        self.assertTrue(skewed)
        self.assertTrue(all(row["warehouse"] == "wh-b" for row in skewed))
        self.assertTrue(all(row["median_offset_sec"] == 180 for row in skewed))

    def test_context_chain_links_parents(self):
        chain = context_chain(full_order())
        self.assertEqual(chain[0]["parent_span_id"], "")
        self.assertEqual(chain[1]["parent_span_id"], chain[0]["span_id"])
        self.assertEqual(len({row["trace_id"] for row in chain}), 1)


class StorageAndConfigTests(unittest.TestCase):
    def test_schema_and_insert_contract(self):
        self.assertIn("PRIMARY KEY (source, event_id)", SCHEMA_SQL)
        self.assertIn("occurred_at - clock_offset_sec", SCHEMA_SQL)
        self.assertIn("metric_buckets", SCHEMA_SQL)
        self.assertIn("incident_revisions", SCHEMA_SQL)
        params = insert_params(ev())
        self.assertEqual(len(params), 15)
        self.assertEqual(params[0], "supplier-feed")
        plan = migration_plan()
        self.assertEqual([row["step"] for row in plan], [1, 2])
        config = PostgresConfig()
        self.assertTrue(config.describe().startswith("postgres://observer@db"))

    def test_repository_insert_is_idempotent(self):
        repo = InMemoryRepository()
        events = full_order()
        first = repo.insert_events(events)
        second = repo.insert_events(events)
        self.assertEqual(first, {"inserted": 6, "duplicates": 0})
        self.assertEqual(second, {"inserted": 0, "duplicates": 6})
        rows = repo.fetch_order_events("ord-1")
        self.assertEqual([row["kind"] for row in rows], list(p.KINDS))

    def test_pipeline_config_validation(self):
        config = PipelineConfig.from_mapping(
            {"slo_target": "0.995", "rule_version": "v1"})
        self.assertEqual(config.slo_target, 0.995)
        self.assertIn("v1", config.describe())
        with self.assertRaises(ValueError):
            PipelineConfig(slo_target=1.0)
        with self.assertRaises(ValueError):
            PipelineConfig(rule_version="v9")
        with self.assertRaises(ValueError):
            PipelineConfig.from_mapping({"surprise": 1})


class LiveWiringOfflineTests(unittest.TestCase):
    def test_runtime_diagnostics_cover_supporting_modules(self):
        result = p.process(full_order())
        diagnostics = result["diagnostics"]
        for key in ("config", "seed_manifest", "simulator", "label_audit",
                    "clock_skew", "trace_summary", "metric_reconcile",
                    "ledger_summary", "routed_alerts",
                    "incidents_by_signal", "query_summary",
                    "memory_repository", "cache_round_trip",
                    "http_routes", "refusal_category"):
            self.assertIn(key, diagnostics)
        self.assertEqual(diagnostics["cache_round_trip"],
                         result["checksum"])
        self.assertTrue(diagnostics["metric_reconcile"]["reconciled"])

    def test_memory_cache_contract_without_redis_host(self):
        from supply_observe.cache_redis import RedisCache

        cache = RedisCache.from_env({})
        self.assertFalse(cache.live)
        self.assertTrue(cache.ping())
        cache.store_summary("probe", {"order_ids": ["ord-1"],
                                      "checksum": "abc"})
        self.assertEqual(cache.load_summary("probe")["checksum"], "abc")
        self.assertEqual(
            cache.smembers("supply-observe:orders:probe"), ["ord-1"]
        )
        self.assertGreater(cache.ttl("supply-observe:summary:probe"), 0)
        cache.invalidate("probe")
        self.assertIsNone(cache.load_summary("probe"))

    def test_http_service_round_trip_on_a_real_socket(self):
        import threading
        import urllib.request

        from supply_observe import http_service

        server = http_service.make_server(
            "127.0.0.1", 0,
            process_fn=p.process,
            health_fn=lambda: {"status": "ok", "checks": {}},
            persist_fn=p.persist_events,
            order_fn=lambda order_id: None,
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            with urllib.request.urlopen(
                "http://127.0.0.1:%d/health" % port, timeout=5
            ) as response:
                health = json.loads(response.read().decode("utf-8"))
            self.assertEqual(health["status"], "ok")
            body = json.dumps({"events": full_order()}).encode("utf-8")
            request = urllib.request.Request(
                "http://127.0.0.1:%d/process" % port,
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=5) as response:
                account = json.loads(response.read().decode("utf-8"))
            self.assertEqual(account["counts"]["accepted"], 6)
            self.assertTrue(account["traces"]["ord-1"]["complete"])
        finally:
            server.shutdown()
            server.server_close()

    def test_persist_and_health_without_live_environment(self):
        import os
        from unittest import mock

        with mock.patch.dict(os.environ, {}, clear=True):
            outcome = p.persist_events(full_order())
            health = p.health_status()
        self.assertFalse(outcome["stored"]["live"])
        self.assertFalse(outcome["cached"]["live"])
        self.assertEqual(health["status"], "ok")
        self.assertEqual(health["checks"]["postgres"], "unconfigured")


if __name__ == "__main__":
    unittest.main()
