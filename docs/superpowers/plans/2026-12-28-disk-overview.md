# แผนลงมือ: ภาพรวมพื้นที่ทั้งดิสก์

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (หรือ superpowers:subagent-driven-development). ทำตาม checkbox ทีละข้อ

## Context

แอปสแกนเฉพาะ home และแสดงพื้นที่ว่างค่าเดียว ต้นเหตุที่อยู่นอก home (เช่นแคชใน `/Library`) จึงหาไม่เจอ
ก้อนนี้เพิ่มปุ่ม "ภาพรวมทั้งดิสก์" ที่อธิบายพื้นที่ที่ใช้ไปทั้งหมด รวมส่วนที่มองไม่เห็น โดยอ่านอย่างเดียว

**Spec:** `docs/superpowers/specs/2026-12-28-disk-overview-design.md` (อ่านคู่กับแผนนี้)

**Architecture:** คำสั่ง macOS ให้ตัวเลขดิสก์ ตัวเดินโฟลเดอร์ใหม่ (แยกจาก `walk.py`) วัด `/System/Volumes/Data` ใน thread เบื้องหลัง หน้าเว็บถามความคืบหน้า

**Tech Stack:** Python 3.9+ standard library, JavaScript ES modules, unittest

## Global Constraints

- ไม่เรียก `sudo` ไม่ลบ/ย้าย/แก้อะไรนอก home หน้าภาพรวมอ่านอย่างเดียว
- ค่าที่อ่านไม่ได้แสดง "อ่านไม่ได้" ตัวเลขหมวดและ "มองไม่เห็น" แสดงคำว่า "ประมาณ"
- repo เป็น public: test และเอกสารห้ามมีข้อมูลจากเครื่องจริง ใช้โครงโฟลเดอร์ปลอม
- โค้ดเฉพาะ macOS อยู่ใน `storagecheck/platforms/macos.py`
- ข้อความ UI อยู่ใน `static/locales/{th,en}.json` ห้ามมีอักษรไทยใน `.py`/`.js`/`.html` (ยกเว้น comment/docstring)
- ไม่มี dependency ใหม่ ไม่มีงานค้างหลังปิดแอป (thread เป็น daemon)

## Review Focus

1. โฟลเดอร์ iCloud แบบ dataless: การวัดต้องไม่เข้าไป (ไม่ทำให้เกิดการดาวน์โหลด) → Task 2
2. ดิสก์ภายนอกที่ mount ใต้ `/Volumes`: ต้องไม่ถูกนับ → Task 2
3. ไฟล์หายระหว่างวัด: ข้าม ไม่ล้มทั้งงาน → Task 2
4. กดเริ่มซ้ำขณะวัดอยู่: มีงานเดียว → Task 3
5. ไฟล์ผลเก่าใน `cache/` เสีย: ถือว่ายังไม่เคยวัด → Task 3

## Task 0: เตรียม

- [ ] สร้าง branch `disk-overview`
- [ ] คัดลอกแผนนี้ไป `docs/superpowers/plans/2026-12-28-disk-overview.md`
- [ ] commit spec กับแผน: `docs: design and plan for the whole-disk overview`

## Task 1: ตัวเลขของดิสก์

**Files:** แก้ `storagecheck/platforms/macos.py`, `storagecheck/platforms/__init__.py`; test `tests/test_disk_facts.py`

**Interfaces (Produces):**
- `DATA_ROOT = "/System/Volumes/Data"`
- `disk_facts() -> dict | None`: `{"total", "free", "used", "data_used", "system_used", "other_volumes": [{"name", "size"}], "overhead", "important_free": int | None}` หน่วยไบต์
- `is_dataless(st) -> bool`: `st.st_flags & 0x40000000` (ไม่มี `st_flags` = False)

**ที่มาของค่า:** `diskutil info -plist DATA_ROOT` ให้ `APFSContainerReference`, `DeviceIdentifier`, `APFSContainerSize`, `APFSContainerFree`; `diskutil apfs list -plist` ให้ volume ของ container นั้นเท่านั้น (`CapacityInUse`, `Roles`). `system_used` = role System, Preboot, Recovery, VM. `overhead` = `used` ลบผลรวมทุก volume. `important_free` อ่านด้วย `osascript -l JavaScript` จาก `NSURLVolumeAvailableCapacityForImportantUsageKey`. เรียกคำสั่งด้วย path เต็ม และ timeout 20 วินาที

