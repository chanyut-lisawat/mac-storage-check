"""เครื่องมือนักพัฒนา: Docker, Homebrew, conda, pnpm"""

import os
import re
import shutil
import subprocess
import sys

from .i18n import tr


_SIZE = r"(\d+(?:\.\d+)?)\s*([kKMGT]?i?B|bytes)\b"
_POWER = {"B": 0, "BYTES": 0, "KB": 1, "MB": 2, "GB": 3, "TB": 4}


def _to_bytes(num, unit, base):
    return int(float(num) * base ** _POWER[unit.upper().replace("I", "")])


def _brew_would_free(out):
    """บรรทัด "would free approximately 1.2GB" ของ brew cleanup -n -s (Homebrew ใช้ฐาน 1024)

    ไม่มีอะไรให้ล้าง brew ไม่พิมพ์อะไรเลย จึงเป็น 0 ผลแบบอื่นที่อ่านไม่ออกเป็น None
    """
    if not out.strip():
        return 0
    m = re.search(r"free approximately " + _SIZE, out)
    return _to_bytes(*m.groups(), 1024) if m else None


def _pip_cache_size(out):
    """รวมทุกบรรทัด "... size: 1.5 GB" ของ pip cache info (pip ใช้ฐาน 1000)"""
    sizes = re.findall(r"size:\s*" + _SIZE, out)
    return sum(_to_bytes(n, u, 1000) for n, u in sizes) if sizes else None


# คำสั่งล้าง cache ของเครื่องมือนักพัฒนา (ย้อนกลับไม่ได้ จึงไม่ย้ายไปถังขยะ) ไม่มีคำสั่งใดแตะ Docker volume
# info: คำสั่งแสดงข้อมูลสำหรับ CLI tools, estimate: (คำสั่ง dry-run ของคำสั่งล้างเดียวกัน, ตัวอ่านขนาด) สำหรับแผน
# ไม่มี estimate คือไม่ทราบขนาด เช่น Docker: docker system df นับ build cache ทั้งหมดที่ไม่ได้ใช้
# แต่ builder prune -f ลบเฉพาะส่วนที่ไม่มีอะไรอ้างถึง ตัวเลขจึงสูงเกินจริงและห้ามนับเข้าเป้า
CLEANERS = [
    {"id": "docker_build", "label": "cli.tool.docker_build", "binary": "docker",
     "clean": ["docker", "builder", "prune", "-f"], "info": ["docker", "system", "df"]},
    {"id": "docker_dangling", "label": "cli.tool.docker_dangling", "binary": "docker",
     "clean": ["docker", "image", "prune", "-f"]},
    {"id": "brew_cache", "label": "cli.tool.brew_cache", "binary": "brew",
     "clean": ["brew", "cleanup", "-s"], "info": ["brew", "cleanup", "-n"],
     "estimate": (["brew", "cleanup", "-n", "-s"], _brew_would_free)},
    {"id": "conda", "label": "cli.tool.conda", "binary": "conda", "clean": ["conda", "clean", "--all", "-y"]},
    {"id": "pnpm", "label": "cli.tool.pnpm", "binary": "pnpm", "clean": ["pnpm", "store", "prune"]},
    {"id": "npm", "label": "cli.tool.npm", "binary": "npm", "clean": ["npm", "cache", "clean", "--force"]},
    # ใช้ pip ของระบบโดยตรง เพราะ PATH อาจชี้ไปที่ venv ของโปรเจกต์
    {"id": "pip", "label": "cli.tool.pip", "binary": "/opt/homebrew/bin/pip3",
     "clean": ["pip3", "cache", "purge"], "info": ["pip3", "cache", "info"],
     "estimate": (["pip3", "cache", "info"], _pip_cache_size)},
]


EXTRA_BIN_DIRS = ["/opt/homebrew/bin", "/usr/local/bin", "/opt/anaconda3/bin"]


def find_binary(name):
    """หาคำสั่งจาก PATH ก่อน แล้วค่อยดูตำแหน่งติดตั้งทั่วไป"""
    found = shutil.which(name)
    if found:
        return found
    for d in EXTRA_BIN_DIRS:
        p = os.path.join(d, name)
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


BREW_UPGRADE_TIMEOUT = 30 * 60
TOOL_INFO_TIMEOUT = 30            # คำสั่งแสดงข้อมูล เช่น docker info, docker system df
TOOL_CLEAN_TIMEOUT = 5 * 60       # คำสั่งเคลียร์ cache ไม่ให้ค้างจนล็อกเว็บเซิร์ฟเวอร์


def run_cmd(cmd, timeout=None, stdout_only=False):
    """รันคำสั่งโดยไม่รับ stdin เพื่อให้คำสั่งที่ขอรหัสผ่านล้มเหลวทันที (ไม่ค้าง)"""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=timeout)
    except subprocess.TimeoutExpired:
        return -1, tr("cli.tool_timeout", n=timeout)
    if stdout_only:
        return r.returncode, r.stdout.strip()
    return r.returncode, (r.stdout + r.stderr).strip()


def _with_exe(exe, cmd):
    return [exe] + cmd[1:]


def _docker_up(exe):
    code, _ = run_cmd([exe, "info"], timeout=TOOL_INFO_TIMEOUT)
    return code == 0


