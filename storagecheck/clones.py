"""พื้นที่ที่คืนได้จริงเมื่อไฟล์ใช้ block ร่วมกัน (clone ของ APFS)

st_blocks นับ block ที่แชร์ให้ทุกไฟล์เต็มขนาด ลบ clone ที่ต้นฉบับยังอยู่จึงแทบไม่ได้พื้นที่คืน
ค่าที่ได้เป็นค่าประมาณ: clone ที่ถูกแก้บางส่วนได้ clone id ใหม่แต่ยังแชร์ block บางส่วนกับกลุ่มเดิม
"""

import os

from .platforms import clone_info, disk_bytes


def files_under(path):
    """ไฟล์ที่จะหายไปถ้าลบ path: ตัวมันเอง หรือทุกไฟล์ในโฟลเดอร์ (ไม่ตาม symlink)"""
    if os.path.islink(path) or not os.path.isdir(path):
        return [path]
    out = []
    for root, _dirs, names in os.walk(path, onerror=lambda e: None):
        out += [os.path.join(root, n) for n in names]
    return out


def split(units):
    """(ไบต์ที่คืนได้, ขนาดบนดิสก์) ของแต่ละชุดไฟล์ ถ้าลบทุกชุดพร้อมกัน

    ไฟล์ที่ไม่แชร์ block หรืออ่านข้อมูล clone ไม่ได้ ใช้ขนาดบนดิสก์ตามเดิม
    ไฟล์ที่แชร์ได้นับเฉพาะส่วนที่ใช้คนเดียว และกลุ่ม clone ที่สมาชิกทุกตัวอยู่ในชุดที่ลบ
    ได้ขนาดหนึ่งฉบับคืน (นับให้ชุดแรกที่มีสมาชิกของกลุ่ม)
    """
    freed, full, families, seen = [], [], {}, set()
    for i, files in enumerate(units):
        got = size = 0
        for p in files:
            try:
                st = os.lstat(p)
            except OSError:
                continue                    # หายไประหว่างทาง: ลบแล้วไม่ได้อะไร
            if (st.st_dev, st.st_ino) in seen:
                continue                    # hard link: ชื่อที่สองของไฟล์ที่นับไปแล้ว
            seen.add((st.st_dev, st.st_ino))
            n = disk_bytes(st)
            size += n
            info = clone_info(p)
            if info is None or not info["may_share"]:
                got += n
                continue
            got += info["private"]
            if info["shares_all"]:
                fam = families.setdefault((st.st_dev, info["clone_id"]), [info["refcnt"], n, 0, i])   # id ไม่ซ้ำแค่ในดิสก์เดียว
                fam[2] += 1
        freed.append(got)
        full.append(size)
    for refcnt, n, members, first in families.values():
        if members >= refcnt:
            freed[first] += n
    return freed, full


def reclaim_split(units):
    """ไบต์ที่คืนได้จริงของแต่ละชุดไฟล์ (units = [[path, ...], ...]) ถ้าลบทุกชุดพร้อมกัน"""
    return split(units)[0]


def annotate(rows):
    """สำเนาของแถวรายการ ที่แถวซึ่งลบแล้วได้คืนน้อยกว่าขนาดบนดิสก์มี reclaim (ไบต์ที่คืนได้จริง) และ shared

    คิดทีละแถว เพราะผู้ใช้และแผนเลือกได้ทีละแถว: แถวที่ลบคนเดียวแล้วไม่ได้คืน ต้องไม่สัญญาว่าได้
    จึงประเมินต่ำไว้ก่อนเมื่อลบ clone ทุกตัวในกลุ่มพร้อมกัน (โฟลเดอร์ที่มี clone ครบกลุ่มอยู่ข้างในยังนับถูก)
    ฉบับที่เก็บไว้ (keep) ไม่ถูกลบจึงไม่คำนวณ แถวอื่นเหมือนเดิมทุกอย่าง
    """
    out = [dict(r) for r in rows]
    for r in out:
        if r.get("keep"):
            continue
        freed, full = split([files_under(r["path"])])
        if freed[0] < full[0]:
            r["reclaim"], r["shared"] = freed[0], True
    return out
