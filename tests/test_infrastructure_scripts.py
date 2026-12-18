"""Fast tests of startup guards without a Docker daemon."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess

import pytest


DOCKER = Path(__file__).resolve().parents[1] / "docker"
pytestmark = pytest.mark.skipif(shutil.which("sh") is None, reason="POSIX shell required")


@pytest.fixture
def source_guard(tmp_path):
    source = tmp_path / "region.osm.pbf"
    source.write_bytes(b"test extract")
    state = tmp_path / "state"
    state.mkdir()
    database = tmp_path / "database"
    database.mkdir()
    complete = database / "complete"
    env = {**os.environ, "IMPORT_COMPLETE": str(complete)}

    def run():
        return subprocess.run(["sh", str(DOCKER / "check-source.sh"),
                               str(source), str(state), str(database)],
                              env=env, capture_output=True, text=True, check=False)

    return source, state, database, complete, run


def test_source_guard_initializes_and_reuses(source_guard):
    source, state, database, complete, run = source_guard
    assert run().returncode == 0
    fingerprint = hashlib.sha256(source.read_bytes()).hexdigest()
    pending = state / "pending.sha256"
    assert pending.read_text().strip() == fingerprint
    assert run().returncode == 0
    complete.touch()
    assert run().returncode == 0
    marker = state / "source.sha256"
    pending.rename(marker)
    before = marker.stat()
    assert run().returncode == 0
    assert marker.stat().st_mtime_ns == before.st_mtime_ns
    source.write_bytes(b"changed extract")
    result = run()
    assert result.returncode != 0 and "Source changed" in result.stderr
    assert marker.read_text().strip() == fingerprint


def test_source_guard_rejects_untracked_database(source_guard):
    source, state, database, complete, run = source_guard
    (database / "existing-data").touch()
    result = run()
    assert result.returncode != 0 and "Untracked database" in result.stderr
    assert not list(state.iterdir())


def test_source_guard_rejects_interrupted_import(source_guard):
    source, state, database, complete, run = source_guard
    assert run().returncode == 0
    (database / "partial-data").touch()
    result = run()
    assert result.returncode != 0 and "Interrupted import" in result.stderr
    source.write_bytes(b"other source")
    result = run()
    assert result.returncode != 0 and "different source" in result.stderr


def test_source_guard_requires_native_completion(source_guard):
    source, state, database, complete, run = source_guard
    assert run().returncode == 0
    (state / "pending.sha256").rename(state / "source.sha256")
    result = run()
    assert result.returncode != 0 and "completion marker missing" in result.stderr


@pytest.fixture
def preflight(tmp_path):
    docker = tmp_path / "docker"
    docker.mkdir()
    for name in ("verify-inputs.sh", "compose-up-build.sh"):
        shutil.copyfile(DOCKER / name, docker / name)
    data = tmp_path / "data"
    data.mkdir()
    binary = tmp_path / "bin"
    binary.mkdir()
    mock = binary / "docker"
    mock.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$DOCKER_LOG"\nexit "${DOCKER_STATUS:-0}"\n')
    mock.chmod(0o755)
    log = tmp_path / "docker.log"
    env = {**os.environ, "PATH": str(binary) + os.pathsep + os.environ["PATH"],
           "DOCKER_LOG": str(log), "DOCKER_STATUS": "0"}

    def run(script="verify-inputs.sh", shell="sh"):
        return subprocess.run([shell, str(docker / script)], cwd=tmp_path, env=env,
                              capture_output=True, text=True, check=False)

    return data, docker, log, env, run


def test_preflight_missing_input_does_not_invoke_docker(preflight):
    data, docker, log, env, run = preflight
    result = run()
    assert result.returncode != 0 and "Missing" in result.stderr
    assert not log.exists()


def test_preflight_accepts_three_inputs(preflight):
    data, docker, log, env, run = preflight
    (data / "switzerland-latest.osm.pbf").write_bytes(b"extract")
    (data / "config.yaml").write_text("{}")
    (data / "tourguide.db").touch()
    assert run().returncode == 0
    assert "config --quiet" in log.read_text()
    assert (docker / "git-ignored" / "cache").is_dir()


@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("flock") is None,
                    reason="Bash and flock required")
def test_startup_does_not_continue_after_failed_compose_validation(preflight):
    data, docker, log, env, run = preflight
    (data / "switzerland-latest.osm.pbf").write_bytes(b"extract")
    (data / "config.yaml").write_text("{}")
    env["DOCKER_STATUS"] = "1"
    assert run("compose-up-build.sh", "bash").returncode != 0
    assert len(log.read_text().splitlines()) == 1
    env["DOCKER_STATUS"] = "0"
    assert run("compose-up-build.sh", "bash").returncode == 0
    assert log.read_text().splitlines()[-1].endswith("up --build --wait")
