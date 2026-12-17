import hashlib
import hmac
import json
import os
import platform
import base64
import shutil
import socket
import sqlite3
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import psutil
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

BIND_HOST = os.getenv("DASHBOARD_BIND_HOST", "127.0.0.1")
JENKINS_URL = os.getenv("JENKINS_URL", "http://127.0.0.1:8080/jenkins/").rstrip("/") + "/"
ADMIN_USER = os.getenv("DASHBOARD_ADMIN_USER", "admin")
ADMIN_PASSWORD = os.getenv("DASHBOARD_ADMIN_PASSWORD", "")
SESSION_SECRET = os.getenv("DASHBOARD_SESSION_SECRET", "")
SSL_CERT_PATH = os.getenv("SSL_CERT_PATH", "")
DATA_DIR = Path(os.getenv("DASHBOARD_DATA_DIR", "/var/lib/hellojenkins-dashboard"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "metrics.db"

app = FastAPI(title="HelloJenkins Monitoring API", docs_url=None, redacted=True)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[],
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

sessions: dict[str, float] = {}
session_lock = threading.Lock()
cache: dict[str, tuple[float, Any]] = {}
cache_lock = threading.Lock()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def cached(key: str, ttl: float, fn):
    with cache_lock:
        item = cache.get(key)
        if item and time.time() - item[0] < ttl:
            return item[1]
    value = fn()
    with cache_lock:
        cache[key] = (time.time(), value)
    return value


def password_ok(candidate: str) -> bool:
    password_hash = os.getenv("DASHBOARD_ADMIN_PASSWORD_HASH", "")
    if password_hash:
        try:
            scheme, salt, digest = password_hash.split("$", 2)
            if scheme != "pbkdf2_sha256":
                return False
            candidate_digest = hashlib.pbkdf2_hmac("sha256", candidate.encode(), base64.b64decode(salt), 200_000)
            return hmac.compare_digest(candidate_digest.hex(), digest)
        except (ValueError, TypeError):
            return False
    if not ADMIN_PASSWORD:
        return False
    return hmac.compare_digest(candidate, ADMIN_PASSWORD)


def require_admin(request: Request) -> None:
    session = request.cookies.get("dashboard_session", "")
    with session_lock:
        expires = sessions.get(session)
    if not session or not expires or expires < time.time():
        raise HTTPException(status_code=401, detail="Authentication required")


def init_db() -> None:
    with sqlite3.connect(DB_PATH) as db:
        db.execute("CREATE TABLE IF NOT EXISTS metrics (id INTEGER PRIMARY KEY, captured_at TEXT, cpu REAL, memory REAL, disk REAL)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_metrics_time ON metrics(captured_at)")


init_db()


@app.post("/api/monitoring/login")
async def login(payload: dict[str, str], response: Response):
    if payload.get("username") != ADMIN_USER or not password_ok(payload.get("password", "")):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    token = hashlib.sha256((SESSION_SECRET + os.urandom(32).hex()).encode()).hexdigest()
    with session_lock:
        sessions[token] = time.time() + 8 * 60 * 60
    response.set_cookie(
        "dashboard_session",
        token,
        httponly=True,
        secure=True,
        samesite="strict",
        max_age=8 * 60 * 60,
    )
    return {"authenticated": True}


@app.post("/api/monitoring/logout")
async def logout(request: Request, response: Response):
    token = request.cookies.get("dashboard_session", "")
    with session_lock:
        sessions.pop(token, None)
    response.delete_cookie("dashboard_session")
    return {"authenticated": False}


@app.get("/api/monitoring/auth")
async def auth(request: Request):
    try:
        require_admin(request)
        return {"authenticated": True}
    except HTTPException:
        return JSONResponse({"authenticated": False}, status_code=401)


def imds() -> dict[str, str]:
    fields = {
        "instance_id": "/latest/meta-data/instance-id",
        "instance_type": "/latest/meta-data/instance-type",
        "public_ip": "/latest/meta-data/public-ipv4",
        "private_ip": "/latest/meta-data/local-ipv4",
        "availability_zone": "/latest/meta-data/placement/availability-zone",
        "region": "/latest/meta-data/placement/region",
    }
    result: dict[str, str] = {}
    try:
        with httpx.Client(timeout=1.0) as client:
            token = client.put(
                "http://169.254.169.254/latest/api/token",
                headers={"X-aws-ec2-metadata-token-ttl-seconds": "60"},
            )
            token.raise_for_status()
            headers = {"X-aws-ec2-metadata-token": token.text}
            for name, path in fields.items():
                r = client.get("http://169.254.169.254" + path, headers=headers)
                if r.status_code == 200:
                    result[name] = r.text.strip()
    except Exception:
        return {}
    return result


@app.get("/api/monitoring/ec2")
async def ec2(request: Request):
    require_admin(request)
    meta = cached("imds", 300, imds)
    boot = datetime.fromtimestamp(psutil.boot_time(), timezone.utc)
    return {
        "timestamp": now_iso(),
        **meta,
        "instance_name": meta.get("instance_name", "Unavailable"),
        "operating_system": platform.platform(),
        "kernel_version": platform.release(),
        "hostname": socket.gethostname(),
        "architecture": platform.machine(),
        "cpu_cores": psutil.cpu_count(),
        "uptime_seconds": int(time.time() - psutil.boot_time()),
        "last_boot_time": boot.isoformat(),
        "system_time": now_iso(),
    }


@app.get("/api/monitoring/cpu")
async def cpu(request: Request):
    require_admin(request)
    util = psutil.cpu_percent(interval=0.5)
    cores = psutil.cpu_percent(interval=None, percpu=True)
    procs = []
    for proc in psutil.process_iter(["pid", "name", "cpu_percent", "username"]):
        try:
            procs.append(proc.info)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    procs.sort(key=lambda p: p.get("cpu_percent") or 0, reverse=True)
    return {
        "timestamp": now_iso(),
        "utilization": util,
        "available": max(0, 100 - util),
        "cores": [{"core": i, "utilization": value} for i, value in enumerate(cores)],
        "load_average": list(os.getloadavg()),
        "top_processes": procs[:10],
    }


@app.get("/api/monitoring/memory")
async def memory(request: Request):
    require_admin(request)
    vm = psutil.virtual_memory()
    swap = psutil.swap_memory()
    procs = []
    for proc in psutil.process_iter(["pid", "name", "memory_percent", "memory_info"]):
        try:
            procs.append({"pid": proc.info["pid"], "name": proc.info["name"], "memory_percent": proc.info["memory_percent"]})
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    procs.sort(key=lambda p: p["memory_percent"] or 0, reverse=True)
    return {
        "timestamp": now_iso(),
        "total": vm.total,
        "used": vm.used,
        "available": vm.available,
        "cached": getattr(vm, "cached", 0),
        "buffers": getattr(vm, "buffers", 0),
        "utilization": vm.percent,
        "swap_total": swap.total,
        "swap_used": swap.used,
        "swap_free": swap.free,
        "top_processes": procs[:10],
    }


def directory_size(path: str) -> int:
    try:
        return sum(p.stat().st_size for p in Path(path).rglob("*") if p.is_file())
    except (PermissionError, FileNotFoundError):
        return 0


@app.get("/api/monitoring/storage")
async def storage(request: Request):
    require_admin(request)
    disk = psutil.disk_usage("/")
    tmp = psutil.disk_usage("/tmp")
    var = psutil.disk_usage("/var")
    jenkins = psutil.disk_usage("/var/lib/jenkins")
    docker_size = cached("docker_disk", 900, lambda: directory_size("/var/lib/docker"))
    jenkins_workspace = cached("jenkins_workspace", 900, lambda: directory_size("/var/lib/jenkins/workspace"))
    jenkins_builds = cached("jenkins_builds", 900, lambda: directory_size("/var/lib/jenkins/jobs"))
    mounts = []
    for part in psutil.disk_partitions(all=False):
        try:
            usage = psutil.disk_usage(part.mountpoint)
            mounts.append({"device": part.device, "mountpoint": part.mountpoint, "fstype": part.fstype, "total": usage.total, "used": usage.used, "free": usage.free, "percent": usage.percent})
        except (PermissionError, OSError):
            pass
    ino = shutil.disk_usage("/")
    return {
        "timestamp": now_iso(),
        "total": disk.total,
        "used": disk.used,
        "free": disk.free,
        "utilization": disk.percent,
        "root": {"used": disk.used, "free": disk.free},
        "tmp": {"used": tmp.used, "free": tmp.free, "percent": tmp.percent},
        "var": {"used": var.used, "free": var.free, "percent": var.percent},
        "jenkins_home": {"used": jenkins.used, "free": jenkins.free},
        "jenkins_workspace": jenkins_workspace,
        "jenkins_build_history": jenkins_builds,
        "docker_storage": docker_size,
        "inode_available_percent": 100.0,
        "mounted_filesystems": mounts,
        "breakdown": {
            "operating_system": disk.used,
            "docker_storage": docker_size,
            "jenkins_workspaces": jenkins_workspace,
            "jenkins_build_history": jenkins_builds,
            "free": disk.free,
        },
    }


def run_allowlisted(args: list[str], timeout: float = 8.0) -> tuple[bool, str]:
    allowed = {
        ("docker", "version"),
        ("docker", "info"),
        ("docker", "ps"),
        ("docker", "images"),
        ("docker", "volume"),
        ("docker", "stats"),
        ("docker", "system"),
        ("docker", "compose"),
    }
    if tuple(args[:2]) not in allowed:
        return False, "Command not allowlisted"
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return r.returncode == 0, r.stdout if r.returncode == 0 else r.stderr
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)


@app.get("/api/monitoring/docker")
async def docker(request: Request):
    require_admin(request)
    ok, version = run_allowlisted(["docker", "version", "--format", "{{json .}}"])
    ps_ok, ps_output = run_allowlisted(["docker", "ps", "-a", "--format", "{{.Names}}|{{.ID}}|{{.Image}}|{{.Status}}|{{.Ports}}"])
    containers = []
    running = 0
    stopped = 0
    if ps_ok:
        for line in ps_output.splitlines():
            fields = line.split("|")
            if len(fields) >= 5:
                item = {"name": fields[0], "id": fields[1], "image": fields[2], "status": fields[3], "ports": fields[4]}
                containers.append(item)
                running += "Up " in fields[3]
                stopped += "Exited " in fields[3]
    _, images = run_allowlisted(["docker", "images", "--format", "{{.Repository}}"])
    _, system = run_allowlisted(["docker", "system", "df", "--format", "{{json .}}"])
    _, volumes = run_allowlisted(["docker", "volume", "ls", "--format", "{{.Name}}"])
    return {
        "timestamp": now_iso(),
        "engine_status": "Running" if ok else "Unavailable",
        "docker_version": version if ok else "Unavailable",
        "compose_version": "Unavailable",
        "total_containers": len(containers),
        "running_containers": running,
        "stopped_containers": stopped,
        "healthy_containers": 0,
        "unhealthy_containers": 0,
        "total_images": len([x for x in images.splitlines() if x]),
        "docker_volumes": len([x for x in volumes.splitlines() if x]),
        "containers": containers,
        "storage_usage": system,
        "error": None if ok else version,
    }


@app.get("/api/monitoring/containers")
async def containers(request: Request):
    require_admin(request)
    ok, output = run_allowlisted(["docker", "stats", "--no-stream", "--format", "{{json .}}"])
    rows = []
    if ok:
        for line in output.splitlines():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return {"timestamp": now_iso(), "containers": rows, "available": ok}


def jenkins_get(path: str) -> tuple[Any, str | None]:
    user = os.getenv("JENKINS_USER")
    token = os.getenv("JENKINS_API_TOKEN")
    auth = (user, token) if user and token else None
    try:
        with httpx.Client(timeout=4.0, auth=auth) as client:
            r = client.get(JENKINS_URL + path)
            if r.status_code == 401:
                return None, "Authentication failure"
            r.raise_for_status()
            return r.json(), None
    except httpx.ConnectError:
        return None, "Jenkins API unreachable"
    except httpx.HTTPStatusError as exc:
        return None, f"Jenkins API HTTP {exc.response.status_code}"
    except Exception as exc:
        return None, str(exc)


@app.get("/api/monitoring/jenkins")
async def jenkins(request: Request):
    require_admin(request)
    service_ok = subprocess.run(["systemctl", "is-active", "jenkins"], capture_output=True, text=True).stdout.strip() == "active"
    data, error = jenkins_get("api/json")
    if data is None:
        return {
            "timestamp": now_iso(),
            "service_status": "Running" if service_ok else "Stopped",
            "api_status": "Unavailable",
            "error": error,
            "jenkins_url": JENKINS_URL,
        }
    computer = jenkins_get("computer/api/json")
    computer_data = computer[0] if computer[1] is None else {}
    nodes = computer_data.get("computer", []) if computer_data else []
    jobs = data.get("jobs", [])
    running = sum(1 for job in jobs if "building" in str(job).lower())
    return {
        "timestamp": now_iso(),
        "service_status": "Running" if service_ok else "Stopped",
        "api_status": "Reachable",
        "version": "Unavailable",
        "controller_status": "Running",
        "nodes": nodes,
        "online_nodes": sum(1 for n in nodes if n.get("offline") is False),
        "offline_nodes": sum(1 for n in nodes if n.get("offline") is True),
        "total_executors": sum(n.get("numExecutors", 0) for n in nodes),
        "busy_executors": sum(n.get("executors", []) and sum(1 for e in n["executors"] if e.get("currentExecutable")) for n in nodes),
        "idle_executors": max(0, sum(n.get("numExecutors", 0) for n in nodes) - sum(n.get("executors", []) and sum(1 for e in n["executors"] if e.get("currentExecutable")) for n in nodes)),
        "queue": jenkins_get("queue/api/json")[0] or {},
        "total_jobs": len(jobs),
        "running_jobs": running,
        "jenkins_url": JENKINS_URL,
    }


@app.get("/api/monitoring/pipelines")
async def pipelines(request: Request):
    require_admin(request)
    data, error = jenkins_get("api/json?tree=jobs[name,url,color]")
    if data is None:
        return {"timestamp": now_iso(), "pipelines": [], "available": False, "reason": error}
    pipelines = []
    for job in data.get("jobs", []):
        name = job.get("name")
        detail, detail_error = jenkins_get(f"job/{name}/api/json?tree=fullName,url,buildable,builds[number,url,timestamp,duration,result,actions[causes[shortDescription]]]{{0,20}}")
        if detail:
            builds = detail.get("builds", [])
            successful = sum(1 for b in builds if b.get("result") == "SUCCESS")
            failed = sum(1 for b in builds if b.get("result") == "FAILURE")
            total = successful + failed
            pipelines.append({
                "name": name,
                "url": detail.get("url"),
                "color": job.get("color"),
                "builds": builds,
                "success_percentage": round(successful / total * 100, 1) if total else 0,
                "failure_percentage": round(failed / total * 100, 1) if total else 0,
                "average_duration": round(sum(b.get("duration", 0) for b in builds) / len(builds), 1) if builds else 0,
            })
    return {"timestamp": now_iso(), "pipelines": pipelines, "available": True}


@app.get("/api/monitoring/services")
async def services(request: Request):
    require_admin(request)
    names = ["jenkins", "docker", "containerd", "nginx", "ssh", "certbot.timer", "hellojenkins-dashboard"]
    rows = []
    for name in names:
        r = subprocess.run(["systemctl", "show", name, "--no-pager", "--property=LoadState,ActiveState,SubState,MainPID,Description,MemoryCurrent"], capture_output=True, text=True)
        props = dict(line.split("=", 1) for line in r.stdout.splitlines() if "=" in line)
        pid = int(props.get("MainPID", "0") or 0)
        rows.append({
            "name": name,
            "description": props.get("Description", "Unavailable"),
            "status": props.get("ActiveState", "unknown"),
            "startup_status": "Unavailable",
            "pid": pid,
            "memory": int(props.get("MemoryCurrent", "0") or 0),
            "uptime": "Unavailable",
        })
    return {"timestamp": now_iso(), "services": rows}


@app.get("/api/monitoring/network")
async def network(request: Request):
    require_admin(request)
    counters = psutil.net_io_counters(pernic=True)
    interfaces = [{"interface": name, "bytes_sent": value.bytes_sent, "bytes_recv": value.bytes_recv} for name, value in counters.items()]
    endpoints = []
    for name, port in [("Docker application", 8181), ("Jenkins", 8080), ("HTTP", 80), ("HTTPS", 443)]:
        start = time.perf_counter()
        status = "Unavailable"
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                status = "Open"
                elapsed = round((time.perf_counter() - start) * 1000, 1)
        except OSError:
            elapsed = None
        endpoints.append({"name": name, "port": port, "status": status, "response_ms": elapsed})
    conns = psutil.net_connections(kind="inet")
    return {
        "timestamp": now_iso(),
        "interfaces": interfaces,
        "public_ip": imds().get("public_ip", "Unavailable"),
        "private_ip": imds().get("private_ip", "Unavailable"),
        "listening_ports": sorted({c.laddr.port for c in conns if c.status == psutil.CONN_LISTEN}),
        "active_connections": sum(1 for c in conns if c.status == psutil.CONN_ESTABLISHED),
        "endpoints": endpoints,
    }


@app.get("/api/monitoring/ssl")
async def ssl(request: Request):
    require_admin(request)
    if not SSL_CERT_PATH or not Path(SSL_CERT_PATH).exists():
        return {"timestamp": now_iso(), "status": "Unavailable", "reason": "Configured certificate not found"}
    r = subprocess.run(["openssl", "x509", "-in", SSL_CERT_PATH, "-noout", "-issuer", "-subject", "-dates"], capture_output=True, text=True)
    lines = dict(line.split("=", 1) for line in r.stdout.splitlines() if "=" in line)
    if r.returncode != 0:
        return {"timestamp": now_iso(), "status": "Unavailable", "reason": "Unable to inspect certificate"}
    r2 = subprocess.run(["openssl", "x509", "-in", SSL_CERT_PATH, "-noout", "-checkend", "0"], capture_output=True, text=True)
    valid = r2.returncode == 0
    return {
        "timestamp": now_iso(),
        "status": "Valid" if valid else "Expired",
        "issuer": lines.get("issuer", "Unavailable"),
        "subject": lines.get("subject", "Unavailable"),
        "not_before": lines.get("notBefore", "Unavailable"),
        "not_after": lines.get("notAfter", "Unavailable"),
        "https_available": ssl_https_available(),
    }


def ssl_https_available() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 443), timeout=1):
            return True
    except OSError:
        return False


