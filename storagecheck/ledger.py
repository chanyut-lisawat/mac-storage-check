"""ประวัติการย้ายไปถังขยะ: แต่ละครั้งเป็นหนึ่งกลุ่ม เก็บ path เดิม ตำแหน่งในถังขยะ และขนาดที่ใช้จริงบนดิสก์

ไฟล์ JSON ในโฟลเดอร์ cache ของโปรแกรม สถานะสด (ยังอยู่ในถังขยะหรือไม่) คำนวณตอนอ่าน ไม่เก็บลงไฟล์
"""

import json
import os
import secrets
import threading

from datetime import datetime

from .config import CACHE_DIR
from .i18n import tr
from .util import gb

LOG_FILE = CACHE_DIR / "trash_log.json"
MAX_BATCHES = 200
VERSION = 1
SOURCES = ("cache", "large", "duplicate", "folder_duplicate", "plan", "snapshot", "cli", "unknown")

_lock = threading.Lock()        # เซิร์ฟเวอร์รับหลายคำขอพร้อมกัน อ่าน-แก้-เขียนต้องไม่ซ้อนกัน


def _empty():
    return {"version": VERSION, "reclaimed_total": 0, "batches": []}


ITEM_KEYS = ("id", "original", "trashed", "size", "kind", "status")


def _valid(data):
    """โครงสร้างครบพอให้อ่านและเขียนต่อได้ (ไฟล์ที่ถูกแก้มือหรือเขียนไม่ครบจะไม่ผ่าน)"""
    return (isinstance(data, dict) and isinstance(data.get("reclaimed_total", 0), (int, float))
            and isinstance(data.get("batches"), list)
            and all(isinstance(b, dict) and isinstance(b.get("items"), list)
                    and all(isinstance(b.get(k), str) for k in ("id", "time", "source"))
                    and all(isinstance(i, dict) and all(k in i for k in ITEM_KEYS) for i in b["items"])
                    for b in data["batches"]))


def _load():
    """อ่านประวัติ ไฟล์ที่เสียหายถูกเก็บไว้เป็น .bad แล้วเริ่มใหม่

    อ่านไฟล์ไม่ได้ชั่วคราว (OSError) ส่งต่อให้ผู้เรียก ไม่ทิ้งประวัติที่อาจยังดีอยู่
    """
    if not LOG_FILE.exists():
        return _empty()
    text = LOG_FILE.read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if _valid(data):
        return data
    try:
        os.replace(LOG_FILE, LOG_FILE.with_suffix(".bad"))
    except OSError:
        pass
    return _empty()


def _save(data):
    """เขียนลงไฟล์ชั่วคราวแล้วแทนที่ ไฟล์ประวัติจึงไม่เสียถ้าโปรแกรมถูกปิดกลางทาง"""
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = LOG_FILE.with_suffix(f".{os.getpid()}.tmp")       # CLI กับหน้าเว็บเขียนพร้อมกันได้ ไฟล์ชั่วคราวต้องไม่ชนกัน
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, LOG_FILE)


def _freed(item):
    """พื้นที่ที่การย้ายรายการนี้คืนให้: reclaim เมื่อเป็น clone ของ APFS (ใช้ block ร่วมกับไฟล์อื่น) ไม่งั้นขนาดของมัน"""
    return item.get("reclaim", item["size"])


def record(source, items):
    """บันทึกหนึ่งกลุ่ม items คือ [{original, trashed, size, kind}] ตามลำดับที่ย้าย"""
    batch_id = datetime.now().strftime("%Y%m%d%H%M%S") + "-" + secrets.token_hex(2)
    batch = {"id": batch_id, "time": datetime.now().isoformat(timespec="seconds"),
             "source": source if source in SOURCES else "unknown",
             "items": [{"id": f"{batch_id}-{i}", **x, "status": "trashed"} for i, x in enumerate(items)]}
    with _lock:
        data = _load()
        data["batches"] = (data["batches"] + [batch])[-MAX_BATCHES:]
        data["reclaimed_total"] = data.get("reclaimed_total", 0) + sum(_freed(x) for x in items)
        _save(data)


def items_for(ids):
    """[(id ที่ขอ, รายการ)] id เป็นได้ทั้ง id ของกลุ่ม (ได้ทุกรายการในกลุ่ม) และ id ของรายการ ไม่รู้จักได้ None"""
    with _lock:
        data = _load()
    by_batch = {b["id"]: b["items"] for b in data["batches"]}
    by_item = {i["id"]: i for b in data["batches"] for i in b["items"]}
    out = []
    for rid in ids:
        if rid in by_batch:
            out += [(rid, i) for i in by_batch[rid]]
        else:
            out.append((rid, by_item.get(rid)))
    return out


