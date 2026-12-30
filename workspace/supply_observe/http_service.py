"""HTTP service exposing the pipeline over a real TCP listener.

The server is the standard library ThreadingHTTPServer. It owns no
business logic: every route delegates to a callback injected by the
pipeline entrypoint, so the behaviour served over HTTP is exactly
the behaviour of the pipeline module in the same workspace, whatever
implementation of that module is present. Health reporting is also
injected, which lets the pipeline probe its database and cache with
real queries while this module stays a thin transport layer.

Routes:
    GET  /health          injected health mapping, 503 when degraded
    POST /process         body {"events": [...]} returns the account
    POST /events          body {"events": [...]} persists a batch
    GET  /orders/<id>     injected per order lookup, 404 when absent
    GET  /routes          the route table below, for operators
"""

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse

ROUTES = (
    ("GET", "/health"),
    ("POST", "/process"),
    ("POST", "/events"),
    ("GET", "/orders/<order_id>"),
    ("GET", "/routes"),
)
MAX_BODY_BYTES = 8 * 1024 * 1024


def route_table():
    """Route list as plain mappings for diagnostics and docs."""
    return [{"method": method, "path": path} for method, path in ROUTES]


def _events_from(payload):
    if not isinstance(payload, dict):
        raise ValueError("request body must be a JSON object")
    events = payload.get("events")
    if not isinstance(events, list):
        raise ValueError("request body must carry an events list")
    return events


def make_handler(process_fn, health_fn, persist_fn=None, order_fn=None):
    """Build a request handler class bound to injected callbacks."""

    class SupplyRequestHandler(BaseHTTPRequestHandler):
        server_version = "SupplyObserve/3.0"
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):
            pass

        def _send_json(self, status, payload):
            body = json.dumps(payload, sort_keys=True, default=str)
            encoded = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def _read_json(self):
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > MAX_BODY_BYTES:
                raise ValueError("request body size out of range")
            raw = self.rfile.read(length)
            return json.loads(raw.decode("utf-8"))

        def do_GET(self):
            path = urlparse(self.path).path
            try:
                if path == "/health":
                    health = health_fn()
                    status = 200 if health.get("status") == "ok" else 503
                    self._send_json(status, health)
                elif path == "/routes":
                    self._send_json(200, {"routes": route_table()})
                elif path.startswith("/orders/") and order_fn is not None:
                    order_id = unquote(path[len("/orders/"):])
                    found = order_fn(order_id)
                    if found is None:
                        self._send_json(404, {"error": "unknown order",
                                              "order_id": order_id})
                    else:
                        self._send_json(200, found)
                else:
                    self._send_json(404, {"error": "unknown route",
                                          "path": path})
            except Exception as error:
                self._send_json(500, {"error": str(error)})

        def do_POST(self):
            path = urlparse(self.path).path
            try:
                payload = self._read_json()
                events = _events_from(payload)
                if path == "/process":
                    self._send_json(200, process_fn(events))
                elif path == "/events" and persist_fn is not None:
                    self._send_json(200, persist_fn(events))
                else:
                    self._send_json(404, {"error": "unknown route",
                                          "path": path})
            except ValueError as error:
                self._send_json(400, {"error": str(error)})
            except Exception as error:
                self._send_json(500, {"error": str(error)})

    return SupplyRequestHandler


def make_server(host, port, process_fn, health_fn,
                persist_fn=None, order_fn=None):
    """Create, but do not start, a ThreadingHTTPServer instance."""
    handler = make_handler(process_fn, health_fn,
                           persist_fn=persist_fn, order_fn=order_fn)
    return ThreadingHTTPServer((host, int(port)), handler)


def serve(host, port, process_fn, health_fn,
          persist_fn=None, order_fn=None):
    """Serve until interrupted, always closing the listener."""
    server = make_server(host, port, process_fn, health_fn,
                         persist_fn=persist_fn, order_fn=order_fn)
    try:
        server.serve_forever()
    finally:
        server.server_close()


def main():
    """Container entrypoint wiring the pipeline callbacks in.

    The pipeline import is deferred to call time so this transport
    module never imports the business layer at module load, and the
    served behaviour always comes from the pipeline beside it.
    """
    from . import pipeline

    host = os.environ.get("API_HOST") or "0.0.0.0"
    port = int(os.environ.get("API_PORT") or 8080)
    serve(
        host,
        port,
        process_fn=pipeline.process,
        health_fn=pipeline.health_status,
        persist_fn=pipeline.persist_events,
        order_fn=pipeline.order_lookup,
    )


if __name__ == "__main__":
    main()
