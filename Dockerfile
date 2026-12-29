FROM python:3.12.7-slim-bookworm

# Failure isolation: the solve image holds the workspace and its pinned
# permissive test dependency only. Tests, solution patches, checkpoints,
# and check material are not copied in, so a solver cannot read the
# grader from inside the container filesystem.
WORKDIR /workspace
COPY requirements.txt /workspace/requirements.txt
RUN pip install --no-cache-dir -r /workspace/requirements.txt
COPY workspace /workspace
RUN useradd --create-home observer && chown -R observer:observer /workspace
USER observer
ENV PYTHONPATH=/workspace
CMD ["python3", "-m", "supply_observe.seed"]