@app.get("/api/monitoring/alerts")
async def alerts(request: Request):
    require_admin(request)
    result = []
    cpu_value = psutil.cpu_percent(interval=0.2)
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    swap = psutil.swap_memory()
    if cpu_value > 85:
        result.append({"severity": "critical", "title": "High CPU utilization", "value": f"{cpu_value:.1f}%", "threshold": ">85%", "timestamp": now_iso(), "reason": "CPU saturation", "steps": ["Review top CPU processes", "Scale or optimize the workload"]})
    elif cpu_value >= 70:
        result.append({"severity": "warning", "title": "Elevated CPU utilization", "value": f"{cpu_value:.1f}%", "threshold": ">=70%", "timestamp": now_iso(), "reason": "CPU usage is elevated", "steps": ["Monitor process activity"]})
    if mem.percent >= 85:
        result.append({"severity": "critical", "title": "High memory consumption", "value": f"{mem.percent:.1f}%", "threshold": ">=85%", "timestamp": now_iso(), "reason": "Memory pressure", "steps": ["Review memory-heavy processes", "Consider increasing RAM"]})
    if disk.percent > 90:
        result.append({"severity": "critical", "title": "Critical disk utilization", "value": f"{disk.percent:.1f}%", "threshold": ">90%", "timestamp": now_iso(), "reason": "Root filesystem nearly full", "steps": ["Remove old logs and build artifacts", "Expand the EBS volume"]})
    elif disk.percent > 80:
        result.append({"severity": "warning", "title": "Low disk space", "value": f"{disk.percent:.1f}%", "threshold": ">80%", "timestamp": now_iso(), "reason": "Root filesystem usage is high", "steps": ["Review /var and Jenkins storage"]})
    if swap.total == 0:
        result.append({"severity": "warning", "title": "Swap memory unavailable", "value": "0 bytes", "threshold": ">0 bytes", "timestamp": now_iso(), "reason": "No swap is configured", "steps": ["Do not enable swap on high-I/O systems without sizing it carefully"]})
    return {"timestamp": now_iso(), "alerts": result}


