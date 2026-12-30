import copy
import os
import sys
import unittest

sys.path.insert(
    0,
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "workspace"),
)

from supply_observe import pipeline as p
from supply_observe.seed import generate_events, seed_manifest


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
    kinds = list(p.KINDS)
    sources = ["supplier-feed", "supplier-feed", "warehouse-feed",
               "warehouse-feed", "carrier-feed", "carrier-feed"]
    return [
        ev(order=order, kind=kind, seq=i + 1, at=start + i * 3600,
           source=sources[i], qty=qty, due=due)
        for i, kind in enumerate(kinds)
    ]


class IngestTests(unittest.TestCase):
    def test_duplicate_delivery_counted_once(self):
        event = ev()
        result = p.ingest([event, dict(event), dict(event)])
        self.assertEqual(result["accepted"], 1)
        self.assertEqual(result["duplicates"], 2)

    def test_same_event_id_other_source_is_distinct(self):
        a = ev(source="supplier-feed")
        b = ev(source="warehouse-feed")
        self.assertEqual(p.ingest([a, b])["accepted"], 2)

    def test_first_copy_wins(self):
        first = ev(qty=10)
        replay = ev(qty=99)
        result = p.ingest([first, replay])
        self.assertEqual(result["events"][0]["qty"], 10)

    def test_malformed_isolated_not_fatal(self):
        bad = ev(kind="teleported")
        missing = {"source": "x"}
        result = p.ingest([ev(), bad, missing])
        self.assertEqual(result["accepted"], 1)
        self.assertEqual(len(result["rejected"]), 2)
        self.assertTrue(all(row["reason"] for row in result["rejected"]))

    def test_negative_qty_rejected(self):
        result = p.ingest([ev(qty=-3)])
        self.assertEqual(result["accepted"], 0)
        self.assertEqual(len(result["rejected"]), 1)

    def test_ingest_sorted_by_corrected_time(self):
        late_stamp = ev(seq=2, at=2000, event_id="b")
        skewed = ev(seq=1, at=1180, offset=180, event_id="a")
        result = p.ingest([late_stamp, skewed])
        self.assertEqual([e["event_id"] for e in result["events"]], ["a", "b"])

    def test_ingest_order_ignores_arrival_lag(self):
        early_scan_late_arrival = ev(seq=1, at=1000, arrived=9000, event_id="a")
        later_scan_fast_arrival = ev(seq=2, at=2000, arrived=2060, event_id="b")
        result = p.ingest([later_scan_fast_arrival, early_scan_late_arrival])
        self.assertEqual([e["event_id"] for e in result["events"]], ["a", "b"])


class TraceTests(unittest.TestCase):
    def test_corrected_time_subtracts_offset(self):
        self.assertEqual(p.corrected_time(ev(at=1180, offset=180)), 1000)

    def test_causal_order_beats_arrival_and_skew(self):
        events = full_order()
        # Warehouse clock 180 fast and scans arrive shuffled.
        for event in events:
            if event["source"] == "warehouse-feed":
                event["occurred_at"] += 180
                event["clock_offset_sec"] = 180
        shuffled = list(reversed(events))
        trace = p.build_traces(shuffled)["ord-1"]
        self.assertEqual([n["kind"] for n in trace["nodes"]], list(p.KINDS))
        self.assertTrue(trace["complete"])
        self.assertEqual(trace["missing_kinds"], [])

    def test_arrival_order_never_reorders_trace(self):
        events = full_order()
        for index, event in enumerate(events):
            event["arrived_at"] = 900000 - index * 1000
        trace = p.build_traces(events)["ord-1"]
        self.assertEqual([n["kind"] for n in trace["nodes"]], list(p.KINDS))

    def test_dwell_is_gap_to_next_node(self):
        trace = p.build_traces(full_order())["ord-1"]
        self.assertEqual([n["dwell_sec"] for n in trace["nodes"]],
                         [3600, 3600, 3600, 3600, 3600, 0])

    def test_dwell_never_negative(self):
        events = full_order()
        events[2]["occurred_at"] = events[1]["occurred_at"] - 500
        trace = p.build_traces(events)["ord-1"]
        self.assertTrue(all(n["dwell_sec"] >= 0 for n in trace["nodes"]))

    def test_late_backfill_flagged(self):
        events = full_order()
        events[-1]["arrived_at"] = events[-1]["occurred_at"] + 2 * 86400
        trace = p.build_traces(events)["ord-1"]
        self.assertEqual(trace["late_event_ids"], [events[-1]["event_id"]])
        self.assertTrue(trace["nodes"][-1]["late"])

    def test_missing_kinds_reported(self):
        trace = p.build_traces(full_order()[:3])["ord-1"]
        self.assertFalse(trace["complete"])
        self.assertEqual(trace["missing_kinds"],
                         ["inventory_reserved", "carrier_pickup", "delivered"])

    def test_duplicate_pickup_adds_no_ghost_node(self):
        events = full_order()
        events.extend([dict(events[4]) for _ in range(3)])
        trace = p.build_traces(events)["ord-1"]
        self.assertEqual(len(trace["nodes"]), 6)


