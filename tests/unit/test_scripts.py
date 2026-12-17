"""Milestone 11 tests for the lifecycle scripts and model manifest."""

from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
MANIFEST = SCRIPTS / "models.lock"
SHELL_SCRIPTS = sorted(SCRIPTS.glob("*.sh")) + sorted((SCRIPTS / "lib").glob("*.sh"))


def _base_env(**overrides: str) -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "DJANGO_SETTINGS_MODULE": "config.settings.test",
            "PYTHON": str(ROOT / ".venv" / "bin" / "python"),
            "RUN_START_DELAY_SECONDS": "0.2",
        }
    )
    env.update(overrides)
    return env


def _pid_running(pid: int) -> bool:
    """True for a live, non-zombie process (test children are often zombies)."""

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    proc = Path(f"/proc/{pid}/stat")
    try:
        state = proc.read_text(encoding="utf-8", errors="replace").rsplit(")", 1)[1].split()[0]
    except (OSError, IndexError):
        return True
    return state != "Z"


def _wait_for(predicate, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


def _read_pid(path: Path) -> int | None:
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def _run(script: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [str(script), *args],
        cwd=ROOT,
        env=env or _base_env(),
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.mark.parametrize("script", SHELL_SCRIPTS, ids=lambda path: path.name)
def test_shell_scripts_are_executable_and_parse(script: Path):
    assert script.is_file()
    assert os.access(script, os.X_OK), f"{script} is not executable"
    result = subprocess.run(
        ["bash", "-n", str(script)], capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "script",
    [
        "setup.sh",
        "run.sh",
        "stop.sh",
        "download_models.sh",
        "build_offline_bundle.sh",
        "update.sh",
    ],
)
def test_scripts_have_help(script: str):
    result = _run(SCRIPTS / script, "--help")
    assert result.returncode == 0, result.stderr
    assert "Usage:" in result.stdout


def test_update_script_preserves_data_configuration_and_admin():
    text = (SCRIPTS / "update.sh").read_text(encoding="utf-8")
    assert "git -C \"$ROOT\" fetch" in text
    assert "git -C \"$ROOT\" reset --hard" in text
    assert "merge --ff-only" in text
    assert "restore_env_file" in text
    assert "--skip-admin" in text
    assert "--keep-admin-password" in text
    assert "--reuse-venv" in text
    assert "--no-migrate" in text
    assert "migrate --noinput" in text
    assert "collectstatic --noinput" in text
    assert "Skipping service restart" in text


def test_installer_installs_llm_runtime_for_local_models():
    install = (SCRIPTS / "install.sh").read_text(encoding="utf-8")
    setup = (SCRIPTS / "setup.sh").read_text(encoding="utf-8")
    common = (SCRIPTS / "lib" / "common.sh").read_text(encoding="utf-8")
    assert "install_llm_runtime" in install
    assert "llm_status" in install
    assert "install_llm_runtime" in setup
    assert "requirements-llm.txt" in common
    assert "llama_cpp" in common
    assert "--only-binary=:all:" in common
    assert "abetlen.github.io/llama-cpp-python/whl/cpu" in common


def test_makefile_exposes_lifecycle_targets():
    text = (ROOT / "Makefile").read_text(encoding="utf-8")
    targets = set(re.findall(r"^([a-zA-Z][\w-]*):", text, flags=re.MULTILINE))
    assert {
        "help",
        "setup",
        "models",
        "run",
        "stop",
        "test",
        "lint",
        "check",
        "migrate",
        "bundle",
        "clean",
    } <= targets
    # Recipe lines must use tabs; spaces silently break make.
    for line in text.splitlines():
        if line.startswith("    ") and not line.startswith("     "):
            pytest.fail(f"space-indented Makefile recipe: {line!r}")


def _manifest_rows() -> list[dict[str, str | int]]:
    rows = []
    for raw in MANIFEST.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        kind, dest, size, sha, url = line.split("|")
        rows.append(
            {
                "kind": kind,
                "dest": dest,
                "size": int(size),
                "sha": sha,
                "url": url,
            }
        )
    return rows


def test_manifest_is_pinned_and_has_every_model_kind():
    rows = _manifest_rows()
    assert rows
    assert {
        "llm-small",
        "llm-medium",
        "llm-large",
        "embedding",
        "reranker",
        "tessdata",
    } == {row["kind"] for row in rows}

    destinations = [str(row["dest"]) for row in rows]
    assert len(destinations) == len(set(destinations)), "duplicate destination"

    for row in rows:
        assert row["size"] > 0, row
        assert re.fullmatch(r"[0-9a-f]{64}", str(row["sha"])), row
        assert str(row["url"]).startswith("https://"), row
        assert ".." not in str(row["dest"]), row
        assert not str(row["dest"]).startswith("/"), row
        # Commit-pinned URLs (Hugging Face /resolve and raw GitHub), never
        # mutable branches.
        assert re.search(r"/[0-9a-f]{40}/", str(row["url"])), row


def _tiny_manifest(tmp_path: Path, payload: bytes, *, size: int | None = None, sha: str | None = None) -> tuple[Path, Path]:
    import hashlib

    models = tmp_path / "models"
    target = models / "llm" / "tiny.gguf"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)
    digest = sha or hashlib.sha256(payload).hexdigest()
    manifest = tmp_path / "models.lock"
    manifest.write_text(
        "llm-small|llm/tiny.gguf|"
        f"{len(payload) if size is None else size}|{digest}"
        "|https://example.invalid/tiny.gguf\n",
        encoding="utf-8",
    )
    return manifest, models


def test_download_models_verify_only_success(tmp_path: Path):
    manifest, models = _tiny_manifest(tmp_path, b"tiny-gguf")
    result = _run(
        SCRIPTS / "download_models.sh",
        "--verify-only",
        "--llm",
        "--profile",
        "small",
        "--manifest",
        str(manifest),
        env=_base_env(MODELS_DIR=str(models)),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "All selected model files are present and verified" in result.stdout
    assert "1 valid" in result.stdout


@pytest.mark.parametrize("failure", ["size", "checksum"])
def test_download_models_verify_only_rejects_corruption(tmp_path: Path, failure: str):
    if failure == "size":
        manifest, models = _tiny_manifest(tmp_path, b"tiny-gguf", size=999)
    else:
        manifest, models = _tiny_manifest(tmp_path, b"tiny-gguf", sha="0" * 64)
    result = _run(
        SCRIPTS / "download_models.sh",
        "--verify-only",
        "--llm",
        "--profile",
        "small",
        "--manifest",
        str(manifest),
        env=_base_env(MODELS_DIR=str(models)),
    )
    assert result.returncode == 1
    assert "FAILED" in result.stderr or "FAILED" in result.stdout
    assert "1 missing/corrupt" in result.stdout


def test_run_dry_run_resolves_gunicorn_and_worker(tmp_path: Path):
    result = _run(
        SCRIPTS / "run.sh",
        "--dry-run",
        "--settings",
        "config.settings.test",
        env=_base_env(
            SUPERVISOR_PID_FILE=str(tmp_path / "run" / "supervisor.pid"),
            RUN_LOG_DIR=str(tmp_path / "logs"),
        ),
    )
    assert result.returncode == 0, result.stderr
    assert "Dry run" in result.stdout
    assert "gunicorn config.wsgi:application" in result.stdout
    assert "run_worker" in result.stdout
    assert "config.settings.test" in result.stdout


def test_build_bundle_dry_run(tmp_path: Path):
    result = _run(
        SCRIPTS / "build_offline_bundle.sh",
        "--dry-run",
        "--skip-models",
        "--skip-wheels",
        "--skip-app",
        "--output",
        str(tmp_path / "bundle"),
        env=_base_env(),
    )
    assert result.returncode == 0, result.stderr
    assert "Dry run" in result.stdout
    assert str(tmp_path / "bundle") in result.stdout
    assert not (tmp_path / "bundle").exists()


def test_run_then_stop_cleans_up_children_and_pid_files(tmp_path: Path):
    run_dir = tmp_path / "run"
    pid_file = run_dir / "supervisor.pid"
    web_pid_file = run_dir / "web.pid"
    worker_pid_file = run_dir / "worker.pid"
    logs = tmp_path / "logs"

    env = _base_env(
        SUPERVISOR_PID_FILE=str(pid_file),
        RUN_LOG_DIR=str(logs),
        RUN_DIR=str(run_dir),
        WEB_COMMAND="exec sleep 60",
        WORKER_COMMAND="exec sleep 60",
    )
    supervisor = subprocess.Popen(
        [
            str(SCRIPTS / "run.sh"),
            "--no-migrate",
            "--no-collectstatic",
            "--settings",
            "config.settings.test",
        ],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        assert _wait_for(
            lambda: _read_pid(pid_file) is not None
            and _read_pid(web_pid_file) is not None
            and _read_pid(worker_pid_file) is not None
        ), "run.sh did not write its PID files"
        supervisor_pid = _read_pid(pid_file)
        web_pid = _read_pid(web_pid_file)
        worker_pid = _read_pid(worker_pid_file)
        assert supervisor_pid and web_pid and worker_pid
        assert _wait_for(
            lambda: supervisor_pid
            and _pid_running(supervisor_pid)
            and web_pid
            and _pid_running(web_pid)
            and worker_pid
            and _pid_running(worker_pid)
        )

        stop = _run(
            SCRIPTS / "stop.sh",
            "--timeout",
            "10",
            env=env,
        )
        assert stop.returncode == 0, stop.stdout + stop.stderr
        assert "Stopped" in stop.stdout
        supervisor.wait(timeout=10)
        assert supervisor.returncode == 0
        assert _wait_for(lambda: not _pid_running(web_pid) and not _pid_running(worker_pid))
        assert not pid_file.exists()
        assert not web_pid_file.exists()
        assert not worker_pid_file.exists()
    finally:
        if supervisor.poll() is None:
            supervisor.terminate()
            try:
                supervisor.wait(timeout=5)
            except subprocess.TimeoutExpired:
                supervisor.kill()
                supervisor.wait(timeout=5)
        for pid in (web_pid_file, worker_pid_file):
            value = _read_pid(pid)
            if value and _pid_running(value):
                os.kill(value, 9)
        for path in (pid_file, web_pid_file, worker_pid_file):
            path.unlink(missing_ok=True)


def test_stop_without_pid_file_is_a_noop(tmp_path: Path):
    result = _run(
        SCRIPTS / "stop.sh",
        "--timeout",
        "1",
        env=_base_env(
            SUPERVISOR_PID_FILE=str(tmp_path / "run" / "supervisor.pid"),
            RUN_DIR=str(tmp_path / "run"),
        ),
    )
    assert result.returncode == 0
    assert "Not running" in result.stdout