def mark_restored(item_ids):
    """บันทึกว่ารายการเหล่านี้ถูกย้ายกลับที่เดิมแล้ว และหักขนาดออกจากยอดคืนพื้นที่ (ครั้งเดียวต่อรายการ)"""
    done = set(item_ids)
    with _lock:
        data = _load()
        back = 0
        for b in data["batches"]:
            for i in b["items"]:
                if i["id"] in done and i["status"] != "restored":
                    i["status"] = "restored"
                    back += _freed(i)
        data["reclaimed_total"] = max(0, data.get("reclaimed_total", 0) - back)
        _save(data)


def _state(item):
    """สถานะสด: restored (ย้ายกลับด้วยโปรแกรมนี้), in_trash (ยังอยู่ในถังขยะ),
    back (อยู่ที่เดิมแล้ว เช่นใช้ Put Back) หรือ gone (ไม่พบในถังขยะแล้ว)"""
    if item.get("status") == "restored":
        return "restored"
    if os.path.lexists(item["trashed"]):
        return "in_trash"
    if os.path.lexists(item["original"]):
        return "back"
    return "gone"


def batches():
    """ทุกกลุ่ม ใหม่สุดก่อน แต่ละรายการมี state เป็นสถานะสด"""
    with _lock:
        data = _load()
    return [{**b, "items": [{**i, "state": _state(i)} for i in b["items"]]} for b in reversed(data["batches"])]


def reclaimed_total():
    """ขนาดรวมที่ย้ายไปถังขยะ หักส่วนที่ย้ายกลับด้วยโปรแกรมนี้ (ไม่ลดลงเมื่อประวัติเก่าถูกตัด)

    การลาก Put Back ใน Finder ไม่ถูกหัก: สถานะ back ดูจากว่ามีของอยู่ที่เดิม
    ซึ่ง cache ที่สร้างใหม่เองก็ทำให้เป็นแบบนั้น จึงใช้เป็นหลักฐานการย้ายกลับไม่ได้
    """
    with _lock:
        return _load().get("reclaimed_total", 0)


CLI_BATCHES = 20    # คำสั่ง trash-log แสดงเฉพาะกลุ่มล่าสุดเท่านี้


def mode_trash_log():
    """คำสั่ง CLI trash-log: ประวัติการย้ายไปถังขยะพร้อมสถานะสด (ดูอย่างเดียว)"""
    all_batches = batches()
    if not all_batches:
        print(tr("trash_log.none"))
        return
    print("\n" + tr("trash_log.header", n=len(all_batches), total=gb(reclaimed_total()).strip()))
    print(tr("reclaimed.note"))
    print(tr("trash_log.restore_hint"))
    for b in all_batches[:CLI_BATCHES]:
        size = sum(i["size"] for i in b["items"])
        when = b["time"].replace("T", " ")
        source = tr(f"trash_log.source.{b['source']}")
        print(f"\n[{b['id']}]  {when}  {source}  {tr('trash_log.items', n=len(b['items']))}  {gb(size).strip()}")
        for i in b["items"]:
            state = tr(f"trash_log.state.{i['state']}")
            print(f"  {i['id']}  {state:18} {gb(i['size'])}  {i['original']}")


def mode_restore(ids, apply):
    """คำสั่ง CLI restore <id>...: ไม่ใส่ --yes แสดงว่าจะย้ายอะไรกลับไปที่ไหนเท่านั้น"""
    from .safety import restore     # safety import ledger อยู่แล้ว นำเข้าตอนเรียกเพื่อไม่ให้วนกัน

    found = items_for(ids)
    if not ids or not any(i for _, i in found):
        print(tr("restore.none"))
        return
    if not apply:
        print("\n" + tr("restore.header", n=sum(1 for _, i in found if i)))
        for rid, i in found:
            print(f"  {i['original']}" if i else f"  {rid}: {tr('restore.status.refused')}")
        print("\n" + tr("restore.dry_run"))
        return
    originals = {i["id"]: i["original"] for _, i in found if i}
    for item_id, status in restore(ids).items():
        print(f"  {tr(f'restore.status.{status}'):24} {originals.get(item_id, item_id)}")
    print("\n" + tr("restore.rescan"))