class MetricTests(unittest.TestCase):
    def test_labels_strip_high_cardinality(self):
        labels = p.metric_labels(ev())
        self.assertNotIn("sku", labels)
        self.assertNotIn("store", labels)
        self.assertEqual(labels["warehouse"], "wh-b")

    def test_minute_buckets_have_no_sku_or_store(self):
        buckets = p.minute_metrics(generate_events())
        self.assertTrue(buckets)
        for key in buckets:
            self.assertNotIn("sku=", key)
            self.assertNotIn("store=", key)

    def test_bucket_counts_deduped_events(self):
        events = generate_events()
        buckets = p.minute_metrics(events)
        self.assertEqual(sum(buckets.values()), p.ingest(events)["accepted"])

    def test_minute_granularity(self):
        a = ev(at=3600, event_id="m1")
        b = ev(at=3661, event_id="m2", seq=2)
        c = ev(at=3630, event_id="m3", seq=3)
        buckets = p.minute_metrics([a, b, c])
        self.assertEqual(len(buckets), 2)
        self.assertEqual(sorted(buckets.values()), [1, 2])
        self.assertEqual(p.metric_labels(a)["supplier"], "sup-north")

    def test_cardinality_report_names_stripped_fields(self):
        report = p.cardinality_report(generate_events())
        for field in ("sku", "store", "order_id", "event_id"):
            self.assertIn(field, report["stripped_fields"])
        self.assertLessEqual(report["label_combinations"], 6 * 3 * 2)


class ConservationTests(unittest.TestCase):
    def test_seed_stream_conserves_quantities(self):
        result = p.conservation(generate_events())
        self.assertEqual(result["violations"], [])
        self.assertEqual(len(result["orders"]), 40)

    def test_duplicate_pickup_does_not_inflate_picked(self):
        events = full_order(qty=10)
        events.extend([dict(events[4]) for _ in range(4)])
        row = p.conservation(events)["orders"]["ord-1"]
        self.assertEqual(row["picked"], 10)

    def test_partial_shipment_is_legal(self):
        events = full_order()
        events[3]["qty"] = 8
        events[4]["qty"] = 8
        events[5]["qty"] = 7
        self.assertEqual(p.conservation(events)["violations"], [])

    def test_violation_names_order_and_relation(self):
        events = full_order()
        events[5]["qty"] = 50
        violations = p.conservation(events)["violations"]
        self.assertEqual(len(violations), 1)
        self.assertEqual(violations[0]["order_id"], "ord-1")
        self.assertEqual(violations[0]["relation"], "delivered>picked")


class SloAndAlertTests(unittest.TestCase):
    def test_burn_rate_against_budget(self):
        orders = [{"on_time": True}] * 90 + [{"on_time": False}] * 10
        slo = p.evaluate_slo(orders, target=0.99)
        self.assertEqual(slo["bad"], 10)
        self.assertAlmostEqual(slo["burn_rate"], 10.0, places=4)
        self.assertTrue(slo["budget_exhausted"])

    def test_empty_slo_is_defined_zero(self):
        slo = p.evaluate_slo([], target=0.99)
        self.assertEqual(slo["burn_rate"], 0.0)
        self.assertFalse(slo["budget_exhausted"])

    def test_bad_target_refused(self):
        with self.assertRaises(ValueError):
            p.evaluate_slo([], target=1.0)
        with self.assertRaises(ValueError):
            p.evaluate_slo([], target=0.0)

    def test_alert_severity_by_rule_version(self):
        # 1 late of 40 gives burn 2.5: ticket under v2, ticket under v1,
        # and the version stamp must follow the request.
        events = []
        for i in range(40):
            due = 1000 if i == 0 else 100000
            events.extend(full_order(order="ord-%d" % i, start=1000 + i, due=due))
        v2 = p.evaluate_alerts(events, rule_version="v2")
        self.assertEqual(len(v2["alerts"]), 1)
        self.assertEqual(v2["alerts"][0]["severity"], "ticket")
        self.assertEqual(v2["alerts"][0]["rule_version"], "v2")
        self.assertEqual(v2["alerts"][0]["late_order_ids"], ["ord-0"])

    def test_page_threshold_and_quiet_below_ticket(self):
        events = []
        for i in range(20):
            due = 1000 if i < 2 else 100000
            events.extend(full_order(order="ord-%d" % i, start=1000 + i, due=due))
        result = p.evaluate_alerts(events, rule_version="v2")
        self.assertEqual(result["alerts"][0]["severity"], "page")
        quiet = p.evaluate_alerts(full_order(), rule_version="v2")
        self.assertEqual(quiet["alerts"], [])

    def test_unknown_rule_version_refused(self):
        with self.assertRaises(ValueError):
            p.evaluate_alerts(full_order(), rule_version="v9")

    def test_undelivered_order_counts_late(self):
        result = p.evaluate_alerts(full_order()[:5], rule_version="v1")
        self.assertEqual(result["slo"]["bad"], 1)


