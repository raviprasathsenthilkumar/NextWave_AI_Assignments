#!/usr/bin/env python3
"""Local hardware Q&A assistant: read-only tools + a local Ollama model."""
import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request

MODEL = os.environ.get("HWQA_MODEL", "qwen2.5:3b")
URL = "http://127.0.0.1:11434/api/chat"  # local only: no data leaves the machine

# The only commands that can ever run. The model picks a tool, never a command.
ALLOWED = {
    "lscpu": ["lscpu", "-J"],
    "lsblk": ["lsblk", "-J", "-b", "-d", "-o", "NAME,TYPE,SIZE,ROTA,TRAN,MODEL"],
    "lspci": ["lspci", "-mm"],
    "nvidia": ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
    "dmidecode": ["sudo", "-n", "dmidecode", "-t", "16", "-t", "17"],
}


def run(key):
    """Run one allow-listed command. Returns (output, error)."""
    argv = ALLOWED[key]
    if not shutil.which(argv[0]):
        return None, f"{argv[0]} is not installed"
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=10,
                           env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, str(e)
    if p.returncode != 0:
        return None, p.stderr.strip() or f"{key} failed"
    return p.stdout, None


def read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


def virtual_note():
    if "microsoft" in read("/proc/version").lower():
        return ("Running inside WSL, a virtual machine. These values describe the VM, "
                "not necessarily the physical laptop.")
    return None


def gib(n):
    return round(n / 1024**3, 1)


def cpu_info():
    out, err = run("lscpu")
    if err:
        return {"error": err}

    fields = {}

    def walk(items):
        for i in items:
            fields[i["field"].rstrip(":")] = i.get("data")
            walk(i.get("children", []))

    walk(json.loads(out)["lscpu"])
    keys = ["Model name", "Architecture", "CPU(s)", "Core(s) per socket",
            "Thread(s) per core", "Socket(s)"]
    return {k: fields[k] for k in keys if k in fields}


def parse_dmidecode(text):
    slots, max_gb, count = [], None, None

    def to_gb(value):
        parts = value.split()
        if len(parts) != 2 or not parts[0].isdigit():
            return None
        factor = {"MB": 1 / 1024, "GB": 1, "TB": 1024}.get(parts[1])
        return int(parts[0]) * factor if factor else None

    for block in text.split("\n\n"):
        lines = [l.strip() for l in block.splitlines()]
        f = dict(l.split(": ", 1) for l in lines if ": " in l)
        if "Physical Memory Array" in lines and f.get("Use") == "System Memory":
            max_gb = to_gb(f.get("Maximum Capacity", ""))
            n = f.get("Number Of Devices", "")
            count = int(n) if n.isdigit() else None
        elif "Memory Device" in lines:
            slots.append({"size_gb": to_gb(f.get("Size", "")), "type": f.get("Type")})

    used = [s for s in slots if s["size_gb"]]
    installed = sum(s["size_gb"] for s in used)
    total = count or len(slots) or None
    return {
        "installed_gb": installed or None,
        "slots_total": total,
        "slots_used": len(used),
        "slots_free": total - len(used) if total else None,
        "board_max_gb": max_gb,
        "max_additional_gb": max_gb - installed if max_gb and installed else None,
        "modules": used,
        "caveat": "Firmware-reported values. Some slots may be soldered; check the manual.",
    }


def memory_info():
    result = {}
    for line in read("/proc/meminfo").splitlines():
        key, _, value = line.partition(":")
        if key in ("MemTotal", "MemAvailable"):
            name = "usable_total_gib" if key == "MemTotal" else "available_gib"
            result[name] = gib(int(value.split()[0]) * 1024)
    if virtual_note():
        result["slots"] = "unknown: cannot tell whether RAM can be added, because WSL hides slot data"
        return result
    out, err = run("dmidecode")
    if not shutil.which("dmidecode"):
        result["slots"] = "unknown: dmidecode is not installed"
    elif err:
        result["slots"] = (f"unknown: needs root ({err}). Run 'sudo -v' in this "
                           "terminal, then ask again.")
    else:
        result.update(parse_dmidecode(out))
    return result


