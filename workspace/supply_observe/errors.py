"""Typed failures for the supply observability pipeline.

The public contract leans on built in exception categories: callers
already guard against ValueError for refused input and KeyError for an
unknown snapshot name. These subclasses keep that contract intact while
giving operators a precise name to log and alert on. Every refusal in
the package is one of these types, so a batch failure can be isolated
by category instead of by matching message text.
"""


class ObservabilityError(Exception):
    """Base class for every deliberate refusal in this package."""


class ValidationError(ObservabilityError, ValueError):
    """An event, target, or configuration value broke its contract."""


class UnknownRuleVersion(ObservabilityError, ValueError):
    """Alert evaluation was asked for a rule version that is not pinned."""

    def __init__(self, rule_version, known_versions):
        self.rule_version = rule_version
        self.known_versions = tuple(known_versions)
        super().__init__(
            "unknown alert rule version %r (known: %s)"
            % (rule_version, ", ".join(self.known_versions))
        )


class SnapshotError(ObservabilityError):
    """A snapshot save or rollback was refused."""


class UnvalidatedSnapshot(SnapshotError, ValueError):
    """Only a validated snapshot may become a rollback target."""

    def __init__(self, name):
        self.snapshot_name = name
        super().__init__("snapshot %r was not validated" % (name,))


class UnknownSnapshot(SnapshotError, KeyError):
    """Rollback was asked for a name that was never saved."""

    def __init__(self, name):
        self.snapshot_name = name
        super().__init__("unknown snapshot %r" % (name,))


class BatchRejected(ObservabilityError, ValueError):
    """A batch carried malformed events and was isolated as a whole."""

    def __init__(self, rejected_count):
        self.rejected_count = int(rejected_count)
        super().__init__(
            "batch isolated: %d malformed event(s)" % self.rejected_count
        )


class StorageError(ObservabilityError):
    """The storage adapter could not honour its contract."""


def refusal_category(error):
    """Map an exception to the stable category used in log records."""
    if isinstance(error, UnknownRuleVersion):
        return "unknown_rule_version"
    if isinstance(error, UnvalidatedSnapshot):
        return "unvalidated_snapshot"
    if isinstance(error, UnknownSnapshot):
        return "unknown_snapshot"
    if isinstance(error, BatchRejected):
        return "batch_rejected"
    if isinstance(error, ValidationError):
        return "validation"
    if isinstance(error, StorageError):
        return "storage"
    if isinstance(error, ObservabilityError):
        return "observability"
    return "unexpected"
