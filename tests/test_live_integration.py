"""Live integration against real Postgres, Redis, and HTTP.

Runs only when REQUIRE_LIVE_INFRA=1 or PGHOST is present, which is
how the compose verify service invokes the suite. The checks here
use the native pg8000 and redis clients plus urllib directly, so
they verify what actually landed in the database and the cache
rather than trusting the pipeline account of itself.
"""

import json
import os
import sys
import unittest
import urllib.request
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "workspace"))

LIVE = os.environ.get("REQUIRE_LIVE_INFRA") == "1" or bool(
    os.environ.get("PGHOST")
)

KINDS = (
    "po_confirmed", "asn_sent", "warehouse_received",
    "inventory_reserved", "carrier_pickup", "delivered",
)
SOURCES = {
    "po_confirmed": "supplier-feed",
    "asn_sent": "supplier-feed",
    "warehouse_received": "warehouse-feed",
    "inventory_reserved": "warehouse-feed",
    "carrier_pickup": "carrier-feed",
    "delivered": "carrier-feed",
}


def make_events(order_id, suffix):
    events = []
    start = 1767225600
    for step, kind in enumerate(KINDS):
        offset = 180 if SOURCES[kind] == "warehouse-feed" else 0
        events.append({
            "source": SOURCES[kind],
            "event_id": "live-%s-%d" % (suffix, step),
            "order_id": order_id,
            "kind": kind,
            "occurred_at": start + step * 3600 + offset,
            "arrived_at": start + step * 3600 + 120,
            "causal_seq": step + 1,
            "qty": 10,
            "sku": "sku-live",
            "store": "store-live",
            "supplier": "sup-north",
            "warehouse": "wh-b",
            "carrier": "carrier-one",
            "clock_offset_sec": offset,
            "due_at": start + 6 * 3600,
        })
    duplicate = dict(events[4])
    duplicate["arrived_at"] += 900
    malformed = dict(events[0])
    malformed["event_id"] = "live-%s-bad" % suffix
    malformed["kind"] = "teleported"
    return events + [duplicate, malformed]


@unittest.skipUnless(LIVE, "live infrastructure not configured")
class LiveIntegrationTests(unittest.TestCase):
    def setUp(self):
        import pg8000.dbapi
        import redis

        self.suffix = uuid.uuid4().hex[:10]
        self.order_id = "live-order-%s" % self.suffix
        self.second_order_id = "live-order-b-%s" % self.suffix
        self.api_base = (
            os.environ.get("API_BASE_URL") or "http://api:8080"
        ).rstrip("/")
        self.pg = pg8000.dbapi.connect(
            host=os.environ.get("PGHOST") or "db",
            port=int(os.environ.get("PGPORT") or 5432),
            database=os.environ.get("PGDATABASE") or "supply_observe",
            user=os.environ.get("PGUSER") or "observer",
            password=os.environ.get("PGPASSWORD") or None,
            timeout=10,
        )
        self.cache = redis.Redis(
            host=os.environ.get("REDIS_HOST") or "cache",
            port=int(os.environ.get("REDIS_PORT") or 6379),
            decode_responses=True,
            socket_connect_timeout=5,
            socket_timeout=5,
        )

    def tearDown(self):
        try:
            cursor = self.pg.cursor()
            try:
                cursor.execute(
                    "DELETE FROM supply_events WHERE order_id IN (%s, %s)",
                    (self.order_id, self.second_order_id),
                )
                self.pg.commit()
            finally:
                cursor.close()
            self.cache.delete(
                "supply-observe:summary:latest",
                "supply-observe:orders:latest",
            )
        finally:
            self.pg.close()
            self.cache.close()

    def http_json(self, method, path, payload=None):
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            self.api_base + path, data=data, headers=headers, method=method
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(
                response.read().decode("utf-8")
            )

    def test_live_postgres_redis_and_http_end_to_end(self):
        from supply_observe import pipeline

        commands_before = self.cache.info("stats")[
            "total_commands_processed"
        ]
        self.assertTrue(self.cache.ping())

        status, health = self.http_json("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(health["status"], "ok")
        self.assertEqual(health["checks"]["postgres"], "ok")
        self.assertEqual(health["checks"]["redis"], "ok")

        events = make_events(self.order_id, self.suffix)
        status, account = self.http_json(
            "POST", "/process", {"events": events}
        )
        self.assertEqual(status, 200)
        self.assertEqual(account["counts"]["accepted"], 6)
        self.assertEqual(account["counts"]["duplicates"], 1)
        self.assertEqual(account["counts"]["rejected"], 1)
        trace = account["traces"][self.order_id]
        self.assertTrue(trace["complete"])
        self.assertEqual(
            [node["kind"] for node in trace["nodes"]], list(KINDS)
        )
        self.assertTrue(all("sku=" not in key for key in account["metrics"]))
        self.assertEqual(
            account["checksum"], pipeline.process(events)["checksum"]
        )

        persisted = pipeline.persist_events(events)
        self.assertTrue(persisted["stored"]["live"])
        self.assertEqual(persisted["stored"]["inserted"], 6)
        self.assertTrue(persisted["cached"]["live"])
        replay = pipeline.persist_events(events)
        self.assertEqual(replay["stored"]["inserted"], 0)
        self.assertEqual(replay["stored"]["duplicates"], 6)

        cursor = self.pg.cursor()
        try:
            cursor.execute(
                "SELECT COUNT(*) FROM supply_events WHERE order_id = %s",
                (self.order_id,),
            )
            self.assertEqual(int(cursor.fetchone()[0]), 6)
            cursor.execute(
                "SELECT corrected_at, occurred_at FROM supply_events "
                "WHERE order_id = %s AND kind = 'warehouse_received'",
                (self.order_id,),
            )
            corrected, occurred = cursor.fetchone()
            self.assertEqual(int(occurred) - int(corrected), 180)
            cursor.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = 'supply_events'"
            )
            columns = {row[0] for row in cursor.fetchall()}
            self.assertIn("corrected_at", columns)
            self.assertIn("causal_seq", columns)
            cursor.execute("SELECT 1")
            self.assertEqual(int(cursor.fetchone()[0]), 1)
        finally:
            cursor.close()

        raw_summary = self.cache.get("supply-observe:summary:latest")
        self.assertIsNotNone(raw_summary)
        summary = json.loads(raw_summary)
        self.assertEqual(summary["checksum"], account["checksum"])
        ttl = self.cache.ttl("supply-observe:summary:latest")
        self.assertGreater(ttl, 0)
        self.assertLessEqual(ttl, 3600)
        self.assertIn(
            self.order_id,
            self.cache.smembers("supply-observe:orders:latest"),
        )
        commands_after = self.cache.info("stats")[
            "total_commands_processed"
        ]
        self.assertGreater(commands_after, commands_before)

        second = make_events(self.second_order_id, self.suffix + "b")
        status, stored = self.http_json(
            "POST", "/events", {"events": second}
        )
        self.assertEqual(status, 200)
        self.assertEqual(stored["stored"]["inserted"], 6)
        status, found = self.http_json(
            "GET", "/orders/" + self.second_order_id
        )
        self.assertEqual(status, 200)
        self.assertTrue(found["trace"]["complete"])
        self.assertEqual(len(found["events"]), 6)


if __name__ == "__main__":
    unittest.main()
