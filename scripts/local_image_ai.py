#!/usr/bin/env python3
"""Start/stop Whetstone's project-local ComfyUI service in Linux or WSL."""

import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / ".local-ai"
PYTHON = DATA / "comfy-venv/bin/python"
ENTRY = DATA / "ComfyUI/main.py"
PID = DATA / "comfy.pid"
URL = "http://127.0.0.1:8188"


def stats():
    with urllib.request.urlopen(URL + "/system_stats", timeout=3) as response:
        return json.load(response)


def process_id():
    if PID.exists():
        pid = int(PID.read_text())
        try:
            args = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
        except FileNotFoundError:
            return None
        if args[:2] == [os.fsencode(PYTHON), os.fsencode(ENTRY)]:
            return pid
    return None


def start():
    if process_id():
        print("Whetstone ComfyUI is already running:", URL)
        return
    if not PYTHON.is_file() or not ENTRY.is_file():
        raise SystemExit("Project-local ComfyUI installation is missing.")
    try:
        stats()
    except OSError:
        pass
    else:
        raise SystemExit("Another service is using port 8188; no service was changed.")
    cache = DATA / "comfy-cache"
    cache.mkdir(exist_ok=True)
    env = os.environ.copy()
    env.update(
        HOME=str(DATA / "comfy-home"),
        XDG_CACHE_HOME=str(cache),
        HF_HOME=str(cache / "huggingface"),
        TORCH_HOME=str(cache / "torch"),
        CUDA_CACHE_PATH=str(cache / "cuda"),
        HF_HUB_OFFLINE="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        TRANSFORMERS_OFFLINE="1",
        DO_NOT_TRACK="1",
        COMFYUI_DISABLE_PRODUCT_TIPS="1",
        LD_LIBRARY_PATH="/usr/lib/wsl/lib:" + env.get("LD_LIBRARY_PATH", ""),
    )
    args = [
        str(PYTHON),
        str(ENTRY),
        "--listen",
        "127.0.0.1",
        "--port",
        "8188",
        "--offline",
        "--disable-all-custom-nodes",
        "--disable-product-tips",
        "--preview-method",
        "none",
        "--reserve-vram",
        "2",
    ]
    with (DATA / "comfy-server.log").open("ab") as log:
        child = subprocess.Popen(
            args,
            cwd=ENTRY.parent,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
    PID.write_text(str(child.pid))
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        if child.poll() is not None:
            raise SystemExit("Server exited; see " + str(DATA / "comfy-server.log"))
        try:
            info = stats()
            print("Ready:", URL)
            print(json.dumps(info.get("devices", []), indent=2))
            return
        except OSError:
            time.sleep(0.5)
    raise SystemExit("Server is still starting; see " + str(DATA / "comfy-server.log"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["start", "stop", "status"])
    action = parser.parse_args().action
    if action == "start":
        start()
    elif action == "stop":
        pid = process_id()
        if pid:
            os.kill(pid, signal.SIGTERM)
            print("Stopped Whetstone ComfyUI.")
        else:
            print("Whetstone ComfyUI is not running.")
    else:
        print(json.dumps(stats(), indent=2))


if __name__ == "__main__":
    main()
