"""แผนคืนพื้นที่: รวบรวมรายการจากผลสแกนล่าสุด แล้วเลือกจากเสี่ยงน้อยไปมากจนครบเป้า (ยังไม่ลบอะไร)"""

from .safety import holds_personal, in_home, is_never, risk

# ระดับที่แผนเลือกให้อัตโนมัติ เรียงจากเสี่ยงน้อยไปมาก personal ให้ผู้ใช้เลือกเอง never ไม่แสดงเลย
AUTO_LEVELS = ("regenerates", "rebuildable", "review")


def candidates(data):
    """รายการที่คืนพื้นที่ได้จากผลสแกนล่าสุด: cache และไฟล์ใหญ่ ที่อยู่ใน home และไม่ห้ามลบ

    โฟลเดอร์ที่มีข้อมูลส่วนตัวอยู่ข้างในนับเป็น personal แผนจึงไม่เลือกให้
    """
    out = []
    for source, key in (("cache", "cache"), ("large", "files")):
        for row in data.get(key, []):
            path = row["path"]
            if in_home(path) and not is_never(path):
                level = "personal" if holds_personal(path) else risk(path)
                out.append({"path": path, "size": row["size"], "source": source, "risk": level})
    return out


def _inside(path, folder):
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def _remainder(item, chosen):
    """ไบต์ของ item ที่ยังไม่ถูกนับ: ขนาดทั้งหมดลบส่วนที่อยู่ข้างในซึ่งเลือกไปแล้ว"""
    return item["size"] - sum(n for p, n in chosen.items() if _inside(p, item["path"]))


def plan(target, items):
    """จัดแผนให้ได้ target ไบต์ จากรายการ {path, size, risk, ...} คืนผลจากข้อมูลล้วน ไม่แตะดิสก์

    เรียงตามระดับ AUTO_LEVELS แล้วจากใหญ่ไปเล็ก เลือกจนครบเป้าแล้วหยุด
    รายการที่อยู่ใต้รายการที่เลือกแล้วไม่ถูกนับซ้ำ: ตัวในข้ามไป ตัวนอกนับเฉพาะส่วนที่เหลือ
    รายการที่เลือกมี counted คือจำนวนไบต์ที่นับให้จริง
    """
    chosen = {}             # path ที่เลือกแล้ว -> จำนวนไบต์ที่นับให้
    total = 0
    steps = []
    for level in AUTO_LEVELS if target > 0 else ():
        shown, selected, subtotal = [], [], 0
        for item in sorted((i for i in items if i["risk"] == level), key=lambda i: -i["size"]):
            if any(_inside(item["path"], p) for p in chosen):
                continue
            counted = _remainder(item, chosen) if total < target else 0
            if counted <= 0:
                shown.append(item)
                continue
            chosen[item["path"]] = counted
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