def plan_cleaners():
    """คำสั่งล้าง cache ที่ใช้ได้ในเครื่องนี้ สำหรับส่วนแยกในแผน: {id, label, command, bytes}

    bytes มาจากคำสั่งแสดงข้อมูลเท่านั้น ประเมินไม่ได้เป็น None ไม่เรียกคำสั่งล้างใด ๆ
    Docker ที่ไม่ได้เปิดอยู่ไม่แสดง
    """
    out, docker = [], {}
    for t in CLEANERS:
        exe = find_binary(t["binary"])
        if not exe:
            continue
        if t["binary"] == "docker":
            if exe not in docker:
                docker[exe] = _docker_up(exe)
            if not docker[exe]:
                continue
        size = None
        if "estimate" in t:
            cmd, parse = t["estimate"]
            code, text = run_cmd(_with_exe(exe, cmd), timeout=TOOL_INFO_TIMEOUT)
            size = parse(text) if code == 0 else None
        out.append({"id": t["id"], "label": tr(t["label"]),
                    "command": " ".join(_with_exe(exe, t["clean"])), "bytes": size})
    return out


def run_cleaners(ids):
    """รันคำสั่งล้างตาม id ที่ผู้ใช้เลือกเท่านั้น คืน [{id, ok, output}] ตามลำดับที่ขอ (id ซ้ำรันครั้งเดียว)"""
    by_id = {t["id"]: t for t in CLEANERS}
    results = []
    for tid in dict.fromkeys(ids):
        t = by_id.get(tid)
        if t is None:
            results.append({"id": tid, "ok": False, "output": tr("plan.tools.unknown")})
            continue
        exe = find_binary(t["binary"])
        if not exe:
            results.append({"id": tid, "ok": False, "output": tr("cli.tool_not_found", name=t["binary"])})
            continue
        code, text = run_cmd(_with_exe(exe, t["clean"]), timeout=TOOL_CLEAN_TIMEOUT)
        results.append({"id": tid, "ok": code == 0,
                        "output": text[-800:] if text else tr("cli.tool_no_output")})
    return results


def mode_tools(apply):
    for t in CLEANERS:
        label, binary, clean_cmd, info_cmd = t["label"], t["binary"], t["clean"], t.get("info")
        print(f"\n== {tr(label)} ==")
        exe = find_binary(binary)
        if not exe:
            print(tr("cli.tool_not_found", name=binary))
            continue
        clean_cmd = [exe] + clean_cmd[1:]
        if info_cmd:
            info_cmd = [exe] + info_cmd[1:]
        if binary == "docker":
            code, _ = run_cmd([exe, "info"], timeout=TOOL_INFO_TIMEOUT)
            if code:
                print(tr("cli.tool_docker_down"))
                continue
        if info_cmd:
            _, out = run_cmd(info_cmd, timeout=TOOL_INFO_TIMEOUT)
            print(out[:1500])
        if not apply:
            print(tr("cli.tool_will_run", cmd=" ".join(clean_cmd)))
            continue
        code, out = run_cmd(clean_cmd, timeout=TOOL_CLEAN_TIMEOUT)
        print(out[-800:] if out else tr("cli.tool_no_output"))
        print(tr("cli.tool_ok") if code == 0 else tr("cli.tool_failed", code=code))

    ollama = find_binary("ollama")
    if ollama:
        print("\n== ollama ==")
        _, out = run_cmd([ollama, "list"], timeout=TOOL_INFO_TIMEOUT)
        print(out)
        print(tr("cli.tool_ollama"))


# ไฟล์ของ Python ที่กำลังรันโปรแกรมนี้ ถ้าหายหลัง brew upgrade แปลว่าถูกอัปเดตทับ
# โปรแกรมที่เปิดค้างอยู่จะพังเมื่อโหลดส่วนที่ยังไม่เคยใช้ (เช่นตัวถอดรหัส utf-16) จึงต้องเปิดใหม่
RUNNING_PYTHON_FILES = (sys.executable, os.__file__)


def _restart_warning(outdated_names):
    """คำเตือนหลังอัปเดต: ไฟล์ของ Python ที่รันอยู่หายไป (ต้องเปิดใหม่) หรือมี Python ของ Homebrew ถูกอัปเดต (ควรเปิดใหม่)"""
    if not all(os.path.exists(p) for p in RUNNING_PYTHON_FILES):
        return tr("cli.brew_python_replaced")
    if any(n.startswith("python") for n in outdated_names):
        return tr("cli.brew_python_upgraded")
    return ""


def brew_upgrade(apply):
    """คืนข้อความผลและจำนวนแพ็กเกจที่ล้าสมัย ถ้า apply=True จะรัน brew upgrade (ไม่ลบไฟล์ผู้ใช้)"""
    exe = find_binary("brew")
    if not exe:
        return tr("cli.brew_not_found"), 0
    # stdout เท่านั้น เพราะ brew พิมพ์ "==>" ลง stderr ตอนอัปเดตข้อมูลก่อน
    _, out = run_cmd([exe, "outdated"], stdout_only=True)
    count = len(out.splitlines())
    if not count:
        return tr("cli.brew_up_to_date"), 0
    if not apply:
        return f"{out[:3000]}\n{tr('cli.tool_will_run', cmd=f'{exe} upgrade')}", count
    names = [line.split()[0] for line in out.splitlines() if line.strip()]
    code, out = run_cmd([exe, "upgrade"], timeout=BREW_UPGRADE_TIMEOUT)
    text = out[-1500:] if out else tr("cli.tool_no_output")
    status = tr("cli.brew_updated") if code == 0 else tr("cli.brew_failed", code=code)
    warning = _restart_warning(names)
    return (f"⚠ {warning}\n\n" if warning else "") + f"{text}\n{status}", count


def mode_brew_upgrade(apply):
    text, _ = brew_upgrade(apply)
    print(text)
