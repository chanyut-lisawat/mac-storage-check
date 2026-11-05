"""ด่านป้องกันการลบ: ป้ายประเภท รายการห้ามลบ และการย้ายไปถังขยะ"""

import os

from .config import HOME
from .i18n import tr
from .platforms import CACHE, NEVER, trash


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


def is_never(path):
    return any(k in path for k in NEVER)


def in_home(path):
    """path เป็นรายการย่อยภายใน HOME จริงหรือไม่ (กัน .. และโฟลเดอร์แม่ที่เป็น symlink ออกนอก home)

    resolve เฉพาะโฟลเดอร์แม่ ไม่ตาม symlink ของตัวรายการเอง เพื่อให้ย้าย symlink ไปถังขยะได้โดยไม่แตะปลายทาง
    ตัว HOME เองไม่นับว่าอยู่ใน home
    """
    if not path:
        return False
    home = os.path.realpath(HOME)
    full = os.path.abspath(path)
    target = os.path.join(os.path.realpath(os.path.dirname(full)), os.path.basename(full))
    return target != home and target.startswith(home + os.sep)


def move_to_trash(paths):
    """ย้ายไปถังขยะเพื่อกู้คืนได้ (ปฏิเสธเส้นทางนอก home และป้าย ⛔ ก่อนส่งให้ระบบปฏิบัติการ)"""
    if not paths:
        return True
    for p in paths:
        if not in_home(p) or is_never(p) or not os.path.lexists(p):
            print(tr("safety.refused", path=p))
            return False
    return trash(paths)
