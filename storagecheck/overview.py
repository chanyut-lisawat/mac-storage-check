"""ภาพรวมพื้นที่ทั้งดิสก์ (อ่านอย่างเดียว): วัดทั้ง volume ข้อมูลและจัดหมวด

แยกจาก walk.py โดยตั้งใจ: ที่นี่ต้องนับให้ครบ จึงไม่ข้าม SKIP_DIRS โฟลเดอร์ที่ยกเว้น หรือโฟลเดอร์ของแอปเอง
"""

import json
import os
import stat
import threading

from datetime import datetime

from .config import CACHE_DIR
from .platforms import DATA_ROOT, disk_bytes, disk_facts, is_dataless

CACHE_FILE = CACHE_DIR / "overview.json"
CHILDREN_SHOWN = 200
SAVED_DEPTH = 4                  # เก็บขนาดลงดิสก์ถึงชั้นนี้ เปิดแอปใหม่แล้วเจาะได้โดยไม่ต้องเดินซ้ำ
UNREADABLE_SHOWN = 100
DU_COMMAND = f"sudo du -xhd3 {DATA_ROOT} 2>/dev/null | sort -rh | head -30"


def _stat(entry):
    return entry.stat(follow_symlinks=False)


def measure(root, on_progress=None, cancel=None):
    """วัดทุกไฟล์ใต้ root ใน volume เดียวกัน คืน {"total", "sizes": {โฟลเดอร์: ไบต์ข้างใน}, "unreadable"}
    หรือ None ถ้าถูกยกเลิก"""
    device = os.lstat(root).st_dev
    sizes, order, unreadable, seen = {}, [], [], set()
    total, stack = 0, [root]
    while stack:
        if cancel is not None and cancel.is_set():
            return None
        folder = stack.pop()
        order.append(folder)
        sizes[folder] = 0
        try:
            with os.scandir(folder) as it:
                entries = list(it)
        except FileNotFoundError:
            continue
        except OSError:
            unreadable.append(folder)
            continue
        for e in entries:
            try:
                st = _stat(e)
            except FileNotFoundError:
                continue
            except OSError:
                unreadable.append(e.path)
                continue
            if stat.S_ISLNK(st.st_mode):
                continue
            if stat.S_ISDIR(st.st_mode):
                if st.st_dev == device and not is_dataless(st):
                    stack.append(e.path)
                continue
            if st.st_nlink > 1:
                if (st.st_dev, st.st_ino) in seen:
                    continue
                seen.add((st.st_dev, st.st_ino))
            size = disk_bytes(st)
            sizes[folder] += size
            total += size
        if on_progress:
            on_progress(total)
    for folder in reversed(order[1:]):          # ลูกถูกเยี่ยมหลังแม่เสมอ จึงรวมย้อนกลับได้
        sizes[os.path.dirname(folder)] += sizes[folder]
    return {"total": total, "sizes": sizes, "unreadable": unreadable}


def build(facts, measured, root, home):
    """รายงานสำหรับหน้าเว็บ: ทุกแถวรวมกันเท่ากับพื้นที่ที่ใช้ (ยกเว้นเมื่อ exceeded)"""
    sizes = measured["sizes"]
    home_dir = os.path.join(root, home.lstrip(os.sep))
    users_dir = os.path.join(root, "Users")
    home_size = sizes.get(home_dir, 0)
    others = sizes.get(users_dir, 0) - (home_size if home_dir.startswith(users_dir + os.sep) else 0)
    parts = [("home", home_size, home_dir), ("users", others, users_dir)]
    for id, name in (("applications", "Applications"), ("library", "Library"), ("private", "private"), ("opt", "opt")):
        path = os.path.join(root, name)
        parts.append((id, sizes.get(path, 0), path))
    parts.append(("other_data", measured["total"] - sum(size for _, size, _ in parts), root))
    parts.append(("system", facts["system_used"], None))
    rows = [{"id": id, "size": size, "path": path, "name": None} for id, size, path in parts]
    rows += [{"id": "volume", "size": v["size"], "path": None, "name": v["name"]} for v in facts["other_volumes"]]
    rows.append({"id": "overhead", "size": facts["overhead"], "path": None, "name": None})
    rows = [r for r in rows if r["size"] > 0]
    rows.append({"id": "invisible", "size": max(0, facts["data_used"] - measured["total"]),
                 "path": None, "name": None})
    rows.sort(key=lambda r: -r["size"])
    unreadable = measured["unreadable"]
    return {"time": datetime.now().isoformat(timespec="seconds"), "used": facts["used"], "free": facts["free"],
            "important_free": facts["important_free"], "rows": rows,
            "exceeded": measured["total"] > facts["data_used"], "unreadable_count": len(unreadable),
            "unreadable": unreadable[:UNREADABLE_SHOWN], "command": DU_COMMAND}


# ---- งานเบื้องหลัง: มีได้ครั้งละงานเดียว ----

_guard = threading.Lock()
_drill = threading.Event()        # ยกเลิกการเดินของการเจาะครั้งก่อน (มีได้ครั้งละหนึ่ง)


