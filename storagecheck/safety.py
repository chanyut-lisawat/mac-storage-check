"""ด่านป้องกันการลบ: ป้ายประเภท รายการห้ามลบ และการย้ายไปถังขยะ"""

import fnmatch
import json
import os

from pathlib import PurePath

from .config import BASE, HOME
from .i18n import DEFAULT_LANG, get_lang, tr
from . import ledger
from .clones import files_under, reclaim_split
from .platforms import APP_DIRS, CACHE, NEVER, TRASH_DIRS, bundle_ids, disk_bytes, rename_excl, trash
from .walk import dir_size


def classify(path):
    """คืนรหัสประเภท: never (ห้ามลบ), cache (สร้างใหม่ได้), review (ตรวจก่อน)"""
    if any(k in path for k in NEVER):
        return "never"
    if any(k in path for k in CACHE):
        return "cache"
    return "review"


def category_label(code):
    """ป้ายที่แสดงให้ผู้ใช้ของรหัสประเภท ตามภาษาปัจจุบัน"""
    return tr(f"category.{code}")


# ระดับความเสี่ยง จากลบได้สบายใจที่สุดไปถึงห้ามลบ
RISKS = ("regenerates", "rebuildable", "review", "personal", "never")

EXPLAIN_FILE = BASE / "static" / "explain.json"
_explain_cache = {}


def _entries():
    """รายการในสมุดอธิบาย พร้อม pattern ที่แยกเป็น segment แล้ว (อ่านแต่ละไฟล์ครั้งเดียว)

    สมุดหายหรือเสียหายถือว่าว่าง ทุกรายการจึงแค่ไม่มีคำอธิบาย หน้าผลสแกนไม่พัง
    """
    if EXPLAIN_FILE not in _explain_cache:
        try:
            data = json.loads(EXPLAIN_FILE.read_text(encoding="utf-8"))
            entries = [(PurePath(m).parts, e) for e in data["entries"] for m in e["match"]]
        except (OSError, ValueError, KeyError, TypeError):
            entries = []
        _explain_cache[EXPLAIN_FILE] = entries
    return _explain_cache[EXPLAIN_FILE]


def _home_parts(path):
    """segment ของ path นับจาก home หรือ None ถ้าอยู่นอก home

    รับทั้ง path ที่ขึ้นต้นด้วย HOME และด้วย realpath ของ HOME (หน้าเรียกดูใช้แบบหลัง)
    """
    for home in (HOME, os.path.realpath(HOME)):
        try:
            return PurePath(path).relative_to(home).parts
        except ValueError:
            continue
    return None


def _lookup(path):
    """รายการในสมุดที่ตรงกับ path (เทียบทีละ segment จาก home, pattern ที่ยาวกว่าชนะ)"""
    parts = _home_parts(path)
    if parts is None:
        return None
    best = None
    for pat, entry in _entries():
        if len(pat) <= len(parts) and all(fnmatch.fnmatchcase(p, q) for p, q in zip(parts, pat)):
            if best is None or len(pat) > best[0]:
                best = (len(pat), entry)
    return best[1] if best else None


_apps_cache = {}


def forget_installed_apps():
    """ลืมรายชื่อแอปที่จำไว้ เซิร์ฟเวอร์เรียกทุกคำขอ แอปที่เพิ่งติดตั้งหรือลบจึงเห็นในคำขอถัดไป"""
    _apps_cache.clear()


def installed_bundle_ids():
    """bundle id ของแอปที่ติดตั้งอยู่ อ่านครั้งเดียวจนกว่าจะเรียก forget_installed_apps (หนึ่งคำขอมีหลายร้อยแถว)"""
    key = tuple(APP_DIRS)
    if key not in _apps_cache:
        _apps_cache[key] = bundle_ids(APP_DIRS)
    return _apps_cache[key]


def _app_missing(entry):
    """สมุดระบุ bundle id ไว้ แต่ไม่มีแอปที่ตรงกันติดตั้งอยู่ (รายการที่ไม่ระบุถือว่าไม่หาย)"""
    bids = entry.get("bundle_id")
    return bool(bids) and not set(bids) & installed_bundle_ids()


