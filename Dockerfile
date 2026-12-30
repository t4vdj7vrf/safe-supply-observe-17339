FROM python:3.12.7-slim-bookworm

# Failure isolation: the solve image holds only the starting workspace
# and the task instruction fixture. Grading material, reference
# patches, checkpoints, and check scripts are never copied in, so a
# solver cannot read the grader from inside the container filesystem.
# The build installs nothing, so it runs fully offline once the pinned
# base image is present. Runtime code uses the standard library only.
WORKDIR /workspace
COPY workspace /workspace
COPY fixtures/instruction.md /workspace/fixtures/instruction.md
RUN useradd --create-home observer && chown -R observer:observer /workspace
USER observer
ENV PYTHONPATH=/workspace
ENV SUPPLY_DB_HOST=db
ENV SUPPLY_DB_PORT=5432
ENV SUPPLY_DB_NAME=supply_observe
ENV SUPPLY_DB_USER=observer
CMD ["python3", "-c", "from supply_observe.seed import seed_manifest; import json; print(json.dumps(seed_manifest(), indent=2, sort_keys=True))"]
