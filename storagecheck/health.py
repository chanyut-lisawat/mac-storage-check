"""ตรวจสุขภาพเครื่อง (อ่านอย่างเดียว): พื้นที่ว่าง เวลาเปิดเครื่อง FileVault Firewall แบตเตอรี่ Login Items อัปเดตระบบ"""

import re
import shutil
import time

from .config import HOME
from .i18n import tr
from .tools import run_cmd

DISK_WARN_PCT = 15
DISK_BAD_PCT = 10
UPTIME_WARN_DAYS = 7
BATTERY_WARN_CAPACITY = 80
BATTERY_WARN_CYCLES = 1000
CMD_TIMEOUT = 10
CPU_TOP_N = 5
CPU_SAMPLE_TIMEOUT = 20
UPDATE_TIMEOUT = 60

ICON = {"ok": "🟢", "warn": "🟡", "bad": "🔴", "unknown": "⚪"}


def _result(id, status, key, hint=None, **vars):
    """status: ok | warn | bad | unknown (อ่านค่าไม่ได้ ไม่ใช่ปัญหา) hint: คีย์คำแนะนำเพิ่มเติม (ถ้ามี)"""
    return {"id": id, "status": status, "key": key, "hint": hint, "vars": vars}


def check_disk():
    u = shutil.disk_usage(HOME)
    pct = u.free / u.total * 100
    status = "bad" if pct < DISK_BAD_PCT else "warn" if pct < DISK_WARN_PCT else "ok"
    result = _result("disk", status, "health.disk.msg", free_gb=round(u.free / 1024**3, 1), pct=round(pct),
                     warn_pct=DISK_WARN_PCT)
    # ไบต์ที่ต้องคืนให้พื้นที่ว่างกลับถึงเส้นเตือน (0 ถ้าถึงแล้ว) หน้าเว็บใช้ตั้งเป้าแผนคืนพื้นที่
    result["reclaim_bytes"] = max(0, -(-(u.total * DISK_WARN_PCT) // 100) - u.free)
    return result


def _boot_time():
    code, out = run_cmd(["/usr/sbin/sysctl", "-n", "kern.boottime"], timeout=CMD_TIMEOUT, stdout_only=True)
    m = re.search(r"sec = (\d+)", out) if code == 0 else None
    return int(m.group(1)) if m else None


def check_uptime():
    boot = _boot_time()
    if boot is None:
        return _result("uptime", "unknown", "health.unknown.msg")
    days = int((time.time() - boot) // 86400)
    return _result("uptime", "warn" if days > UPTIME_WARN_DAYS else "ok", "health.uptime.msg", n=days)


def _on_off(cmd, on_pattern, off_pattern):
    """True/False จากข้อความผลลัพธ์ หรือ None ถ้าอ่านไม่ได้หรือรูปแบบไม่ตรง"""
    code, out = run_cmd(cmd, timeout=CMD_TIMEOUT, stdout_only=True)
    if code != 0:
        return None
    if re.search(on_pattern, out):
        return True
    if re.search(off_pattern, out):
        return False
    return None


def check_filevault():
    on = _on_off(["/usr/bin/fdesetup", "status"], r"FileVault is On", r"FileVault is Off")
    if on is None:
        return _result("filevault", "unknown", "health.unknown.msg")
    return _result("filevault", "ok" if on else "bad", "health.filevault.on" if on else "health.filevault.off")


def check_firewall():
    on = _on_off(["/usr/libexec/ApplicationFirewall/socketfilterfw", "--getglobalstate"],
                 r"enabled|State = [12]", r"disabled|State = 0")
    if on is None:
        return _result("firewall", "unknown", "health.unknown.msg")
    return _result("firewall", "ok" if on else "bad", "health.firewall.on" if on else "health.firewall.off")


def check_battery():
    """None ถ้าเครื่องไม่มีแบตเตอรี่ (เดสก์ท็อป) เพื่อให้ซ่อนรายการนี้"""
    code, out = run_cmd(["/usr/bin/pmset", "-g", "batt"], timeout=CMD_TIMEOUT, stdout_only=True)
    if code != 0:
        return _result("battery", "unknown", "health.unknown.msg")
    if "InternalBattery" not in out:
        return None
    code, prof = run_cmd(["/usr/sbin/system_profiler", "SPPowerDataType"], timeout=CMD_TIMEOUT, stdout_only=True)
    cycles = re.search(r"Cycle Count:\s*(\d+)", prof)
    cap = re.search(r"Maximum Capacity:\s*(\d+)%", prof)
    cond = re.search(r"Condition:\s*(.+)", prof)
    if code != 0 or not (cycles and cap and cond):
        return _result("battery", "unknown", "health.unknown.msg")
    cycles, cap, cond = int(cycles.group(1)), int(cap.group(1)), cond.group(1).strip()
    if cond != "Normal":
        status = "bad"
    elif cap < BATTERY_WARN_CAPACITY or cycles >= BATTERY_WARN_CYCLES:
        status = "warn"
    else:
        status = "ok"
    return _result("battery", status, "health.battery.msg", hint="health.battery.hint",
                   cycles=cycles, capacity=cap, condition=cond)


def check_loginitems():
    code, out = run_cmd(["/usr/bin/osascript", "-e",
                         'tell application "System Events" to get the name of every login item'],
                        timeout=CMD_TIMEOUT, stdout_only=True)
    if code != 0:
        return _result("loginitems", "unknown", "health.unknown.msg")
    names = [n.strip() for n in out.split(",") if n.strip()]
    if not names:
        return _result("loginitems", "ok", "health.loginitems.none")
    return _result("loginitems", "ok", "health.loginitems.msg", hint="health.loginitems.hint",
                   n=len(names), names=", ".join(names))


def check_cpu():
    """โปรเซสที่ใช้ CPU สูงสุดตอนนี้ (ข้อมูลประกอบ ไม่ตัดสินเขียว/เหลือง/แดง) ใช้ตัวอย่างที่สองของ top เพราะตัวแรกเป็นค่าเฉลี่ยตั้งแต่เริ่มโปรเซส"""
    code, out = run_cmd(["/usr/bin/top", "-l", "2", "-s", "1", "-n", "15", "-o", "cpu", "-stats", "pid,command,cpu"],
                        timeout=CPU_SAMPLE_TIMEOUT, stdout_only=True)
    if code != 0:
        return _result("cpu", "unknown", "health.unknown.msg")
    samples = out.split("PID")           # ส่วนสุดท้ายคือตัวอย่างที่สอง
    if len(samples) < 3:
        return _result("cpu", "unknown", "health.unknown.msg")
    # top ตัดชื่อที่ 16 ตัวอักษร จึงดึงชื่อเต็มจาก ps (ถ้าดึงไม่ได้ใช้ชื่อจาก top)
    _, ps_out = run_cmd(["/bin/ps", "-Aco", "pid=,comm="], timeout=CMD_TIMEOUT, stdout_only=True)
    full = dict(m.groups() for m in re.finditer(r"^\s*(\d+)\s+(.+?)\s*$", ps_out, flags=re.M))
    total = {}
    for line in samples[-1].splitlines()[1:]:
        m = re.match(r"\s*(\d+)\s+(.+?)\s+(\d+(?:\.\d+)?)\s*$", line)
        if m and m.group(2) != "top":                    # ไม่นับ top ที่เรารันเอง
            name = full.get(m.group(1), m.group(2))
            count, cpu = total.get(name, (0, 0.0))
            total[name] = (count + 1, cpu + float(m.group(3)))
    if not total:
        return _result("cpu", "unknown", "health.unknown.msg")
    top = sorted(total.items(), key=lambda kv: -kv[1][1])[:CPU_TOP_N]
    names = ", ".join(f"{n}{f' ×{c}' if c > 1 else ''} {round(v)}%" for n, (c, v) in top)
    return _result("cpu", "ok", "health.cpu.msg", hint="health.cpu.hint", names=names)


def check_updates():
    """ตรวจอัปเดตระบบ ช้าและต้องใช้อินเทอร์เน็ต จึงไม่อยู่ใน CHECKS ให้เรียกเมื่อผู้ใช้กดเท่านั้น"""
    code, out = run_cmd(["/usr/sbin/softwareupdate", "-l"], timeout=UPDATE_TIMEOUT)
    if code == -1:
        return _result("updates", "unknown", "health.updates.timeout")
    if "No new software available" in out:
        return _result("updates", "ok", "health.updates.none")
    labels = re.findall(r"^\s*\* Label: (.+)$", out, flags=re.M)
    if code != 0 or not labels:
        return _result("updates", "unknown", "health.unknown.msg")
    return _result("updates", "warn", "health.updates.some", hint="health.updates.hint",
                   n=len(labels), names=", ".join(labels))


CHECKS = [("disk", check_disk), ("uptime", check_uptime), ("filevault", check_filevault), ("firewall", check_firewall),
          ("battery", check_battery), ("loginitems", check_loginitems), ("cpu", check_cpu)]


def run_checks():
    """รันทุกการตรวจ ถ้าการตรวจใดผิดพลาดให้เป็น unknown แทนที่จะล้มทั้งหน้า"""
    results = []
    for id, fn in CHECKS:
        try:
            r = fn()
            if r is not None:
                results.append(r)
        except Exception:
            results.append(_result(id, "unknown", "health.unknown.msg"))
    return results


def render(r):
    """ข้อความหนึ่งบรรทัดของผลการตรวจ ตามภาษาปัจจุบัน"""
    name = tr(f"health.name.{r['id']}")
    line = f"{ICON[r['status']]} {name:12} {tr(r['key'], **r['vars'])}"
    return line + (f"\n{'':16}{tr(r['hint'])}" if r.get("hint") else "")


def mode_health(updates=False):
    """updates=True ตรวจอัปเดตระบบด้วย (ช้าและต้องใช้อินเทอร์เน็ต)"""
    print(tr("health.header"))
    for r in run_checks():
        print(render(r))
    if updates:
        print(tr("health.updates.loading"))
        print(render(check_updates()))
    print("\n" + tr("health.note"))