def explain(path, lang=None):
    """คำอธิบายจากสมุดของ path ตามภาษา lang (ค่าเริ่มต้นคือภาษาปัจจุบัน) หรือ None ถ้าไม่รู้จัก"""
    entry = _lookup(path)
    if entry is None:
        return None
    texts = entry.get("text", {})
    text = texts.get(lang or get_lang()) or texts.get(DEFAULT_LANG)
    if not text:
        return None
    return {"id": entry["id"], "app": entry["app"], "what": text["what"], "loss": text["loss"],
            "risk": "never" if is_never(path) else entry["risk"], "manage_in": entry.get("manage_in"),
            "app_missing": _app_missing(entry)}


def risk(path):
    """ระดับความเสี่ยงของ path: regenerates, rebuildable, review, personal หรือ never

    ป้าย ⛔ เดิมชนะสมุดเสมอ cache ที่สมุดไม่รู้จักถือว่าสร้างใหม่เองได้ ที่เหลือให้ผู้ใช้ตัดสินเอง
    """
    if is_never(path):
        return "never"
    entry = _lookup(path)
    if entry is not None:
        return entry["risk"]
    return "regenerates" if classify(path) == "cache" else "review"


def holds_personal(path):
    """path เป็นข้อมูลส่วนตัว หรือเป็นโฟลเดอร์ที่มีข้อมูลส่วนตัวตามสมุดอยู่ข้างใน"""
    if risk(path) == "personal":
        return True
    parts = _home_parts(path)
    if parts is None:
        return False
    return any(entry["risk"] == "personal" and len(pat) > len(parts)
               and all(fnmatch.fnmatchcase(p, q) for p, q in zip(parts, pat))
               for pat, entry in _entries())


def risk_label(code):
    """ป้ายที่แสดงให้ผู้ใช้ของระดับความเสี่ยง ตามภาษาปัจจุบัน"""
    return tr(f"risk.{code}")


def app_of(path):
    """ชื่อแอปเจ้าของจากสมุด หรือสตริงว่างถ้าไม่รู้จัก"""
    e = explain(path)
    return e["app"] if e else ""


def describe(path):
    """ป้ายความเสี่ยงและชื่อแอป สำหรับผลลัพธ์ข้อความของ CLI"""
    return f"{risk_label(risk(path)):16}  {app_of(path):16}"


def is_never(path):
    """ห้ามลบหรือไม่: ตรงกับรายการ ⛔ เดิม หรือสมุดระบุว่า never (ทุกด่านลบใช้ฟังก์ชันนี้ ป้ายกับการห้ามจึงตรงกันเสมอ)"""
    if any(k in path for k in NEVER):
        return True
    entry = _lookup(path)
    return entry is not None and entry["risk"] == "never"


def in_home(path):
    """path เป็นรายการย่อยภายใน HOME จริงหรือไม่ (กัน .. และโฟลเดอร์แม่ที่เป็น symlink ออกนอก home)

    resolve เฉพาะโฟลเดอร์แม่ ไม่ตาม symlink ของตัวรายการเอง เพื่อให้ย้าย symlink ไปถังขยะได้โดยไม่แตะปลายทาง
    ตัว HOME เองไม่นับว่าอยู่ใน home
    """
    if not path:
        return False
    home = os.path.realpath(HOME)
    target = _resolved(path)
    return target != home and target.startswith(home + os.sep)


def _resolved(path):
    """path ที่ resolve symlink ของโฟลเดอร์แม่แล้ว แต่ไม่ตามตัวรายการเอง (ใช้ร่วมกันทุกด่านที่เทียบ path)"""
    full = os.path.abspath(path)
    return os.path.join(os.path.realpath(os.path.dirname(full)), os.path.basename(full))


def forbidden(path):
    """ห้ามแตะ: ตรวจรายการห้ามลบทั้ง path ที่ให้มาและ path จริง (กัน symlink ที่ชี้เข้าไปในโฟลเดอร์ห้ามลบ)"""
    return is_never(path) or is_never(_resolved(path))


