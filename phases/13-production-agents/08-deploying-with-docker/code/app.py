"""The agent service that goes in the container: config from the environment, health checks, and a
SIGTERM handler that drains in-flight runs before exiting.

    AGENT_BASE_URL=... AGENT_MODEL=... python3 app.py

Endpoints: GET /healthz, GET /readyz, POST /v1/runs {"task": "...", "seconds": 2}  (the demo "runs" sleep)
"""
from __future__ import annotations

import json
import os
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SECRET_WORDS = ("KEY", "TOKEN", "SECRET", "PASSWORD")
SPEC = {  # name: (type, default or REQUIRED)
    "AGENT_BASE_URL": (str, "REQUIRED"),
    "AGENT_MODEL": (str, "REQUIRED"),
    "AGENT_API_KEY": (str, ""),
    "PORT": (int, 8080),
    "WORKERS": (int, 4),
    "SHUTDOWN_GRACE_SECONDS": (int, 25),
    "LOG_LEVEL": (str, "info"),
}


class ConfigError(Exception):
    pass


def load_config(env: dict) -> dict:
    """Twelve-factor config: everything from the environment, validated at startup, failing fast."""
    cfg, problems = {}, []
    for name, (typ, default) in SPEC.items():
        raw = env.get(name)
        if raw is None or raw == "":
            if default == "REQUIRED":
                problems.append(f"{name} is required")
                continue
            cfg[name] = default
            continue
        try:
            cfg[name] = typ(raw)
        except ValueError:
            problems.append(f"{name} must be {typ.__name__}, got {raw!r}")
    if cfg.get("AGENT_BASE_URL") and not str(cfg["AGENT_BASE_URL"]).startswith(("http://", "https://")):
        problems.append("AGENT_BASE_URL must start with http:// or https://")
    if cfg.get("LOG_LEVEL") not in (None, "debug", "info", "warning", "error"):
        problems.append(f"LOG_LEVEL must be debug|info|warning|error, got {cfg['LOG_LEVEL']!r}")
    if problems:
        raise ConfigError("; ".join(problems))
    return cfg


def redacted(cfg: dict) -> dict:
    return {k: ("***" if any(w in k for w in SECRET_WORDS) and v else v) for k, v in cfg.items()}


class App:
    def __init__(self, cfg: dict):
        self.cfg, self.draining, self.in_flight = cfg, False, 0
        self.lock = threading.Lock()
        self.done = threading.Condition(self.lock)

    def run(self, seconds: float) -> None:
        with self.lock:
            self.in_flight += 1
        try:
            time.sleep(seconds)                      # stands in for an agent run
        finally:
            with self.lock:
                self.in_flight -= 1
                self.done.notify_all()

    def drain(self, grace: float) -> bool:
        """Stop accepting; wait for in-flight runs up to `grace` seconds. True if they all finished."""
        self.draining = True
        end = time.monotonic() + grace
        with self.lock:
            while self.in_flight and time.monotonic() < end:
                self.done.wait(timeout=end - time.monotonic())
            return self.in_flight == 0


def handler(app: App):
    class H(BaseHTTPRequestHandler):
        def reply(self, code, body):
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/healthz":
                return self.reply(200, {"status": "ok"})
            if self.path == "/readyz":
                return self.reply(503 if app.draining else 200, {"ready": not app.draining})
            self.reply(404, {"error": "not found"})

        def do_POST(self):
            if app.draining:
                return self.reply(503, {"error": "draining"})
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            app.run(float(body.get("seconds", 1)))
            self.reply(200, {"status": "done", "task": body.get("task")})

        def log_message(self, *a):
            pass
    return H


def log(**event) -> None:
    print(json.dumps({"ts": round(time.time(), 3), **event}), flush=True)


def main() -> int:
    try:
        cfg = load_config(dict(os.environ))
    except ConfigError as e:
        log(event="config.invalid", error=str(e))
        return 78                                     # EX_CONFIG: the platform shows it as a config failure
    log(event="config.loaded", config=redacted(cfg))
    app = App(cfg)
    server = ThreadingHTTPServer(("0.0.0.0", cfg["PORT"]), handler(app))
    server.daemon_threads = True
    stop = threading.Event()

    def on_term(signum, frame):
        log(event="signal", name=signal.Signals(signum).name, in_flight=app.in_flight)
        stop.set()
    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    log(event="listening", port=server.server_address[1])
    stop.wait()
    t0 = time.monotonic()
    clean = app.drain(cfg["SHUTDOWN_GRACE_SECONDS"])
    log(event="drained" if clean else "grace.expired", seconds=round(time.monotonic() - t0, 2), left=app.in_flight)
    server.shutdown()
    return 0 if clean else 1


if __name__ == "__main__":
    sys.exit(main())
