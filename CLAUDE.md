# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

`zgx-status` is a single-file Python login status tool for the NVIDIA DGX Spark (GB10). It prints a hardware and AI-service overview to the terminal on every interactive login. No dependencies beyond the Python standard library.

## Running and testing

```bash
# Run directly (no install needed)
python3 zgx-status.py

# Install system-wide (runs on every login for all users)
./install.sh

# Uninstall
sudo rm /usr/local/bin/zgx-status /etc/profile.d/zgx-status.sh
```

There is no test suite. Validate changes by running the script directly and eyeballing the output. Test with a non-TTY to verify colour-stripping: `python3 zgx-status.py | cat`.

## Architecture

Everything lives in `zgx-status.py`. The flow is:

1. **Helpers** — `run()` wraps subprocess calls, `port_open()` checks TCP ports, `find_binary()` searches PATH + known locations (e.g. `~/.lmstudio/bin`), `bar()` renders coloured block progress bars.
2. **Data collectors** — one function per subsystem: `get_memory()`, `get_cpu_temp()`, `get_gpu_stats()`, `get_gpu_processes()`, `get_lms_status()`, `get_ollama_status()`, `get_vllm_status()`. Each returns a dict or `None`/empty on failure.
3. **`render()`** — calls all collectors, then prints sections: header, HARDWARE, UNIFIED MEMORY, AI SERVICES, GPU PROCESSES, footer with hints.

Colour output is guarded by `sys.stdout.isatty()`; piping produces plain text automatically.

## Key design constraints

- **No external dependencies** — stdlib only. Do not add `pip` packages.
- **Fail silently** — every data collector must degrade gracefully; a missing binary or unreadable sysfs path should produce `None`/empty, never an exception that aborts `render()`.
- **Short timeout** — `run()` defaults to 3 s. Keep subprocess calls fast; login shells are impatient.
- **AI service detection order**: LM Studio (port 1234, `lms` binary), Ollama (port 11434, `ollama` binary), vLLM/TGI/Triton (docker/podman containers or ports 8000/8080/8888).
