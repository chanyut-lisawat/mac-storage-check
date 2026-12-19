"""ส่วนของ macOS: ถังขยะผ่าน NSFileManager, การย้ายกลับ, เปิดใน Finder, ขนาดที่ใช้จริงบนดิสก์, ป้ายประเภท และแอปที่ติดตั้งอยู่"""

import ctypes
import os
import plistlib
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

