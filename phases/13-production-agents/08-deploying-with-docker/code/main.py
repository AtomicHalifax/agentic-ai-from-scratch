"""Deploying with Docker: what makes an agent container safe to run, restart and roll.

    python3 main.py            # config checks, the deploy-file linter, and a real SIGTERM drain test
    python3 main.py --build    # also `docker build` the image, if Docker is installed

Three things are checked here, without needing Docker:
  1. config: every setting comes from the environment, is validated at startup, and secrets are redacted in logs
  2. deploy files: a linter for Dockerfile, .dockerignore and compose.yaml (pinned base, non-root user,
     exec-form CMD, health check, no secrets baked in, .env excluded, grace period > drain time, limits)
  3. shutdown: app.py is started as a real process, given a long request, sent SIGTERM, and must finish
     the request and exit 0, exactly what an orchestrator does on every deploy
Standard library only.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from app import ConfigError, load_config, redacted

HERE = Path(__file__).resolve().parent
DEPLOY = HERE / "deploy"

# ---------------------------------------------------------------- the linter

def lint_dockerfile(text: str) -> list[tuple[str, str]]:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    joined = "\n".join(lines)
    findings = []
    froms = [ln for ln in lines if ln.upper().startswith("FROM ")]
    for f in froms:
        image = f.split()[1]
        if ":" not in image.split("@")[0] or image.endswith(":latest"):
            findings.append(("error", f"unpinned base image `{image}`: pin a version tag (and ideally a digest)"))
    if not re.search(r"^USER\s+(?!root\b|0\b)\S+", joined, re.M | re.I):
        findings.append(("error", "no non-root USER: the agent (and any code it runs) would run as root"))
    for ln in lines:
        m = re.match(r"(ENV|ARG)\s+(\w+)", ln, re.I)
        if m and re.search(r"KEY|TOKEN|SECRET|PASSWORD", m.group(2), re.I):
            findings.append(("error", f"`{m.group(2)}` set in the image: secrets baked into layers are readable by anyone with the image"))
    cmd = [ln for ln in lines if ln.upper().startswith(("CMD ", "ENTRYPOINT "))]
    if not cmd:
        findings.append(("error", "no CMD or ENTRYPOINT"))
    elif not cmd[-1].split(None, 1)[1].lstrip().startswith("["):
        findings.append(("error", "shell-form CMD: /bin/sh is PID 1 and SIGTERM may never reach the app, so it can't drain"))
    if not any(ln.upper().startswith("HEALTHCHECK") for ln in lines):
        findings.append(("warn", "no HEALTHCHECK"))
    if re.search(r"^COPY\s+\.\s", joined, re.M | re.I):
        findings.append(("warn", "`COPY . ...` copies the whole context: make sure .dockerignore excludes .env, .git and data"))
    if re.search(r"pip install(?!.*--no-cache-dir)", joined):
        findings.append(("warn", "`pip install` without --no-cache-dir keeps the download cache in the image"))
    return findings


def lint_dockerignore(text: str) -> list[tuple[str, str]]:
    entries = {ln.strip() for ln in text.splitlines() if ln.strip() and not ln.startswith("#")}
    return [("error", f".dockerignore doesn't exclude `{p}`") for p in (".env", ".git") if p not in entries]


def lint_compose(text: str, drain_seconds: int) -> list[tuple[str, str]]:
    findings = []
    m = re.search(r"stop_grace_period:\s*(\d+)s", text)
    if not m:
        findings.append(("error", "no stop_grace_period: the default (10s) may kill runs mid-drain"))
    elif int(m.group(1)) <= drain_seconds:
        findings.append(("error", f"stop_grace_period {m.group(1)}s isn't longer than the {drain_seconds}s drain"))
    if re.search(r"(API_KEY|TOKEN|SECRET):\s*['\"]?[A-Za-z0-9_\-]{12,}", text):
        findings.append(("error", "a literal secret in compose.yaml: use ${VAR} from the environment or a secrets store"))
    for needle, msg in (("read_only: true", "filesystem not read-only"), ("cap_drop", "capabilities not dropped"),
                        ("memory:", "no memory limit"), ("image:", "image not tagged with a version")):
        if needle not in text:
            findings.append(("warn", msg))
    if re.search(r"image:\s*\S+:latest", text):
        findings.append(("error", "image tagged :latest: deploys aren't reproducible and rollback has nothing to roll to"))
    return findings


def show(title: str, findings: list[tuple[str, str]]) -> None:
    print(f"  {title}: {'clean' if not findings else f'{len(findings)} finding(s)'}")
    for level, msg in findings:
        print(f"    {level.upper():<5} {msg}")

# ---------------------------------------------------------------- the SIGTERM drill

def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def get(url: str) -> int:
    try:
        with urllib.request.urlopen(url, timeout=2) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def sigterm_drill(grace: int, run_seconds: float) -> dict:
    port = free_port()
    env = {**os.environ, "AGENT_BASE_URL": "http://localhost:11434/v1", "AGENT_MODEL": "llama3.2",
           "AGENT_API_KEY": "demo-key-value", "PORT": str(port), "SHUTDOWN_GRACE_SECONDS": str(grace)}
    proc = subprocess.Popen([sys.executable, str(HERE / "app.py")], env=env, stdout=subprocess.PIPE, text=True)
    lines: list[str] = []
    threading.Thread(target=lambda: lines.extend(iter(proc.stdout.readline, "")), daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        if any('"listening"' in ln for ln in lines):
            break
        time.sleep(0.05)
    result: dict = {}

    def long_request():
        req = urllib.request.Request(f"{base}/v1/runs", data=json.dumps({"task": "summarise", "seconds": run_seconds}).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                result["request"] = f"{r.status} {json.load(r)['status']}"
        except Exception as e:  # noqa: BLE001
            result["request"] = f"failed: {type(e).__name__}"
    t = threading.Thread(target=long_request)
    t.start()
    time.sleep(0.3)
    t0 = time.monotonic()
    proc.send_signal(signal.SIGTERM)
    time.sleep(0.2)
    result["readyz_while_draining"] = get(f"{base}/readyz")
    t.join()
    proc.wait(timeout=grace + 5)
    result["exit_code"] = proc.returncode
    result["seconds_after_sigterm"] = round(time.monotonic() - t0, 1)
    result["logs"] = [json.loads(ln) for ln in lines if ln.strip()]
    return result


def demo(build: bool) -> None:
    print("1. config from the environment\n")
    cases = [("valid", {"AGENT_BASE_URL": "https://api.example.com/v1", "AGENT_MODEL": "m", "AGENT_API_KEY": "s3cr3t-value"}),
             ("missing model, bad port", {"AGENT_BASE_URL": "https://api.example.com/v1", "PORT": "eighty"}),
             ("URL without scheme", {"AGENT_BASE_URL": "api.example.com", "AGENT_MODEL": "m"})]
    for label, env in cases:
        try:
            print(f"  {label:<24} ok: {redacted(load_config(env))}")
        except ConfigError as e:
            print(f"  {label:<24} refused to start: {e}")

    print("\n2. deploy files\n")
    show("deploy/Dockerfile", lint_dockerfile((DEPLOY / "Dockerfile").read_text()))
    show("deploy/.dockerignore", lint_dockerignore((DEPLOY / ".dockerignore").read_text()))
    show("deploy/compose.yaml", lint_compose((DEPLOY / "compose.yaml").read_text(), drain_seconds=25))
    show("deploy/Dockerfile.bad", lint_dockerfile((DEPLOY / "Dockerfile.bad").read_text()))

    print("\n3. SIGTERM while a 2-second run is in flight (app.py as a real process)\n")
    for grace in (5, 1):
        r = sigterm_drill(grace=grace, run_seconds=2.0)
        last = r["logs"][-1]
        print(f"  grace {grace}s: request -> {r.get('request')}, /readyz while draining -> {r['readyz_while_draining']}, "
              f"exit {r['exit_code']} after {r['seconds_after_sigterm']}s, last log: {last['event']}")
    print(f"  startup log line (secrets redacted): {json.dumps(r['logs'][0]['config'])}")

    if build:
        if shutil.which("docker"):
            out = subprocess.run(["docker", "build", "-f", "deploy/Dockerfile", "-t", "agent-service:dev", "."], cwd=HERE)
            print(f"\ndocker build exit code {out.returncode}")
        else:
            print("\n--build: docker is not installed here; nothing was built")


if __name__ == "__main__":
    demo("--build" in sys.argv)