def reset():
    """ล้างสถานะในหน่วยความจำ (ใช้ตอนเริ่มโมดูลและใน test)"""
    global _job
    _job = {"state": "idle", "bytes": 0, "expected": None, "report": None, "sizes": None,
            "cancel": threading.Event()}


reset()


def start():
    global _job
    with _guard:
        if _job["state"] == "running" and not _job["cancel"].is_set():
            return
        # งานใหม่ใช้ dict ใหม่ งานเก่าที่เพิ่งถูกยกเลิกและยังไม่จบจึงเขียนได้แค่ของตัวเอง
        _job = dict(_job, state="running", bytes=0, expected=None, cancel=threading.Event())
        threading.Thread(target=_run, args=(_job, _job["cancel"]), daemon=True).start()


def cancel():
    _job["cancel"].set()


def _run(job, cancelled):
    state = "error"
    try:
        facts = disk_facts()
        if facts is not None:
            job["expected"] = facts["data_used"]
            measured = measure(DATA_ROOT, lambda n: job.update(bytes=n), cancelled)
            if measured is not None:
                job["report"] = build(facts, measured, DATA_ROOT, os.path.expanduser("~"))
                job["sizes"] = measured["sizes"]
                _save(CACHE_FILE, job["report"])
                _save(_sizes_file(), _shallow(measured["sizes"], DATA_ROOT))
            state = "idle"
    finally:
        job["state"] = state


def _sizes_file():
    return CACHE_FILE.with_name("overview_sizes.json")


def _shallow(sizes, root):
    return {k: v for k, v in sizes.items() if k[len(root):].count(os.sep) <= SAVED_DEPTH}


def _save(path, data):
    """บันทึกไม่ได้ก็ยังใช้ผลในหน่วยความจำได้"""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")          # ASCII จึงรับชื่อไฟล์แปลก ๆ ได้
        os.replace(tmp, path)
    except OSError:
        pass


def _read(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _valid(report):
    """ครบทุกช่องที่หน้าเว็บใช้และชนิดถูกต้อง ไฟล์จากรุ่นอื่นหรือเสียหายถือว่ายังไม่เคยวัด"""
    number, text = (int, float), (str, type(None))
    try:
        return (all(isinstance(report[k], str) for k in ("time", "command"))
                and all(isinstance(report[k], number) for k in ("used", "free", "unreadable_count"))
                and isinstance(report["important_free"], number + (type(None),))
                and isinstance(report["exceeded"], bool)
                and all(isinstance(p, str) for p in report["unreadable"])
                and all(isinstance(r["id"], str) and isinstance(r["size"], number)
                        and isinstance(r["path"], text) and isinstance(r["name"], text) for r in report["rows"]))
    except (KeyError, TypeError):
        return False


def _load():
    report = _read(CACHE_FILE)
    return report if _valid(report) else None


def status():
    return {"state": _job["state"], "bytes": _job["bytes"], "expected": _job["expected"],
            "report": _job["report"] or _load()}


def children(path):
    """รายการในโฟลเดอร์หนึ่งบน volume ข้อมูล เรียงจากใหญ่ไปเล็ก อ่านอย่างเดียว

    ยก ValueError ถ้า path อยู่นอก volume ข้อมูล (รวมดิสก์อื่นที่ mount อยู่ข้างใน) หรือเป็นโฟลเดอร์ที่อยู่บน iCloud
    """
    if not isinstance(path, str) or not path:
        raise ValueError(path)
    root, real = os.path.realpath(DATA_ROOT), os.path.realpath(path)
    if (real != root and not real.startswith(root + os.sep)) or not os.path.isdir(real):
        raise ValueError(path)
    device, here = os.lstat(root).st_dev, os.lstat(real)
    if here.st_dev != device or is_dataless(here):
        raise ValueError(path)
    global _drill
    with _guard:
        _drill.set()
        _drill = stop = threading.Event()
    sizes = _job["sizes"]
    if sizes is None:
        saved = _read(_sizes_file())
        sizes = {k: v for k, v in saved.items() if isinstance(v, int)} if isinstance(saved, dict) else {}
    items, unreadable = [], False
    try:
        with os.scandir(real) as it:
            entries = list(it)
    except OSError:
        entries, unreadable = [], True
    for e in entries:
        try:
            st = _stat(e)
            if stat.S_ISLNK(st.st_mode):
                continue
            is_dir = stat.S_ISDIR(st.st_mode)
            locked = False
            if not is_dir:
                size = disk_bytes(st)
            elif st.st_dev != device or is_dataless(st):
                continue
            else:
                locked = not _listable(e.path)
                if e.path in sizes:
                    size = sizes[e.path]
                else:
                    measured = measure(e.path, cancel=stop)
                    if measured is None:
                        raise InterruptedError(path)
                    size = measured["total"]
        except InterruptedError:
            raise
        except OSError:
            continue
        items.append({"name": e.name, "path": e.path, "size": size, "is_dir": is_dir, "unreadable": locked})
    items.sort(key=lambda x: (-x["size"], x["name"]))
    return {"path": real, "parent": None if real == root else os.path.dirname(real),
            "unreadable": unreadable, "items": items[:CHILDREN_SHOWN]}


def _listable(folder):
    try:
        with os.scandir(folder):
            return True
    except OSError:
        return False
