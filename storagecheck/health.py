"""ตรวจสุขภาพเครื่อง (อ่านอย่างเดียว): พื้นที่ว่าง เวลาเปิดเครื่อง FileVault Firewall"""

import re
import shutil
import time

from datetime import datetime, timezone

from .config import HOME
from .i18n import tr
from .tools import run_cmd

DISK_WARN_PCT = 15
DISK_BAD_PCT = 10
UPTIME_WARN_DAYS = 7
BACKUP_WARN_DAYS = 7
BATTERY_WARN_CAPACITY = 80
BATTERY_WARN_CYCLES = 1000
CMD_TIMEOUT = 10
UPDATE_TIMEOUT = 60

ICON = {"ok": "🟢", "warn": "🟡", "bad": "🔴", "unknown": "⚪"}


def _result(id, status, key, hint=None, **vars):
    """status: ok | warn | bad | unknown (อ่านค่าไม่ได้ ไม่ใช่ปัญหา) hint: คีย์คำแนะนำเพิ่มเติม (ถ้ามี)"""
    return {"id": id, "status": status, "key": key, "hint": hint, "vars": vars}


def check_disk():
    u = shutil.disk_usage(HOME)
    pct = u.free / u.total * 100
    status = "bad" if pct < DISK_BAD_PCT else "warn" if pct < DISK_WARN_PCT else "ok"
    return _result("disk", status, "health.disk.msg", free_gb=round(u.free / 1024**3, 1), pct=round(pct))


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


def check_timemachine():
    code, out = run_cmd(["/usr/bin/tmutil", "destinationinfo"], timeout=CMD_TIMEOUT)
    if "No destinations configured" in out:
        return _result("timemachine", "warn", "health.timemachine.none")
    if code != 0:
        return _result("timemachine", "unknown", "health.unknown.msg")
    # อ่านวันที่ backup จากค่าที่ระบบบันทึกไว้ ไม่ใช้ tmutil latestbackup เพราะมันพยายามเมานต์ปลายทาง
    code, out = run_cmd(["/usr/bin/defaults", "read", "/Library/Preferences/com.apple.TimeMachine"],
                        timeout=CMD_TIMEOUT, stdout_only=True)
    dates = re.findall(r"\"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) \+0000\"", out) if code == 0 else []
    if not dates:
        return _result("timemachine", "unknown", "health.unknown.msg")
    last = datetime.strptime(max(dates), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    days = max(0, (datetime.now(timezone.utc) - last).days)
    return _result("timemachine", "warn" if days > BACKUP_WARN_DAYS else "ok", "health.timemachine.msg", n=days)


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
          ("timemachine", check_timemachine), ("battery", check_battery), ("loginitems", check_loginitems)]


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


def mode_health():
    print(tr("health.header"))
    for r in run_checks():
        print(render(r))
    print("\n" + tr("health.note"))
