"""Incident timeline revisions under late backfill.

An incident closes with the scans that had arrived by close time. A
delivery scan landing two days later must revise that account, not
rewrite it: revision 1 stays readable and unchanged, revision 2 names
the backfilled scans and becomes current. Auditors can therefore see
both what was believed at close and what the backfill changed.

Baseline behaviour returns one revision built from every event ever
seen, so the closed account silently absorbs scans that arrived after
the incident was declared over.
"""

from .trace_propagator import corrected_time, order_events


def _timeline_node(event):
    return {
        "kind": event["kind"],
        "event_id": event["event_id"],
        "corrected_at": corrected_time(event),
        "arrived_at": int(event["arrived_at"]),
        "qty": int(event.get("qty") or 0),
    }


def incident_timeline(accepted_events, order_id, closed_at):
    """Revisioned timeline for one order around an incident close."""
    mine = [event for event in accepted_events if event["order_id"] == order_id]
    nodes = [_timeline_node(event) for event in order_events(mine)]
    return {
        "order_id": order_id,
        "closed_at": int(closed_at),
        "revisions": [
            {"revision": 1, "nodes": nodes, "backfilled_event_ids": []}
        ],
        "current_revision": 1,
    }


def revision_diff(earlier, later):
    """What a later revision added relative to an earlier one."""
    earlier_ids = {node["event_id"] for node in earlier["nodes"]}
    later_ids = {node["event_id"] for node in later["nodes"]}
    return {
        "added_event_ids": sorted(later_ids - earlier_ids),
        "removed_event_ids": sorted(earlier_ids - later_ids),
        "earlier_nodes": len(earlier["nodes"]),
        "later_nodes": len(later["nodes"]),
    }


def timeline_summary(timeline):
    """Compact operator view of a revisioned timeline."""
    current = timeline["revisions"][-1]
    return {
        "order_id": timeline["order_id"],
        "closed_at": timeline["closed_at"],
        "current_revision": timeline["current_revision"],
        "revisions": len(timeline["revisions"]),
        "current_nodes": len(current["nodes"]),
        "backfilled_event_ids": list(current["backfilled_event_ids"]),
    }