def _measure(path):
    """ชนิดและขนาดที่ใช้จริงบนดิสก์ วัดก่อนย้าย (symlink นับแค่ตัวลิงก์ โฟลเดอร์รวมทุกไฟล์ข้างใน)"""
    st = os.lstat(path)
    if os.path.islink(path):
        return "link", disk_bytes(st)
    if os.path.isdir(path):
        return "folder", dir_size(path)
    return "file", disk_bytes(st)


def move_to_trash(paths, source="unknown"):
    """ย้ายไปถังขยะเพื่อกู้คืนได้ (ปฏิเสธเส้นทางนอก home และป้าย ⛔ ก่อนส่งให้ระบบปฏิบัติการ)

    ย้ายสำเร็จแล้วบันทึกเป็นหนึ่งกลุ่มในประวัติพร้อม source เขียนประวัติไม่ได้ก็ยังถือว่าสำเร็จ (แค่เตือน)
    """
    if not paths:
        return True
    for p in paths:
        if not in_home(p) or forbidden(p) or not os.path.lexists(p):
            print(tr("safety.refused", path=p))
            return False
    measured = [_measure(p) for p in paths]
    reclaims = [reclaim_split([files_under(p)])[0] for p in paths]     # clone ของ APFS คืนได้น้อยกว่าขนาด
    moved = trash(paths)
    if moved is None:
        return False
    try:
        ledger.record(source, [{"original": p, "trashed": t, "size": size, "kind": kind, "ino": _inode(t),
                                **({"reclaim": got} if got < size else {})}
                               for p, t, (kind, size), got in zip(paths, moved, measured, reclaims)])
    except Exception as e:      # ประวัติเป็นของเสริม ห้ามทำให้การลบที่สำเร็จแล้วกลายเป็นล้มเหลว
        print(tr("trash_log.write_failed", error=e))
    return True


def _inode(path):
    """inode ของรายการในถังขยะ (rename ไม่เปลี่ยน inode) ใช้ยืนยันตอนย้ายกลับว่ายังเป็นรายการเดิม"""
    try:
        return os.lstat(path).st_ino
    except OSError:
        return None


def _in_trash(path):
    """path เป็นรายการในถังขยะของผู้ใช้จริง (ไม่ใช่ตัวถังขยะเอง และโฟลเดอร์แม่ไม่ใช่ symlink ที่ชี้ออกไป)"""
    real = _resolved(path)
    return any(real.startswith(os.path.realpath(t) + os.sep) for t in TRASH_DIRS)


def _restore_one(item):
    src, dst = item["trashed"], item["original"]
    if not in_home(dst) or forbidden(dst) or not _in_trash(src):
        return "refused"
    if item.get("status") == "restored" or not os.path.lexists(src):
        return "missing_in_trash"
    if item.get("ino") is not None and _inode(src) != item["ino"]:
        return "missing_in_trash"       # ชื่อในถังขยะเดียวกัน แต่เป็นรายการอื่นที่ถูกย้ายไปทีหลัง
    if os.path.lexists(dst):
        return "destination_exists"     # ห้ามเขียนทับและห้ามตั้งชื่อใหม่
    try:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        rename_excl(src, dst)           # ไม่เขียนทับแม้มีไฟล์โผล่มาหลังตรวจ (ไม่ต้องใช้ Full Disk Access ตาม #1)
    except FileExistsError:
        return "destination_exists"
    except OSError:
        return "failed"
    return "restored"


def restore(ids):
    """ย้ายรายการจากประวัติกลับที่เดิม ids เป็น id ของกลุ่มหรือของรายการ

    คืน {id ของรายการ: restored | missing_in_trash | destination_exists | refused | failed}
    รายการที่ล้มเหลวไม่ขวางรายการอื่น id ที่ไม่รู้จักได้ refused
    """
    results, done = {}, []
    for rid, item in ledger.items_for(ids):
        if item is None:
            results[rid] = "refused"
            continue
        results[item["id"]] = status = _restore_one(item)
        if status == "restored":
            done.append(item["id"])
    if done:
        try:
            ledger.mark_restored(done)
        except Exception as e:      # ย้ายกลับสำเร็จแล้ว ประวัติเขียนไม่ได้แค่เตือน
            print(tr("trash_log.restore_write_failed", error=e))
    return results