@app.get("/api/monitoring/history")
async def history(request: Request):
    require_admin(request)
    cpu_value = psutil.cpu_percent(interval=0.2)
    mem = psutil.virtual_memory().percent
    disk = psutil.disk_usage("/").percent
    with sqlite3.connect(DB_PATH) as db:
        db.execute("INSERT INTO metrics(captured_at,cpu,memory,disk) VALUES (?,?,?,?)", (now_iso(), cpu_value, mem, disk))
        db.execute("DELETE FROM metrics WHERE rowid NOT IN (SELECT rowid FROM metrics ORDER BY id DESC LIMIT 1008)")
        rows = db.execute("SELECT captured_at,cpu,memory,disk FROM metrics ORDER BY id DESC LIMIT 100").fetchall()
    return {"timestamp": now_iso(), "history": [{"timestamp": r[0], "cpu": r[1], "memory": r[2], "disk": r[3]} for r in reversed(rows)]}


@app.get("/api/monitoring/overview")
async def overview(request: Request):
    require_admin(request)
    cpu_value = psutil.cpu_percent(interval=0.2)
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    return {
        "timestamp": now_iso(),
        "hostname": socket.gethostname(),
        "cpu": cpu_value,
        "memory": mem.percent,
        "disk": disk.percent,
        "uptime_seconds": int(time.time() - psutil.boot_time()),
    }