class TimelineTests(unittest.TestCase):
    def test_backfill_creates_revision_two(self):
        events = full_order()
        closed = events[-1]["occurred_at"] + 3600
        events[-1]["arrived_at"] = closed + 2 * 86400
        timeline = p.incident_timeline(events, "ord-1", closed)
        self.assertEqual(timeline["current_revision"], 2)
        first, second = timeline["revisions"]
        self.assertEqual(len(first["nodes"]), 5)
        self.assertEqual(len(second["nodes"]), 6)
        self.assertEqual(second["backfilled_event_ids"], [events[-1]["event_id"]])

    def test_delivery_exactly_at_due_is_on_time(self):
        events = full_order(due=1000 + 5 * 3600)
        result = p.evaluate_alerts(events, rule_version="v2")
        self.assertEqual(result["slo"]["bad"], 0)

    def test_arrival_exactly_at_close_is_original(self):
        events = full_order()
        closed = events[-1]["arrived_at"]
        timeline = p.incident_timeline(events, "ord-1", closed)
        self.assertEqual(timeline["current_revision"], 1)
        self.assertEqual(len(timeline["revisions"][0]["nodes"]), 6)

    def test_no_backfill_single_revision(self):
        events = full_order()
        timeline = p.incident_timeline(events, "ord-1", 10 ** 9)
        self.assertEqual(timeline["current_revision"], 1)
        self.assertEqual(len(timeline["revisions"]), 1)


class ProcessAndSnapshotTests(unittest.TestCase):
    def test_replay_checksum_stable(self):
        events = generate_events()
        once = p.process(events)
        twice = p.process(events + copy.deepcopy(events))
        self.assertEqual(once["checksum"], twice["checksum"])
        self.assertEqual(twice["counts"]["duplicates"],
                         len(events) + once["counts"]["duplicates"])

    def test_process_counts_and_seed_shape(self):
        result = p.process(generate_events())
        self.assertEqual(result["counts"]["accepted"], 240)
        self.assertEqual(result["counts"]["duplicates"], 24)
        self.assertEqual(len(result["traces"]), 40)
        self.assertTrue(all(t["complete"] for t in result["traces"].values()))

    def test_second_seed_generalises(self):
        events = generate_events(seed=777001, orders=25, skew_sec=95, duplicate_every=3)
        result = p.process(events)
        self.assertEqual(result["conservation"]["violations"], [])
        self.assertEqual(sum(result["metrics"].values()),
                         result["counts"]["accepted"])
        for trace in result["traces"].values():
            self.assertEqual([n["kind"] for n in trace["nodes"]], list(p.KINDS))

    def test_snapshot_rollback_is_deep_copy(self):
        store = p.SnapshotStore()
        store.save("good", {"rows": [1, 2]}, validated=True)
        copy_out = store.rollback("good")
        copy_out["rows"].append(3)
        self.assertEqual(store.rollback("good"), {"rows": [1, 2]})

    def test_unvalidated_snapshot_refused(self):
        store = p.SnapshotStore()
        with self.assertRaises(ValueError):
            store.save("bad", {}, validated=False)
        self.assertEqual(store.names(), [])

    def test_unknown_snapshot_refused(self):
        with self.assertRaises(KeyError):
            p.SnapshotStore().rollback("nope")

    def test_failed_batch_keeps_last_snapshot(self):
        store = p.SnapshotStore()
        good = p.apply_batch(store, "snap", full_order())
        with self.assertRaises(ValueError):
            p.apply_batch(store, "snap", [ev(kind="teleported")])
        self.assertEqual(store.rollback("snap")["checksum"], good["checksum"])

    def test_seed_late_nodes_are_only_backfilled_deliveries(self):
        traces = p.build_traces(generate_events())
        late = [node for trace in traces.values()
                for node in trace["nodes"] if node["late"]]
        self.assertEqual(len(late), 4)
        self.assertTrue(all(node["kind"] == "delivered" for node in late))

    def test_picked_but_undelivered_is_incomplete(self):
        trace = p.build_traces(full_order()[:5])["ord-1"]
        self.assertFalse(trace["complete"])
        self.assertEqual(trace["missing_kinds"], ["delivered"])

    def test_seed_manifest_deterministic(self):
        first = seed_manifest()
        second = seed_manifest()
        self.assertEqual(first, second)
        self.assertEqual(first["events"], 264)
        self.assertTrue(first["synthetic"])


if __name__ == "__main__":
    unittest.main()
