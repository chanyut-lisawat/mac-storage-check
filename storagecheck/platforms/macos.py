"""ส่วนของ macOS: ถังขยะผ่าน NSFileManager, การย้ายกลับ, เปิดใน Finder, ขนาดที่ใช้จริงบนดิสก์, ป้ายประเภท และแอปที่ติดตั้งอยู่"""

import ctypes
import os
import plistlib
import struct
import subprocess
import xml.parsers.expat

from pathlib import Path
from urllib.parse import unquote, urlparse

from ..i18n import tr


# ข้อมูลที่ห้ามลบ (ตรวจทุกโหมด)
NEVER = ("/Containers/com.docker", "/Mobile Documents/", "Photos Library", "/Keychains/")

# โฟลเดอร์ cache ที่สร้างใหม่ได้
CACHE = ("/Caches/", "/.cache/", "/Logs/")


def disk_bytes(st):
    """ขนาดที่ใช้จริงบนดิสก์จาก stat (macOS เก็บเป็นบล็อก 512 ไบต์)"""
    return st.st_blocks * 512


def is_link(entry):
    """symlink จาก DirEntry โดยไม่ตามเข้าไป"""
    return entry.is_symlink()


def is_link_path(path):
    return os.path.islink(path)


# ย้ายไปถังขยะด้วย NSFileManager ผ่าน AppleScriptObjC (ผลการทดลองใน issue #1)
# ต่างจากการสั่ง Finder: ย้าย symlink ได้ (Finder ค้างจน timeout) และคืนตำแหน่งในถังขยะของทุกรายการ
# isDirectory:false กันไม่ให้ NSURL ตาม symlink ที่ชี้ไปโฟลเดอร์ (เติม / แล้วอาจย้ายปลายทางแทนตัวลิงก์)
# พิมพ์ file URL หนึ่งบรรทัดต่อรายการ (URL ไม่มีขึ้นบรรทัดใหม่ ชื่อแปลก ๆ จึงไม่ทำให้ผลเพี้ยน) หยุดที่รายการแรกที่ล้มเหลว
TRASH_SCRIPT = """use framework "Foundation"
on run argv
	set fm to current application's NSFileManager's defaultManager()
	set out to ""
	repeat with p in argv
		set u to current application's NSURL's fileURLWithPath:(p as text) isDirectory:false
		set {ok, res, err} to fm's trashItemAtURL:u resultingItemURL:(reference) |error|:(reference)
		if not ok then return out & "ERR " & (err's localizedDescription() as text)
		set out to out & (res's absoluteString() as text) & linefeed
	end repeat
	return out
end run
"""


def _trash_paths(output, count):
    """ตำแหน่งในถังขยะจากผลของ TRASH_SCRIPT หรือ None ถ้ามีรายการล้มเหลวหรือจำนวนไม่ตรง"""
    lines = [line for line in output.split("\n") if line]
    if len(lines) != count or not all(line.startswith("file://") for line in lines):
        return None
    return [unquote(urlparse(line).path).rstrip("/") for line in lines]


def trash(paths):
    """ย้ายไปถังขยะเพื่อกู้คืนได้ (ตรวจพาธก่อนเรียกที่ safety.py)

    คืนตำแหน่งในถังขยะของแต่ละรายการตามลำดับ หรือ None เมื่อล้มเหลว
    (รายการก่อนหน้าที่ย้ายสำเร็จแล้วยังอยู่ในถังขยะ กู้คืนได้ตามปกติ)
    """
    r = subprocess.run(["osascript", "-", *paths], input=TRASH_SCRIPT, capture_output=True, text=True)
    moved = _trash_paths(r.stdout, len(paths)) if r.returncode == 0 else None
    if moved is None:
        lines = r.stdout.strip().splitlines()
        print(tr("trash.failed", error=r.stderr.strip() or (lines[-1] if lines else "")))
    return moved


def reveal(path):
    """เปิด Finder ไปที่ไฟล์หรือโฟลเดอร์นั้น"""
    subprocess.run(["open", "-R", path], check=False)


# ถังขยะของผู้ใช้บนดิสก์หลัก (ต้นทางที่อนุญาตตอนย้ายกลับ)
TRASH_DIRS = (str(Path.home() / ".Trash"),)

