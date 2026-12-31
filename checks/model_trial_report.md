# Isolated Blind Model Trial Report

## Protocol

This trial ran an independent external AI model (`gpt-6.3-astra` via OpenAI Codex CLI `--json`) inside a physically isolated clean-room workspace containing only the starter source tree and task environment. Hidden tests, solutions, checkpoints, and audit files were absent during every model turn and were never shown or applied to the trial workspace.

## Measured Results

| Step | Stage | Model | Input / Output Tokens (API Metered) | Wall Time | Outcome |
| ---: | :--- | :--- | :--- | ---: | :--- |
| 1 | blind_model_attempt_M1 | gpt-6.3-astra | 19107 / 2369 | 51.968 s | edited 2 file(s) |
| 2 | blind_model_attempt_M2 | gpt-6.3-astra | 18433 / 4577 | 95.477 s | edited 4 file(s) |
| 3 | blind_model_attempt_M3 | gpt-6.3-astra | 20406 / 5033 | 104.6 s | edited 3 file(s) |
| 4 | blind_model_attempt_M4 | gpt-6.3-astra | 20380 / 901 | 22.637 s | edited 1 file(s) |
| 5 | blind_model_live_grading | gpt-6.3-astra (cumulative clean-room diff) | 0 / 0 | 31.246 s | exit 1; #16 resolving provenance for metadata file / #16 DONE 0.0s |

## Calibration Summary

- Total API-metered tokens consumed: `78326` input tokens, `12880` output tokens.
- Distinct files modified autonomously by the blind model: `10` (`workspace/supply_observe/alert_router.py, workspace/supply_observe/inventory_ledger.py, workspace/supply_observe/metrics_registry.py, workspace/supply_observe/pii_redactor.py, workspace/supply_observe/pipeline.py, workspace/supply_observe/slo_evaluator.py, workspace/supply_observe/span_collector.py, workspace/supply_observe/supply_models.py, workspace/supply_observe/timeline_revisions.py, workspace/supply_observe/warehouse_simulator.py`).
- Complete unified diff preserved in `checks/model_trial_diff.patch` (`55678` bytes), verified clean with `git apply --check`.
- Final blind model live grading outcome: `exit 1` (`exit 1; #16 resolving provenance for metadata file | #16 DONE 0.0s`).
