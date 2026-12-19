"""แผนคืนพื้นที่: รวบรวมรายการจากผลสแกนล่าสุด แล้วเลือกจากเสี่ยงน้อยไปมากจนครบเป้า

โมดูลนี้ไม่ย้ายอะไร: ผู้ที่ย้ายจริงคือ /api/plan_apply และ CLI plan (plan_cli.py) ซึ่งใช้ vet ตรวจซ้ำก่อน
"""

import os

from datetime import datetime, timedelta

from .safety import forbidden, holds_personal, in_home, risk

STALE_DAYS = 7   # ผลสแกนเก่ากว่านี้ แผนเตือนให้สแกนใหม่ (ไม่บล็อก)

# ระดับที่แผนเลือกให้อัตโนมัติ เรียงจากเสี่ยงน้อยไปมาก personal ให้ผู้ใช้เลือกเอง never ไม่แสดงเลย
AUTO_LEVELS = ("regenerates", "rebuildable", "review")


def _spare_copies(rows):
    """สำเนาที่ย้ายได้ของไฟล์ซ้ำ พร้อม keeps = path ของฉบับที่เก็บไว้ในกลุ่ม

    กลุ่มที่ไม่มีฉบับที่เก็บไว้เหลืออยู่ถูกตัดทั้งกลุ่ม (กันลบสำเนาสุดท้าย)
    """
    kept = {x["group"]: x["path"] for x in rows if x.get("keep")}
    return [{**x, "keeps": kept[x["group"]]} for x in rows if not x.get("keep") and x.get("group") in kept]


def candidates(data):
    """รายการที่คืนพื้นที่ได้จากผลสแกนล่าสุด: ไฟล์ซ้ำ โฟลเดอร์ซ้ำ (ถ้าค้นหาไว้) cache และไฟล์ใหญ่

    size คือพื้นที่ที่คืนได้จริง (reclaim ถ้ามี เช่น clone ของ APFS) ไม่ใช่ขนาดไฟล์
    เฉพาะที่อยู่ใน home และไม่ห้ามลบ path เดียวกันนับครั้งเดียว (ไฟล์ซ้ำมาก่อน เพราะบอกได้ว่ามีอีกสำเนา)
    โฟลเดอร์ที่มีข้อมูลส่วนตัวอยู่ข้างในนับเป็น personal แผนจึงไม่เลือกให้
    """
    sources = (("duplicate", _spare_copies(data.get("duplicates", []))),
               ("folder_duplicate", _spare_copies(data.get("folder_duplicates", []))),
               ("cache", data.get("cache", [])),
               ("large", data.get("files", [])))
    out, seen = [], set()
    for source, rows in sources:
        for row in rows:
            path = row["path"]
            if path in seen or not in_home(path) or forbidden(path):
                continue
            seen.add(path)
            level = "personal" if holds_personal(path) else risk(path)
            c = {"path": path, "size": row.get("reclaim", row["size"]), "source": source, "risk": level}
            if "keeps" in row:
                c["keeps"] = row["keeps"]
            if row.get("shared"):       # clone ของ APFS: size คือที่คืนได้จริง file_size คือขนาดไฟล์
                c["shared"], c["file_size"] = True, row["size"]
            out.append(c)
    return out


def _inside(path, folder):
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def _overlaps(a, b):
    """ลบอย่างหนึ่งแล้วกระทบอีกอย่าง: เป็นตัวเดียวกัน หรืออันหนึ่งอยู่ใต้อีกอัน"""
    return _inside(a, b) or _inside(b, a)


def _remainder(item, chosen):
    """ไบต์ของ item ที่ยังไม่ถูกนับ: ขนาดทั้งหมดลบส่วนที่อยู่ข้างในซึ่งเลือกไปแล้ว"""
    return item["size"] - sum(n for p, n in chosen.items() if _inside(p, item["path"]))


def _loses_last_copy(item, chosen, protected):
    """เลือก item แล้วสำเนาสุดท้ายของกลุ่มไฟล์ซ้ำจะไปถังขยะด้วยหรือไม่

    ฉบับที่เก็บไว้ (protected) ของสำเนาที่เลือกแล้วห้ามทับซ้อนกับ item และฉบับที่เก็บไว้ของ item เองห้ามทับซ้อนกับสิ่งที่เลือกแล้ว
    ทับซ้อนนับทั้งสองทาง: ฉบับที่เก็บไว้อยู่ใต้สิ่งที่ลบ หรือสิ่งที่ลบอยู่ใต้โฟลเดอร์ที่เก็บไว้ (ลบบางส่วนของมัน)
    """
    keeps = item.get("keeps")
    return (any(_overlaps(k, item["path"]) for k in protected)
            or (keeps is not None and any(_overlaps(keeps, p) for p in chosen)))


