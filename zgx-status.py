#!/usr/bin/env python3
"""
zgx-status  —  Login status overview for the NVIDIA DGX Spark (GB10)
Shows hardware temps, unified memory, and AI service states at a glance.
"""

import os
import re
import shutil
import socket
import subprocess
import sys
from datetime import datetime
from pathlib import Path

# ── ANSI colours ────────────────────────────────────────────────────────────
RESET  = "\033[0m"
BOLD   = "\033[1m"
DIM    = "\033[2m"
RED    = "\033[91m"
GREEN  = "\033[92m"
YELLOW = "\033[93m"
BLUE   = "\033[94m"
CYAN   = "\033[96m"
WHITE  = "\033[97m"
GREY   = "\033[90m"

def c(text, *codes):
    if not sys.stdout.isatty():
        return str(text)
    return "".join(codes) + str(text) + RESET


# ── helpers ──────────────────────────────────────────────────────────────────

def run(cmd, timeout=3):
    """Run a command, return stdout or '' on failure."""
    try:
        r = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout,
            env={**os.environ, "TERM": "dumb"}
        )
        return r.stdout.strip()
    except Exception:
        return ""


def port_open(port):
    """Return True if something is listening on localhost:port."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def find_binary(*names):
    """Return the first found binary path, checking PATH and common locations."""
    extra_paths = [
        Path.home() / ".lmstudio/bin",
        Path("/usr/local/bin"),
        Path("/usr/bin"),
        Path("/opt/local/bin"),
    ]
    for name in names:
        found = shutil.which(name)
        if found:
            return found
        for p in extra_paths:
            candidate = p / name
            if candidate.exists():
                return str(candidate)
    return None


def bar(used, total, width=24, filled_char="█", empty_char="░"):
    if total <= 0:
        return empty_char * width
    ratio = min(used / total, 1.0)
    filled = round(ratio * width)
    colour = GREEN if ratio < 0.6 else (YELLOW if ratio < 0.85 else RED)
    return c(filled_char * filled, colour) + c(empty_char * (width - filled), GREY)


def temp_colour(t):
    if t >= 85:
        return c(f"{t:.0f}°C", RED, BOLD)
    if t >= 70:
        return c(f"{t:.0f}°C", YELLOW)
    return c(f"{t:.0f}°C", GREEN)


def section(title):
    width = 66
    line = c("─" * width, DIM)
    print(f"\n  {c(title, BOLD, CYAN)}")
    print(f"  {line}")


# ── data collection ──────────────────────────────────────────────────────────

def get_uptime():
    try:
        with open("/proc/uptime") as f:
            secs = float(f.read().split()[0])
        d, r = divmod(int(secs), 86400)
        h, r = divmod(r, 3600)
        m    = r // 60
        parts = []
        if d: parts.append(f"{d}d")
        if h: parts.append(f"{h}h")
        parts.append(f"{m}m")
        return "up " + " ".join(parts)
    except Exception:
        return ""


def get_cpu_temp():
    """Max acpitz thermal zone temperature in °C."""
    temps = []
    for i in range(20):
        zone = Path(f"/sys/class/thermal/thermal_zone{i}")
        if not zone.exists():
            break
        try:
            zone_type = (zone / "type").read_text().strip().lower()
            if "acpi" in zone_type or "soc" in zone_type or "cpu" in zone_type:
                t = int((zone / "temp").read_text().strip()) / 1000
                temps.append(t)
        except Exception:
            pass
    return max(temps) if temps else None


def get_gpu_stats():
    """Query nvidia-smi for GPU name, temp, utilisation, power, processes."""
    raw = run([
        "nvidia-smi",
        "--query-gpu=name,temperature.gpu,utilization.gpu,power.draw,power.limit",
        "--format=csv,noheader,nounits"
    ])
    if not raw:
        return None

    parts = [p.strip() for p in raw.split(",")]
    def sf(v, d=0.0):
        try:
            return float(v)
        except (ValueError, TypeError):
            return d

    result = {
        "name":      parts[0] if parts else "Unknown",
        "temp":      sf(parts[1]) if len(parts) > 1 else 0,
        "util":      sf(parts[2]) if len(parts) > 2 else 0,
        "power":     sf(parts[3]) if len(parts) > 3 else 0,
        "power_cap": sf(parts[4]) if len(parts) > 4 else 0,
        "processes": [],
    }

    # GPU processes
    procs_raw = run([
        "nvidia-smi",
        "--query-compute-apps=pid,used_memory,name",
        "--format=csv,noheader,nounits"
    ])
    # Also get graphics apps
    g_raw = run([
        "nvidia-smi",
        "--query-accounted-apps=pid,gpu_util,mem_util",
        "--format=csv,noheader,nounits"
    ])
    # Use the human-readable process list instead
    procs_text = run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"])

    # Parse the standard nvidia-smi table for processes (simpler approach)
    smi_full = run(["nvidia-smi"])
    procs = []
    in_procs = False
    for line in smi_full.splitlines():
        if "Processes:" in line:
            in_procs = True
            continue
        if in_procs and re.search(r"\|\s+\d+\s+N/A", line):
            # Extract PID and process name
            m = re.search(r"\|\s+0\s+N/A\s+N/A\s+(\d+)\s+\w+\s+(\S+)\s+(\S+)\s+\|", line)
            if m:
                pid  = m.group(1)
                ptype = m.group(2)
                name = Path(m.group(3)).name
                mem  = m.group(4) if len(m.groups()) > 3 else "?"
                procs.append({"pid": pid, "name": name, "mem": mem})
    result["processes"] = procs
    return result


def get_memory():
    """Read unified memory from /proc/meminfo (bytes)."""
    info = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                parts = v.strip().split()
                val = int(parts[0]) * (1024 if len(parts) > 1 and parts[1] == "kB" else 1)
                info[k.strip()] = val
    except Exception:
        return None

    total = info.get("MemTotal", 0)
    free  = info.get("MemFree", 0)
    bufs  = info.get("Buffers", 0)
    cache = info.get("Cached", 0)
    used  = total - free - bufs - cache
    if used < 0:
        used = total - free
    return {"total": total, "used": used, "pct": (used / total * 100) if total else 0}


def fmt_gb(b):
    return f"{b / 1024**3:.1f}"


# ── LM Studio ────────────────────────────────────────────────────────────────

def get_lms_status():
    lms = find_binary("lms")
    server_up  = port_open(1234)

    status_text = run([lms, "status"]) if lms else ""
    server_running = "ON" in status_text.upper() if status_text else server_up

    # Count available models
    model_count = 0
    loaded_model = None
    if lms:
        ls_out = run([lms, "ls"])
        # Count non-header, non-empty lines that look like model entries
        for line in ls_out.splitlines():
            line = line.strip()
            if line and not line.startswith("You have") and not line.startswith("LLM") \
                    and not line.startswith("EMBED") and not line.startswith("─"):
                # Lines with size info are model entries
                if re.search(r"\d+\.\d+ (GB|MB)", line):
                    model_count += 1

        ps_out = run([lms, "ps"])
        for line in ps_out.splitlines():
            if re.search(r"\S+.*\d+ (GB|MB)", line):
                loaded_model = line.split()[0]
                break

    # Check if LM Studio app process is running
    app_running = bool(run(["pgrep", "-f", "lm.studio|LM.Studio|lm-studio"]))

    return {
        "server": server_running,
        "port":   1234,
        "models": model_count,
        "loaded": loaded_model,
        "app":    app_running,
        "found":  lms is not None,
    }


# ── Ollama ───────────────────────────────────────────────────────────────────

def get_ollama_status():
    ollama = find_binary("ollama")
    running = port_open(11434)

    loaded_models = []
    all_models    = []

    if running and ollama:
        ps_out = run([ollama, "ps"])
        for line in ps_out.splitlines():
            if re.match(r"\S+\s+\w+\s+\d+", line):   # name / id / size
                loaded_models.append(line.split()[0])

        list_out = run([ollama, "list"])
        for line in list_out.splitlines():
            if re.search(r"\d+ (GB|MB|KB)", line):
                all_models.append(line.split()[0])

    return {
        "running":  running,
        "port":     11434,
        "loaded":   loaded_models,
        "models":   all_models,
        "found":    ollama is not None,
    }


# ── vLLM (docker) ────────────────────────────────────────────────────────────

def get_vllm_status():
    docker = find_binary("docker", "podman")
    if not docker:
        return {"running": [], "stopped": [], "found": False}

    # Running containers
    r_out = run([docker, "ps", "--format", "{{.Names}}\t{{.Image}}\t{{.Ports}}"])
    running = []
    for line in r_out.splitlines():
        if re.search(r"vllm|llm|tgi|triton", line, re.I):
            parts = line.split("\t")
            running.append({"name": parts[0], "image": parts[1] if len(parts) > 1 else "",
                             "ports": parts[2] if len(parts) > 2 else ""})

    # Also check common vLLM ports if nothing found by name
    vllm_ports = [8000, 8080, 8888]
    port_hits = [p for p in vllm_ports if port_open(p)]
    if port_hits and not running:
        running.append({"name": f"(port {port_hits[0]})", "image": "unknown", "ports": str(port_hits[0])})

    # Stopped / created containers
    a_out = run([docker, "ps", "-a", "--format", "{{.Names}}\t{{.Image}}\t{{.Status}}"])
    stopped = []
    for line in a_out.splitlines():
        if re.search(r"vllm|llm|tgi|triton", line, re.I):
            parts = line.split("\t")
            status = parts[2] if len(parts) > 2 else ""
            if not any(r["name"] == parts[0] for r in running):
                stopped.append({"name": parts[0], "image": parts[1] if len(parts) > 1 else "",
                                 "status": status})

    return {"running": running, "stopped": stopped, "found": True}


# ── Open WebUI ───────────────────────────────────────────────────────────────

def get_open_webui_status():
    docker = find_binary("docker", "podman")
    container_name = None
    port = None
    running = False

    if docker:
        r_out = run([docker, "ps", "--format", "{{.Names}}\t{{.Image}}\t{{.Ports}}"])
        for line in r_out.splitlines():
            if re.search(r"open.?webui", line, re.I):
                parts = line.split("\t")
                container_name = parts[0]
                # Extract host port from port mapping like "0.0.0.0:3000->8080/tcp"
                ports_s = parts[2] if len(parts) > 2 else ""
                m = re.search(r":(\d+)->\d+", ports_s)
                port = int(m.group(1)) if m else 3000
                running = True
                break

        if not running:
            # Check stopped containers
            a_out = run([docker, "ps", "-a", "--format", "{{.Names}}\t{{.Image}}\t{{.Status}}"])
            for line in a_out.splitlines():
                if re.search(r"open.?webui", line, re.I):
                    parts = line.split("\t")
                    container_name = parts[0]
                    break

    # Port fallback: Open WebUI default host port is 3000
    if not running:
        check_port = port or 3000
        if port_open(check_port):
            running = True
            port = check_port

    return {
        "running":   running,
        "port":      port or 3000,
        "container": container_name,
        "found":     docker is not None,
    }


# ── GPU process list ─────────────────────────────────────────────────────────

def get_gpu_processes():
    """Return list of (name, mem_str) from nvidia-smi process table."""
    procs = []
    smi_out = run(["nvidia-smi"])
    in_section = False
    for line in smi_out.splitlines():
        if "| Processes:" in line or "Processes:" in line:
            in_section = True
            continue
        if in_section:
            # Pattern: |    0   N/A  N/A   <PID>   <Type>   <Process Name>   <Mem> |
            m = re.search(
                r"\|\s+\d+\s+N/A\s+N/A\s+\d+\s+\w+\s+(\S+)\s+(\d+)MiB\s+\|",
                line
            )
            if m:
                name = Path(m.group(1)).name
                mem  = int(m.group(2))
                procs.append((name, mem))
            elif re.match(r"\s*\+[-=]+\+", line) and in_section and procs:
                break
    return procs


# ── render ───────────────────────────────────────────────────────────────────

def status_badge(ok, true_label="RUNNING", false_label="STOPPED"):
    if ok:
        return c(f" {true_label} ", GREEN, BOLD)
    return c(f" {false_label} ", RED)


def render():
    # Collect everything (runs in parallel-ish via fast syscalls)
    mem   = get_memory()
    cpu_t = get_cpu_temp()
    gpu   = get_gpu_stats()
    lms   = get_lms_status()
    ollama = get_ollama_status()
    vllm  = get_vllm_status()
    owui  = get_open_webui_status()
    procs = get_gpu_processes()

    hostname = socket.gethostname()
    now      = datetime.now().strftime("%a %b %d  %H:%M")
    uptime   = get_uptime()
    user     = os.environ.get("USER", os.environ.get("LOGNAME", "?"))

    # ── header ────────────────────────────────────────────────────────────
    title_plain = f"  DGX Spark  ·  {hostname}  ·  {uptime}  ·  {now}  ·  {user}"
    width = max(68, len(title_plain) + 2)
    print()
    print(c("╔" + "═" * width + "╗", CYAN))
    print(c("║", CYAN) + c(title_plain.ljust(width), BOLD, WHITE) + c("║", CYAN))
    print(c("╚" + "═" * width + "╝", CYAN))

    # ── hardware ──────────────────────────────────────────────────────────
    section("HARDWARE")

    gpu_name = gpu["name"] if gpu else "N/A"
    gpu_temp = temp_colour(gpu["temp"]) if gpu else c("N/A", GREY)
    gpu_util = gpu["util"] if gpu else 0
    util_col = GREEN if gpu_util < 50 else (YELLOW if gpu_util < 85 else RED)
    gpu_util_s = c(f"{gpu_util:.0f}%", util_col)

    if gpu and gpu["power"] > 0:
        pwr = f"  {c('Pwr:', DIM)} {gpu['power']:.0f}W"
        if gpu["power_cap"] > 0:
            pwr += f"/{gpu['power_cap']:.0f}W"
    else:
        pwr = ""

    print(f"  {c('GPU', BOLD)}  {c(gpu_name, WHITE):<30}  "
          f"{c('Temp:', DIM)} {gpu_temp}  "
          f"{c('Util:', DIM)} {gpu_util_s}{pwr}")

    cpu_t_s = temp_colour(cpu_t) if cpu_t is not None else c("N/A", GREY)
    print(f"  {c('CPU', BOLD)}  {c('Grace ARM  (20 cores)', WHITE):<30}  "
          f"{c('Temp:', DIM)} {cpu_t_s}")

    # ── unified memory ────────────────────────────────────────────────────
    section("UNIFIED MEMORY  (CPU + GPU shared pool)")

    if mem:
        used_gb  = float(fmt_gb(mem["used"]))
        total_gb = float(fmt_gb(mem["total"]))
        pct      = mem["pct"]
        pct_col  = GREEN if pct < 60 else (YELLOW if pct < 85 else RED)
        b = bar(mem["used"], mem["total"], width=30)
        print(f"  {b}  "
              f"{c(fmt_gb(mem['used']), BOLD)} / {fmt_gb(mem['total'])} GB  "
              f"{c(f'({pct:.0f}%)', pct_col)}")
    else:
        print(f"  {c('unavailable', GREY)}")

    # ── AI services ───────────────────────────────────────────────────────
    section("AI SERVICES")

    # LM Studio
    if lms["found"]:
        badge   = status_badge(lms["server"], "SERVER ON", "SERVER OFF")
        details = []
        if lms["loaded"]:
            details.append(f"loaded: {c(lms['loaded'], CYAN)}")
        elif lms["app"]:
            details.append(c("app running", GREY))
        if lms["models"]:
            details.append(f"{lms['models']} model{'s' if lms['models'] != 1 else ''} on disk")
        details_s = "  " + "  ·  ".join(details) if details else ""
        print(f"  {c('LM Studio', BOLD)}  [{badge}]  "
              f"{c(':1234', DIM)}{details_s}")
    else:
        print(f"  {c('LM Studio', BOLD)}  {c('lms not found in PATH', GREY)}")

    # Ollama
    if ollama["found"] or ollama["running"]:
        badge = status_badge(ollama["running"])
        if ollama["loaded"]:
            models_s = "  loaded: " + c(", ".join(ollama["loaded"]), CYAN)
        elif ollama["running"]:
            models_s = c("  no models loaded", GREY)
        else:
            models_s = ""
        disk_s = f"  ·  {len(ollama['models'])} on disk" if ollama["models"] else ""
        print(f"  {c('Ollama', BOLD)}       [{badge}]  "
              f"{c(':11434', DIM)}{models_s}{c(disk_s, GREY)}")
    else:
        print(f"  {c('Ollama', BOLD)}       {c('not found / not running', GREY)}")

    # vLLM
    if vllm["found"]:
        if vllm["running"]:
            badge = status_badge(True)
            r_list = ", ".join(
                f"{r['name']} ({r['ports']})" for r in vllm["running"]
            )
            print(f"  {c('vLLM', BOLD)}         [{badge}]  {c(r_list, CYAN)}")
        else:
            badge = status_badge(False)
            stopped_s = ""
            if vllm["stopped"]:
                stopped_s = (f"  {c(str(len(vllm['stopped'])), GREY)} container"
                             f"{'s' if len(vllm['stopped']) != 1 else ''} stopped/created")
            print(f"  {c('vLLM', BOLD)}         [{badge}]{stopped_s}")
    else:
        print(f"  {c('vLLM', BOLD)}         {c('docker/podman not found', GREY)}")

    # Open WebUI
    if owui["found"] or owui["running"]:
        badge = status_badge(owui["running"])
        port_s = c(f":{owui['port']}", DIM)
        cname_s = f"  {c(owui['container'], CYAN)}" if owui["container"] else ""
        print(f"  {c('Open WebUI', BOLD)}   [{badge}]  {port_s}{cname_s}")
    else:
        print(f"  {c('Open WebUI', BOLD)}   {c('docker/podman not found', GREY)}")

    # ── GPU processes ─────────────────────────────────────────────────────
    if procs:
        section("GPU PROCESSES")
        cols = []
        for name, mem_mib in sorted(procs, key=lambda x: -x[1]):
            cols.append(f"{c(name, WHITE)} {c(f'({mem_mib} MiB)', GREY)}")
        # Wrap into lines of ~3
        for i in range(0, len(cols), 3):
            chunk = cols[i:i+3]
            print("  " + "   ".join(chunk))

    # ── footer ────────────────────────────────────────────────────────────
    print()
    print(c("  " + "─" * 68, DIM))
    hints = []
    if lms["found"] and not lms["server"]:
        hints.append(f"start LM Studio server: {c('lms server start', CYAN)}")
    if not ollama["running"]:
        hints.append(f"start ollama: {c('ollama serve', CYAN)}")
    if hints:
        print(f"  {c('Hints:', DIM)}  " + "   ·   ".join(hints))
    print(c("  Run 'dgxtop' for live monitoring.", DIM))
    print()


if __name__ == "__main__":
    render()