def storage_info():
    out, err = run("lsblk")
    if err:
        return {"error": err}
    disks = []
    for d in json.loads(out)["blockdevices"]:
        if d.get("type") != "disk":
            continue
        tran = d.get("tran")
        if virtual_note():
            kind = "virtual disk: physical type unknown"
        elif tran == "nvme" or d["name"].startswith("nvme"):
            kind = "NVMe SSD"
        elif tran == "usb":
            kind = "USB drive"
        elif d.get("rota") in (True, "1"):
            kind = "spinning hard disk"
        else:
            kind = "non-NVMe solid-state drive"
        disks.append({"name": d["name"], "size_gib": gib(int(d["size"])),
                      "model": d.get("model"), "kind": kind})
    return {"disks": disks}


def gpu_info():
    result, errors = {}, []
    out, err = run("nvidia")
    if err:
        errors.append(err)
    else:
        result["nvidia"] = out.strip().splitlines()
    out, err = run("lspci")
    if err:
        errors.append(err)
    else:
        result["display_devices"] = [
            l for l in out.splitlines()
            if any(k in l for k in ("VGA compatible", "3D controller", "Display controller"))]
    if not any(result.values()):
        result = {"gpu": "unknown: could not detect", "errors": errors}
    return result


TOOLS = {
    "cpu_info": (cpu_info, "Processor model, cores and threads"),
    "memory_info": (memory_info, "RAM size, slots, and whether more RAM can be added"),
    "storage_info": (storage_info, "Disks, sizes, and SSD/NVMe/HDD type"),
    "gpu_info": (gpu_info, "Graphics card (GPU)"),
}

SCHEMAS = [{"type": "function", "function": {
    "name": name, "description": desc,
    "parameters": {"type": "object", "properties": {}}}}
    for name, (_, desc) in TOOLS.items()]

SYSTEM = """You answer questions about this computer's hardware.
Always call a tool to get facts. Use only values found in tool results.
Never guess or use general knowledge to fill in specs.
If a value is missing or unknown, say you don't know and why. Unknown never means no.
If a tool result has a warning, mention it. Answer in 1 to 3 plain sentences, with no "Reason:" label."""


def call_tool(name):
    if name not in TOOLS:
        return {"error": f"unknown tool {name}"}
    try:
        result = TOOLS[name][0]()
    except (KeyError, ValueError) as e:
        return {"error": f"could not parse output: {e}"}
    if virtual_note():
        if "nvidia" not in result: result["warning"] = virtual_note()
    return result


def chat(messages):
    body = json.dumps({"model": MODEL, "messages": messages, "tools": SCHEMAS,
                       "stream": False, "options": {"temperature": 0}}).encode()
    req = urllib.request.Request(URL, body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.load(r)["message"]


def answer(messages):
    for _ in range(5):
        reply = chat(messages)
        messages.append(reply)
        calls = reply.get("tool_calls")
        if not calls:
            return reply.get("content", "").strip()
        for c in calls:
            name = c["function"]["name"]
            print(f"  [tool: {name}]")
            messages.append({"role": "tool", "tool_name": name,
                             "content": json.dumps(call_tool(name))})
    return "I don't know: too many tool calls."


def guard(question, reply):
    """Small models can turn 'unknown' into 'no', so code answers that case."""
    q = question.lower()
    asks_upgrade = (re.search(r"\b(ram|memory)\b", q)
                    and re.search(r"\b(add|upgrade|more|expand|slots?|max(imum)?)\b", q))
    if asks_upgrade:
        slots = memory_info().get("slots", "")
        if isinstance(slots, str) and slots.startswith("unknown"):
            return "I don't know whether you can add more RAM: I " + slots[9:]
    return reply


def main():
    print(f"Hardware assistant ({MODEL}). Type 'exit' to quit.")
    messages = [{"role": "system", "content": SYSTEM}]
    while True:
        try:
            q = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if q.lower() in ("exit", "quit"):
            break
        if not q:
            continue
        messages.append({"role": "user", "content": q})
        try:
            reply = guard(q, answer(messages))
            messages[-1]["content"] = reply
            print("Assistant:", reply)
        except (urllib.error.URLError, TimeoutError) as e:
            print(f"Could not reach Ollama: {e}")


if __name__ == "__main__":
    main()
