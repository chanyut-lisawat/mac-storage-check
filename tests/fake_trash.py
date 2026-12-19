"""ถังขยะจำลองสำหรับเทสต์: ย้ายเข้าโฟลเดอร์ชั่วคราวจริง ตั้งชื่อใหม่เมื่อชื่อซ้ำแบบเดียวกับ macOS

ใช้แทน trash() ของ platforms: คืนตำแหน่งในถังขยะตามลำดับที่ส่งเข้าไป หรือ None เมื่อล้มเหลว
"""

import os


class FakeTrash:
    def __init__(self, folder):
        self.folder = folder
        self.calls = []

    def _free_name(self, name):
        stem, ext = os.path.splitext(name)
        candidate, n = name, 1
        while os.path.lexists(os.path.join(self.folder, candidate)):
            n += 1
            candidate = f"{stem} {n}{ext}"
        return os.path.join(self.folder, candidate)

    def __call__(self, paths):
        self.calls.append(list(paths))
        out = []
        for p in paths:
            if not os.path.lexists(p):
                return None
            dest = self._free_name(os.path.basename(p))
            os.rename(p, dest)
            out.append(dest)
        return out
