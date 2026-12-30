"""Structured log records for pipeline stages.

Every stage emits records with a level, a stage name, a virtual
timestamp taken from the event stream, and a redacted payload. Records
serialise to one JSON object per line so they can be shipped to any
sink without a parser guessing at free text. Sampling is deterministic
by record key, so replaying a batch emits the same sampled subset.

Redaction is delegated to the redactor gate. While that gate is open,
identifiers flow into log payloads unchanged, which is why the logger
and the redactor have to be fixed as one coupled fault.
"""

import hashlib
import json

from .errors import refusal_category
from .pii_redactor import redact_record, redact_text

LEVELS = {"debug": 10, "info": 20, "warning": 30, "error": 40}


class StructuredLogger:
    """Buffered structured logger with level filtering and sampling."""

    def __init__(self, stage, min_level="info", sample_rate=1.0):
        if min_level not in LEVELS:
            raise ValueError("unknown log level %r" % (min_level,))
        if not 0.0 <= sample_rate <= 1.0:
            raise ValueError("sample_rate must lie in [0, 1]")
        self.stage = stage
        self.min_level = min_level
        self.sample_rate = sample_rate
        self._buffer = []
        self._counts = {name: 0 for name in LEVELS}
        self._dropped = 0

    def _sampled_in(self, key):
        if self.sample_rate >= 1.0:
            return True
        digest = hashlib.sha256(str(key).encode("utf-8")).hexdigest()
        return int(digest[:8], 16) / 0xFFFFFFFF < self.sample_rate

    def log(self, level, message, at=0, key="", **fields):
        """Buffer one record; returns the record or None when filtered."""
        if level not in LEVELS:
            raise ValueError("unknown log level %r" % (level,))
        if LEVELS[level] < LEVELS[self.min_level]:
            self._dropped += 1
            return None
        if not self._sampled_in(key or message):
            self._dropped += 1
            return None
        record = {
            "level": level,
            "stage": self.stage,
            "at": int(at),
            "message": redact_text(message),
            "fields": redact_record(fields),
        }
        self._buffer.append(record)
        self._counts[level] += 1
        return record

    def log_event(self, level, message, event, **fields):
        """Log against an event, carrying its redacted identity fields."""
        payload = {
            "kind": event.get("kind"),
            "warehouse": event.get("warehouse"),
            "carrier": event.get("carrier"),
            "supplier": event.get("supplier"),
            "sku": event.get("sku"),
            "store": event.get("store"),
            "order_id": event.get("order_id"),
            "event_id": event.get("event_id"),
        }
        payload.update(fields)
        return self.log(
            level,
            message,
            at=int(event.get("arrived_at") or 0),
            key="%s:%s" % (event.get("source"), event.get("event_id")),
            **payload
        )

    def log_refusal(self, error, at=0):
        """Log a deliberate refusal under its stable category."""
        return self.log(
            "warning",
            "refusal: %s" % error,
            at=at,
            key=refusal_category(error),
            category=refusal_category(error),
        )

    def flush(self):
        """Return buffered records as JSON lines and clear the buffer."""
        lines = [
            json.dumps(record, sort_keys=True, separators=(",", ":"))
            for record in self._buffer
        ]
        self._buffer = []
        return lines

    def stats(self):
        """Emitted and dropped counts per level."""
        return {
            "stage": self.stage,
            "emitted": dict(self._counts),
            "dropped": self._dropped,
            "buffered": len(self._buffer),
        }
