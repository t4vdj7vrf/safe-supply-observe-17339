"""Pipeline configuration with validated, explicit defaults.

Configuration decides the SLO target, the late threshold, and the
pinned alert rule version. Values are validated at construction so a
bad target or an unknown rule version fails at startup with a named
refusal, not midway through an incident recomputation. Mappings from
the environment or a config file pass through the same gate.
"""

from dataclasses import dataclass

from .errors import UnknownRuleVersion, ValidationError
from .slo_evaluator import RULE_VERSIONS, SLO_TARGET
from .supply_models import LATE_THRESHOLD_SEC


@dataclass(frozen=True)
class PipelineConfig:
    """Immutable settings for one pipeline deployment."""

    slo_target: float = SLO_TARGET
    late_threshold_sec: int = LATE_THRESHOLD_SEC
    rule_version: str = "v2"
    minute_bucket_sec: int = 60
    max_label_combinations: int = 36

    def __post_init__(self):
        if not 0 < float(self.slo_target) < 1:
            raise ValidationError("slo_target must lie in (0, 1)")
        if int(self.late_threshold_sec) <= 0:
            raise ValidationError("late_threshold_sec must be positive")
        if self.rule_version not in RULE_VERSIONS:
            raise UnknownRuleVersion(self.rule_version, sorted(RULE_VERSIONS))
        if int(self.minute_bucket_sec) != 60:
            raise ValidationError("minute buckets are fixed at 60 seconds")
        if int(self.max_label_combinations) <= 0:
            raise ValidationError("max_label_combinations must be positive")

    @classmethod
    def from_mapping(cls, mapping):
        """Build from a plain mapping, refusing unknown keys."""
        known = {
            "slo_target",
            "late_threshold_sec",
            "rule_version",
            "minute_bucket_sec",
            "max_label_combinations",
        }
        unknown = sorted(set(mapping) - known)
        if unknown:
            raise ValidationError(
                "unknown configuration keys: %s" % ", ".join(unknown)
            )
        values = {}
        if "slo_target" in mapping:
            values["slo_target"] = float(mapping["slo_target"])
        if "late_threshold_sec" in mapping:
            values["late_threshold_sec"] = int(mapping["late_threshold_sec"])
        if "rule_version" in mapping:
            values["rule_version"] = str(mapping["rule_version"])
        if "minute_bucket_sec" in mapping:
            values["minute_bucket_sec"] = int(mapping["minute_bucket_sec"])
        if "max_label_combinations" in mapping:
            values["max_label_combinations"] = int(
                mapping["max_label_combinations"]
            )
        return cls(**values)

    def to_mapping(self):
        return {
            "slo_target": self.slo_target,
            "late_threshold_sec": self.late_threshold_sec,
            "rule_version": self.rule_version,
            "minute_bucket_sec": self.minute_bucket_sec,
            "max_label_combinations": self.max_label_combinations,
        }

    def describe(self):
        """Operator readable one line summary of the pinned settings."""
        return (
            "target %.4f, late after %ds, alert rules %s, "
            "label budget %d combinations"
            % (
                self.slo_target,
                self.late_threshold_sec,
                self.rule_version,
                self.max_label_combinations,
            )
        )
