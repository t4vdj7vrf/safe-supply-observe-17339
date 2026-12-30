FROM python:3.12.7-slim-bookworm

# Failure isolation: the image holds only the starting workspace, the
# database init scripts, the fixtures, the instruction, and the
# pinned driver lockfile. Grading material and reference patches are
# never copied in, so a solver cannot read the grader from inside the
# container filesystem. The pinned pg8000 and redis drivers install
# from requirements.lock at build time.
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/workspace
WORKDIR /workspace
COPY requirements.lock /workspace/requirements.lock
RUN pip install --no-cache-dir -r requirements.lock
COPY workspace /workspace
COPY db/init /workspace/db/init
COPY fixtures /workspace/fixtures
COPY instruction.md /workspace/instruction.md
RUN useradd --create-home observer && chown -R observer:observer /workspace
USER observer
EXPOSE 8080
CMD ["python3", "-m", "supply_observe.http_service"]