# ที่ที่แอปติดตั้งอยู่ ดูชั้นบนสุดและโฟลเดอร์ย่อยหนึ่งชั้น (เช่น Utilities)
APP_DIRS = (Path("/Applications"), Path.home() / "Applications")


def bundle_ids(folders):
    """bundle id ของแอปใน folders อ่าน Info.plist แบบอ่านอย่างเดียว ไฟล์ที่อ่านไม่ได้ข้ามไป"""
    ids = set()
    for folder in folders:
        for pattern in ("*.app", "*/*.app"):
            for app in Path(folder).glob(pattern):
                try:
                    with open(app / "Contents" / "Info.plist", "rb") as f:
                        bid = plistlib.load(f).get("CFBundleIdentifier")
                except (OSError, ValueError, AttributeError, xml.parsers.expat.ExpatError):
                    continue  # InvalidFileException เป็น ValueError, plist ที่ไม่ใช่ dict ไม่มี .get
                if isinstance(bid, str):
                    ids.add(bid)
    return ids


_libc = ctypes.CDLL(None, use_errno=True)
RENAME_EXCL = 0x4       # จาก <stdio.h>: ล้มเหลวด้วย EEXIST ถ้าปลายทางมีอยู่แล้ว


def rename_excl(src, dst):
    """rename ที่ไม่เขียนทับ: ตรวจและย้ายในคำสั่งเดียวของระบบ จึงไม่มีช่วงที่ไฟล์อื่นโผล่มาแทรกได้

    ปลายทางมีอยู่แล้ว (รวมโฟลเดอร์ว่าง) โยน FileExistsError
    """
    if _libc.renamex_np(os.fsencode(src), os.fsencode(dst), RENAME_EXCL) != 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), dst)



# ค่าจาก <sys/attr.h> สำหรับอ่านข้อมูล clone ของ APFS ด้วย getattrlist
ATTR_BIT_MAP_COUNT = 5
ATTR_CMN_RETURNED_ATTRS = 0x80000000
FSOPT_NOFOLLOW = 0x00000001
FSOPT_ATTR_CMN_EXTENDED = 0x00000020        # ให้ช่อง forkattr หมายถึงค่าเสริม ATTR_CMNEXT_*
ATTR_CMNEXT_PRIVATESIZE = 0x00000008        # off_t: ไบต์ที่ไฟล์นี้ใช้คนเดียว
ATTR_CMNEXT_CLONEID = 0x00000100            # u_int64_t: id ของกลุ่ม clone
ATTR_CMNEXT_EXT_FLAGS = 0x00000200          # u_int64_t: EF_*
ATTR_CMNEXT_CLONE_REFCNT = 0x00001000       # u_int32_t: จำนวนไฟล์ในกลุ่ม clone
EF_MAY_SHARE_BLOCKS = 0x00000001
EF_SHARES_ALL_BLOCKS = 0x00000040
_CLONE_ATTRS = ATTR_CMNEXT_PRIVATESIZE | ATTR_CMNEXT_CLONEID | ATTR_CMNEXT_EXT_FLAGS | ATTR_CMNEXT_CLONE_REFCNT


class _AttrList(ctypes.Structure):
    _fields_ = [("bitmapcount", ctypes.c_ushort), ("reserved", ctypes.c_uint16),
                ("commonattr", ctypes.c_uint32), ("volattr", ctypes.c_uint32),
                ("dirattr", ctypes.c_uint32), ("fileattr", ctypes.c_uint32),
                ("forkattr", ctypes.c_uint32)]


