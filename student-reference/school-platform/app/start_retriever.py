# app/start_retriever.py
from __future__ import annotations
import os, sys, time, atexit, subprocess, socket
from pathlib import Path
from threading import Lock
import requests

_local_session = requests.Session()
# Local service probes must never be routed through HTTP(S)_PROXY.  On some
# Windows environments requests otherwise stalls while connecting to a proxy
# even though the target is 127.0.0.1.
_local_session.trust_env = False

# Uvicorn imports the model before it binds its socket. Keep ownership of that
# pending process so Flask startup and concurrent requests cannot launch copies.
_processes: dict[tuple[str, int], subprocess.Popen] = {}
_process_lock = Lock()

def _is_port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0

def _health_ok(url: str, timeout=0.8) -> bool:
    try:
        r = _local_session.get(url, timeout=timeout)
        data = r.json()
        return (
            r.ok
            and data.get("ok") is True
            and data.get("num_records") is not None
            and data.get("num_clusters") is not None
        )
    except Exception:
        return False

def start_retriever_alongside_flask(
    proj_root: Path,
    service_dir: Path | None = None,
    host: str = "127.0.0.1",
    port: int = 7001,
    module: str = "retriever_api:app",
    wait_secs: float = 3.0,
    verbose: bool = True,
):
    """
    在 Flask 进程内同步拉起 uvicorn <module>，并在退出时终止。
    - proj_root：你的项目根目录（用于默认拼路径）
    - service_dir：retriever_api.py 所在目录（默认 proj_root/retriever_service）
    """
    service_dir = service_dir or (proj_root / "retriever_service")
    service_dir = service_dir.resolve()
    base_url = f"http://{host}:{port}"
    health_url = f"{base_url}/health"

    if verbose:
        print(f"[retriever] service_dir={service_dir}")
        print(f"[retriever] target  = {module} @ {host}:{port}")

    with _process_lock:
        process_key = (host, port)
        proc = _processes.get(process_key)
        if proc is not None and proc.poll() is None:
            return {"url": f"{base_url}/search", "proc": proc}
        # An externally managed service may already own this port.
        if _is_port_in_use(host, port):
            if verbose:
                print(f"[retriever] already running or starting at {base_url}")
            return {"url": f"{base_url}/search", "proc": None}

        cmd = [sys.executable, "-m", "uvicorn", module, "--host", host, "--port", str(port)]
        if verbose:
            print("[retriever] Popen:", " ".join(cmd), " cwd=", str(service_dir))
        proc = subprocess.Popen(
            cmd,
            cwd=str(service_dir),
            stdout=None,
            stderr=None,
            env=os.environ.copy(),
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        _processes[process_key] = proc

        def _cleanup():
            try:
                if proc.poll() is None:
                    if verbose:
                        print("[retriever] terminating uvicorn ...")
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except Exception:
                        proc.kill()
            except Exception:
                pass
        atexit.register(_cleanup)

    # 等待健康就绪
    t0 = time.time()
    while time.time() - t0 < wait_secs:
        if _health_ok(health_url, timeout=0.8):
            if verbose:
                print(f"[retriever] ready at {base_url}")
            break
        # 子进程若异常退出，直接抛错，便于你看到 uvicorn 的第一条 Traceback
        rc = proc.poll()
        if rc is not None and rc != 0:
            raise RuntimeError(f"retriever uvicorn crashed early with code {rc}")
        time.sleep(0.5)
    else:
        # 模型加载可能需要数分钟，不应阻塞 Flask 启动，更不应将存活的
        # 子进程误报为失败。检索端点在预热期间自行返回不可用即可。
        if verbose:
            print(f"[retriever] process is alive and still warming at {base_url}")

    return {"url": f"{base_url}/search", "proc": proc}
