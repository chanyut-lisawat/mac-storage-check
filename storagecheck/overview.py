"""ภาพรวมพื้นที่ทั้งดิสก์ (อ่านอย่างเดียว): วัดทั้ง volume ข้อมูลและจัดหมวด

แยกจาก walk.py โดยตั้งใจ: ที่นี่ต้องนับให้ครบ จึงไม่ข้าม SKIP_DIRS โฟลเดอร์ที่ยกเว้น หรือโฟลเดอร์ของแอปเอง
"""

import os
import stat

from datetime import datetime

from .platforms import DATA_ROOT, disk_bytes, is_dataless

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