- [ ] เขียน test ที่จำลอง `subprocess.run` ด้วย plist ปลอม (container 1000, free 200, Data 600, System 100, VM 50, Update 10):
  - `used == 800`, `data_used == 600`, `system_used == 150`, `other_volumes == [{"name": "Update", "size": 10}]`, `overhead == 40`
  - volume ของ container อื่นไม่ถูกนับ
  - `diskutil` ล้มเหลว → `None`
  - `osascript` ล้มเหลว → `important_free is None` ค่าอื่นยังครบ
  - `is_dataless` จริง/เท็จตาม flag
- [ ] รัน `python3 -m unittest tests.test_disk_facts -v` → FAIL
- [ ] เขียนฟังก์ชัน แล้วรันซ้ำ → PASS
- [ ] commit: `feat: read APFS container figures and macOS-style free space`

## Task 2: วัดและจัดหมวด

**Files:** สร้าง `storagecheck/overview.py`; test `tests/test_overview.py`

**Interfaces:**
- Consumes: Task 1, `disk_bytes`
- Produces:
  - `measure(root: str, on_progress=None, cancel: threading.Event | None = None) -> dict | None`: `{"total": int, "sizes": {dirpath: ไบต์รวมข้างใน}, "unreadable": [path]}`; `None` เมื่อถูกยกเลิก; `on_progress(bytes_so_far)`
  - `build(facts: dict, measured: dict, root: str, home: str) -> dict`: `{"time", "used", "free", "important_free", "rows": [{"id", "size", "path", "name"}], "exceeded": bool, "unreadable_count": int, "unreadable": [≤100], "command": str}`

**กติกาการวัด:** ใช้ `os.scandir` แบบ stack เหมือน `walk.iter_files` แต่**ไม่ใช้** `SKIP_DIRS`, โฟลเดอร์ยกเว้น หรือการข้าม `BASE`; ไม่ตาม symlink; ไม่เข้าโฟลเดอร์ที่ `st_dev` ต่างจาก root หรือ dataless; hard link นับครั้งเดียวด้วย `(st_dev, st_ino)`; `PermissionError` เก็บใน `unreadable`; `FileNotFoundError` ข้าม

**แถว:** `home`, `users` (ผู้ใช้อื่น), `applications`, `library`, `private`, `opt`, `other_data` (ที่วัดได้ลบแถวข้างบน), `system` (`path=None`), `volume` ต่อหนึ่ง volume อื่น (มี `name`), `overhead`, `invisible` = `max(0, data_used - total)`. `exceeded = total > data_used`. `home` บนดิสก์ข้อมูลคือ `root + home`.
`command` เป็นค่าคงที่: `sudo du -xhd3 /System/Volumes/Data 2>/dev/null | sort -rh | head -30`

- [ ] test กับโครงโฟลเดอร์ปลอมใน `tempfile`:
  - `total` เท่ากับผลรวม `disk_bytes` ของไฟล์จริง โดย hard link นับครั้งเดียว และ symlink ไม่นับ
  - `node_modules/` และ `.git/` ถูกนับ
  - โฟลเดอร์ `chmod 000` อยู่ใน `unreadable` (คืนสิทธิ์ใน cleanup)
  - โฟลเดอร์ที่ mock ให้ `st_dev` ต่าง และที่ mock ให้ dataless ไม่ถูกเข้า
  - ไฟล์ที่ `stat` ยก `FileNotFoundError` ถูกข้าม
  - `cancel.set()` → `None`
  - `build`: ผลรวมขนาดทุกแถว == `used` เมื่อ `total <= data_used`
  - `build`: `total > data_used` → `invisible` = 0 และ `exceeded is True`
- [ ] รัน `python3 -m unittest tests.test_overview -v` → FAIL, เขียนโค้ด, รันซ้ำ → PASS
- [ ] commit: `feat: measure the whole data volume and group it into categories`

## Task 3: งานเบื้องหลังและ API

**Files:** แก้ `storagecheck/overview.py`, `gui.py` (เพิ่มใน `ROUTES`), `static/locales/*.json`; test `tests/test_gui_overview.py`

**Interfaces (Produces):**
- `overview.start() -> None`, `overview.cancel() -> None`, `overview.status() -> {"state": "idle"|"running"|"error", "bytes": int, "expected": int|None, "report": dict|None}`
- `overview.children(path: str) -> {"path", "parent", "items": [{"name", "path", "size", "is_dir"}]}` (≤200 เรียงใหญ่ไปเล็ก)
- `POST /api/overview_start`, `/api/overview_status`, `/api/overview_cancel`, `/api/overview_children`