def clone_info(path):
    """ข้อมูลการใช้ block ร่วมกันของไฟล์บน APFS (ไม่ตาม symlink)

    คืน {private, clone_id, may_share, shares_all, refcnt} หรือ None ถ้าระบบไฟล์ไม่รองรับหรืออ่านไม่ได้
    private คือไบต์ที่ได้คืนถ้าลบไฟล์นี้ไฟล์เดียว clone ที่ยังไม่ถูกแก้มี private = 0
    """
    al = _AttrList(ATTR_BIT_MAP_COUNT, 0, ATTR_CMN_RETURNED_ATTRS, 0, 0, 0, _CLONE_ATTRS)
    buf = ctypes.create_string_buffer(128)
    if _libc.getattrlist(os.fsencode(path), ctypes.byref(al), buf, len(buf),
                         FSOPT_NOFOLLOW | FSOPT_ATTR_CMN_EXTENDED) != 0:
        return None
    # ผลลัพธ์: ความยาว (u32), attribute_set_t ที่ได้จริง (5 x u32) แล้วค่าตามลำดับบิตจากน้อยไปมาก
    got = struct.unpack_from("<5I", buf.raw, 4)[4]
    if got & _CLONE_ATTRS != _CLONE_ATTRS:
        return None
    private, clone_id, flags, refcnt = struct.unpack_from("<qQQI", buf.raw, 24)
    return {"private": private, "clone_id": clone_id, "may_share": bool(flags & EF_MAY_SHARE_BLOCKS),
            "shares_all": bool(flags & EF_SHARES_ALL_BLOCKS), "refcnt": refcnt}


# ---- ตัวเลขของดิสก์ (APFS) ----

DATA_ROOT = "/System/Volumes/Data"       # volume ข้อมูลของผู้ใช้ ที่ภาพรวมทั้งดิสก์เดินวัด
SYSTEM_ROLES = {"System", "Preboot", "Recovery", "VM"}
SF_DATALESS = 0x40000000                 # เนื้อหาอยู่บน iCloud การเปิดอ่านจะทำให้ดาวน์โหลด
FACTS_TIMEOUT = 20
IMPORTANT_FREE_SCRIPT = """ObjC.import("Foundation");
var url = $.NSURL.fileURLWithPath("/System/Volumes/Data"), ref = Ref();
url.getResourceValueForKeyError(ref, "NSURLVolumeAvailableCapacityForImportantUsageKey", null);
ObjC.unwrap(ref[0])"""


def is_dataless(st):
    return bool(getattr(st, "st_flags", 0) & SF_DATALESS)


def _output(cmd):
    """stdout ของคำสั่ง หรือ None ถ้ารันไม่ได้ เกินเวลา หรือจบด้วยรหัสผิดพลาด"""
    try:
        r = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, timeout=FACTS_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None


def _important_free():
    """พื้นที่ว่างแบบที่ macOS นับ (รวมที่ระบบล้างคืนได้เอง) หรือ None ถ้าอ่านไม่ได้"""
    out = _output(["/usr/bin/osascript", "-l", "JavaScript", "-e", IMPORTANT_FREE_SCRIPT])
    try:
        return int(float(out)) or None
    except (TypeError, ValueError):
        return None


def disk_facts():
    """ตัวเลขของ APFS container ที่มี volume ข้อมูล (ไบต์) หรือ None ถ้าอ่านจาก diskutil ไม่ได้"""
    try:
        info = plistlib.loads(_output(["/usr/sbin/diskutil", "info", "-plist", DATA_ROOT]))
        apfs = plistlib.loads(_output(["/usr/sbin/diskutil", "apfs", "list", "-plist"]))
        ref, device = info["APFSContainerReference"], info["DeviceIdentifier"]
        total, free = info["APFSContainerSize"], info["APFSContainerFree"]
        volumes = next(c["Volumes"] for c in apfs["Containers"] if c["ContainerReference"] == ref)
        data_used = next(v["CapacityInUse"] for v in volumes if v["DeviceIdentifier"] == device)
        system_used, other = 0, []
        for v in volumes:
            if v["DeviceIdentifier"] == device:
                continue
            if SYSTEM_ROLES & set(v.get("Roles", [])):
                system_used += v["CapacityInUse"]
            else:
                other.append({"name": v["Name"], "size": v["CapacityInUse"]})
    except (TypeError, KeyError, ValueError, StopIteration, xml.parsers.expat.ExpatError):
        return None
    used = total - free
    overhead = max(0, used - data_used - system_used - sum(v["size"] for v in other))
    return {"total": total, "free": free, "used": used, "data_used": data_used, "system_used": system_used,
            "other_volumes": other, "overhead": overhead, "important_free": _important_free()}