def plan(target, items):
    """จัดแผนให้ได้ target ไบต์ จากรายการ {path, size, risk, ...} คืนผลจากข้อมูลล้วน ไม่แตะดิสก์

    เรียงตามระดับ AUTO_LEVELS แล้วจากใหญ่ไปเล็ก เลือกจนครบเป้าแล้วหยุด
    รายการที่อยู่ใต้รายการที่เลือกแล้วไม่ถูกนับซ้ำ: ตัวในข้ามไป ตัวนอกนับเฉพาะส่วนที่เหลือ
    รายการที่เลือกมี counted คือจำนวนไบต์ที่นับให้จริง
    สำเนาไฟล์ซ้ำ (มี keeps) ไม่ถูกเลือกคู่กับสิ่งที่มีฉบับที่เก็บไว้อยู่ข้างใน
    """
    chosen = {}             # path ที่เลือกแล้ว -> จำนวนไบต์ที่นับให้
    protected = set()       # ฉบับที่เก็บไว้ของสำเนาที่เลือกแล้ว ต้องไม่ไปถังขยะ
    total = 0
    steps = []
    for level in AUTO_LEVELS if target > 0 else ():
        shown, selected, subtotal = [], [], 0
        for item in sorted((i for i in items if i["risk"] == level), key=lambda i: -i["size"]):
            if any(_inside(item["path"], p) for p in chosen):
                continue
            blocked = total >= target or _loses_last_copy(item, chosen, protected)
            counted = 0 if blocked else _remainder(item, chosen)
            if counted <= 0:
                shown.append(item)
                continue
            chosen[item["path"]] = counted
            if "keeps" in item:
                protected.add(item["keeps"])
            shown.append({**item, "counted": counted})
            selected.append(item["path"])
            subtotal += counted
            total += counted
        if shown:
            steps.append({"risk": level, "items": shown, "selected": selected,
                          "subtotal": subtotal, "cumulative": total})
    manual = [i for i in items if i["risk"] == "personal"
              and not any(_inside(i["path"], p) for p in chosen)]
    return {"target": target, "selected_total": total, "shortfall": max(0, target - total),
            "steps": steps, "manual": manual}


def vet(paths, items):
    """ตรวจซ้ำก่อนทำตามแผน: คืน (path ที่ย้ายได้, [{path, reason}] ที่ข้าม)

    items คือรายการจาก candidates() ของผลสแกนล่าสุด หน้าเว็บส่งได้แค่ path ที่อยู่ในนั้น (not_in_plan)
    ข้อมูลส่วนตัวต้องเลือกเองจากการ์ดซึ่งมีการยืนยันเพิ่ม (personal) ที่หายไปแล้วข้าม (missing)
    สำเนาไฟล์ซ้ำต้องมีฉบับที่เก็บไว้อยู่จริง (keeper_missing) และฉบับนั้นต้องไม่ทับซ้อนกับสิ่งที่เลือกอื่น (keeper_selected)
    รายการที่อยู่ใต้โฟลเดอร์ที่ย้ายได้ไปพร้อมโฟลเดอร์ จึงไม่อยู่ทั้งในผลที่ย้ายและที่ข้าม
    """
    by_path = {i["path"]: i for i in items}
    picked, skipped = [], []
    for p in dict.fromkeys(paths):
        item = by_path.get(p)
        reason = ("not_in_plan" if item is None
                  else "personal" if item["risk"] not in AUTO_LEVELS
                  else "missing" if not os.path.lexists(p)
                  else None)
        if reason:
            skipped.append({"path": p, "reason": reason})
        else:
            picked.append(item)
    ok = []
    for item in picked:
        keeps = item.get("keeps")
        if keeps is not None and not os.path.exists(keeps):     # exists ตาม symlink: ลิงก์ที่ชี้ไปที่ว่างไม่นับเป็นสำเนา
            skipped.append({"path": item["path"], "reason": "keeper_missing"})
        elif keeps is not None and any(_overlaps(keeps, o["path"]) for o in picked if o is not item):
            skipped.append({"path": item["path"], "reason": "keeper_selected"})     # เทียบกับทุกที่เลือก: เผื่อไว้ฝั่งปลอดภัย
        else:
            ok.append(item["path"])
    top = [p for p in ok if not any(o != p and _inside(p, o) for o in ok)]
    return top, [s for s in skipped if not any(_inside(s["path"], o) for o in top)]


def covered(paths, items):
    """path ของรายการทั้งหมดที่ไปพร้อม paths (ตัวมันเองและที่อยู่ข้างใน) ใช้ตัดออกจากผลสแกนหลังย้าย"""
    return [i["path"] for i in items if any(_inside(i["path"], p) for p in paths)]


def is_stale(scan_time, now):
    """ผลสแกนที่บันทึกเมื่อ scan_time (ISO) เก่ากว่า STALE_DAYS วันหรือไม่ เวลาที่อ่านไม่ได้ถือว่าไม่เก่า"""
    try:
        return now - datetime.fromisoformat(scan_time) > timedelta(days=STALE_DAYS)
    except (TypeError, ValueError):
        return False