**กติกา:** thread `daemon=True` งานเดียว ไม่ถือ `gui.LOCK`; ผลล่าสุดบันทึกที่ `cache/overview.json`; ยกเลิกแล้วคงรายงานเก่า; `children` ใช้ `sizes` ในหน่วยความจำ ไม่มีจึง `measure` โฟลเดอร์ลูกใหม่; path หลัง `realpath` ต้องเป็น `DATA_ROOT` หรืออยู่ใต้ ไม่งั้น `ApiError("api.overview.not_allowed")`; `disk_facts()` เป็น `None` → state `error`

- [ ] test ตามแบบเซิร์ฟเวอร์ใน `tests/test_gui_explain.py` (mock `disk_facts`, ชี้ root และไฟล์ cache ไปที่ temp):
  - start แล้ว status จบที่ `idle` พร้อม `report`
  - start สองครั้งขณะรัน → `measure` ถูกเรียกครั้งเดียว
  - cancel → `idle` และรายงานเดิมยังอยู่
  - `disk_facts` เป็น `None` → `error`
  - ไฟล์ cache เป็นข้อความเสีย → `report is None`
  - children ของ `/etc`, `root/..` และ symlink ที่ชี้ออกนอก root → 400 `api.overview.not_allowed`
  - `/api/reveal` กับ `/api/trash` ยังปฏิเสธ path นอก home
- [ ] รัน `python3 -m unittest tests.test_gui_overview -v` → FAIL, เขียนโค้ด, รันซ้ำ → PASS
- [ ] commit: `feat: run the disk overview in the background and serve it`

## Task 4: หน้าเว็บ

**Files:** สร้าง `static/js/overview.js`; แก้ `static/index.html` (ปุ่ม `overview-btn` ข้าง `health-btn`), `static/js/app.js`, `static/locales/{th,en}.json`, `tests/test_i18n.py` (เพิ่ม `"overview.cat."` ใน `DYNAMIC_PREFIXES`), `README.md`, `README.en.md`

**Interfaces:** Consumes API ของ Task 3; `openSheet({mode: "text", ...})` แบบ `healthSheet`; `api`, `$`, `esc`, `fmt`, `onLangChange`

**เนื้อหาหน้าต่าง:**
- หัว: ใช้ไป, ว่างจริง, macOS นับว่าว่าง (`null` → "อ่านไม่ได้")
- ระหว่างวัด: ความคืบหน้า `bytes/expected` (สูงสุด 99%), ปุ่มยกเลิก, ถาม status ทุก 1 วินาที หยุดเมื่อปิดหน้าต่าง (งานยังวัดต่อ)
- แถวตามขนาด มีคำว่า "ประมาณ" และ ▸ เมื่อมี `path`; เจาะแล้วมีปุ่มย้อนกลับ ไม่มีปุ่มลบหรือ Finder
- "มองไม่เห็น": อธิบายสาเหตุที่เป็นไปได้ (ไม่มีสิทธิ์อ่าน, snapshot, ข้อมูลที่ macOS จัดการ), เรื่อง clone ทำให้อาจน้อยกว่าจริง, Full Disk Access เป็นทางเลือก, คำสั่ง `command` ให้คัดลอก, จำนวนและรายการที่อ่านไม่ได้
- `exceeded` → ข้อความว่าตัวเลขหมวดอาจนับซ้ำ
- เวลาที่วัดล่าสุด และปุ่มวัดใหม่

- [ ] เพิ่ม key สองภาษา (prefix `overview.`) และ UI
- [ ] รัน `python3 -m unittest tests.test_i18n -v` → PASS
- [ ] เพิ่มหัวข้อใน README ทั้งสองไฟล์ (ไม่ใส่ตัวเลขจากเครื่องจริง)
- [ ] commit: `feat: whole-disk overview on the web page`

## Verification

- [ ] test ทั้งชุด 3 ตัว: `python3`, `/usr/bin/python3`, `/opt/homebrew/bin/python3` ด้วย `-m unittest discover tests` → ผ่านทั้งหมด
- [ ] รัน `python3 gui.py` กดภาพรวม: แถวรวมกันเท่ากับ "ใช้ไป", ยกเลิกได้, เจาะได้, สลับภาษาได้, จับเวลาการวัดรอบแรก
- [ ] เทียบแถว Applications กับ `du -xsk /System/Volumes/Data/Applications` ต่างกันเล็กน้อยเท่านั้น
- [ ] ให้ agent ใหม่ review ทั้ง branch หนึ่งรอบ แก้ข้อที่ถูกต้อง
- [ ] รายงานเป็นภาษาไทยสั้น ๆ **ถามก่อน push**
