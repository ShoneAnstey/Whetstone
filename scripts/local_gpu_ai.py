#!/usr/bin/env python3
"""Manage Whetstone's optional project-local Ollama service (Linux/WSL)."""

import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / ".local-ai"
BINARY = DATA / "runtime/bin/ollama"
PID = DATA / "server.pid"
URL = "http://127.0.0.1:11435"
MODEL = "qwen3-vl:2b-instruct-q4_K_M"


def api(route, body=None, timeout=5):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(URL + route, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.load(response)


def process_id():
    if PID.exists():
        pid = int(PID.read_text())
        try:
            if Path(f"/proc/{pid}/exe").resolve(strict=True) == BINARY.resolve():
                return pid
        except FileNotFoundError:
            pass
    return None


def start():
    if process_id():
        print("Whetstone Ollama is already running:", URL)
        return
    if not BINARY.is_file():
        raise SystemExit("Project runtime is missing: " + str(BINARY))
    try:
        api("/api/version")
    except (OSError, urllib.error.URLError):
        pass
    else:
        raise SystemExit("Port 11435 already serves another process; no service was changed.")
    DATA.mkdir(exist_ok=True)
    env = os.environ.copy()
    env.update(
        HOME=str(DATA / "home"),
        OLLAMA_MODELS=str(DATA / "models"),
        OLLAMA_HOST="127.0.0.1:11435",
        OLLAMA_NO_CLOUD="1",
        OLLAMA_NUM_PARALLEL="1",
        OLLAMA_MAX_LOADED_MODELS="1",
        OLLAMA_CONTEXT_LENGTH="4096",
        OLLAMA_KEEP_ALIVE="2m",
        LD_LIBRARY_PATH="/usr/lib/wsl/lib:" + env.get("LD_LIBRARY_PATH", ""),
    )
    with (DATA / "server.log").open("ab") as log:
        child = subprocess.Popen(
            [str(BINARY), "serve"],
            cwd=ROOT,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
    PID.write_text(str(child.pid))
    for _ in range(40):
        if child.poll() is not None:
            raise SystemExit("Server exited; see " + str(DATA / "server.log"))
        try:
            version = api("/api/version")
            print("Started", version["version"], "at", URL)
            return
        except OSError:
            time.sleep(0.25)
    raise SystemExit("Server has not become ready; inspect " + str(DATA / "server.log"))


def stop():
    pid = process_id()
    if pid:
        os.kill(pid, signal.SIGTERM)
        print("Stopped Whetstone Ollama.")
    else:
        print("Whetstone Ollama is not running.")


def pull():
    req = urllib.request.Request(
        URL + "/api/pull", data=json.dumps({"model": MODEL}).encode(), headers={"Content-Type": "application/json"}
    )
    last_print = 0.0
    with urllib.request.urlopen(req, timeout=1800) as response:
        for line in response:
            item = json.loads(line)
            if item.get("error"):
                raise SystemExit(item["error"])
            now = time.monotonic()
            if now - last_print > 5 or item.get("status") == "success":
                percent = 100 * item.get("completed", 0) / item.get("total", 1)
                print(item.get("status", ""), f"{percent:.0f}%" if "total" in item else "", flush=True)
                last_print = now


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["start", "stop", "status", "pull"])
    action = parser.parse_args().action
    if action == "start":
        start()
    elif action == "stop":
        stop()
    elif action == "pull":
        pull()
    else:
        print(json.dumps(api("/api/ps"), indent=2))


if __name__ == "__main__":
    main()
