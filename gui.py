#!/usr/bin/env python3
"""GUI ของ storage check

รันด้วย `python3 gui.py` แล้วเปิดในเบราว์เซอร์ที่ http://127.0.0.1:8765
หน้าเว็บอยู่ในโฟลเดอร์ static/ (HTML, CSS, JS แยกไฟล์) ส่วนนี้ทำหน้าที่เป็น API ที่เรียกฟังก์ชันจาก scan.py
เซิร์ฟเวอร์รับคำขอเฉพาะจากเครื่องนี้ (127.0.0.1)
"""
import contextlib
import io
import json
import math
import os
import shutil
import threading
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import scan
from storagecheck import clones, health, ledger, overview, plan
from storagecheck.i18n import LANGS, set_lang, tr
from storagecheck.platforms import disk_bytes, is_link_path, reveal

PORT = int(os.environ.get("STORAGECHECK_PORT", "8765"))
STATIC_DIR = Path(__file__).resolve().parent / "static"
MIME = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
        ".js": "text/javascript; charset=utf-8", ".json": "application/json; charset=utf-8"}
LOCK = threading.Lock()          # ทำงานทีละงาน เพราะ scan.py พิมพ์ผลลง stdout


def capture(fn, *args):
    """รันฟังก์ชันของ scan.py แล้วเก็บผลที่พิมพ์ไว้คืนเป็นข้อความ"""
    buf = io.StringIO()
    with LOCK, contextlib.redirect_stdout(buf):
        fn(*args)
    return buf.getvalue()


class ApiError(Exception):
    """ข้อผิดพลาดที่ผู้ใช้ควรเห็น: เก็บรหัสข้อความและตัวแปร แปลตามภาษาของคำขอตอนตอบกลับ"""

    def __init__(self, code, **vars):
        super().__init__(code)
        self.code = code
        self.vars = vars


def fail(code, **vars):
    """ผลล้มเหลวมาตรฐาน: รหัส ตัวแปร และข้อความที่แปลแล้ว (ใส่ทั้ง message และ output ที่หน้าเว็บเดิมอ่าน)"""
    text = tr(code, **vars)
    return {"ok": False, "code": code, "vars": vars, "message": text, "output": text}


def capture_result(fn, *args):
    """เหมือน capture แต่คืน (ค่าที่ฟังก์ชันคืนมา, ข้อความที่พิมพ์)"""
    buf = io.StringIO()
    with LOCK, contextlib.redirect_stdout(buf):
        result = fn(*args)
    return result, buf.getvalue()


# รหัสประเภทไฟล์ ป้ายที่แสดงอยู่ฝั่งหน้าเว็บ (static/js/labels.js)
KIND_BY_EXT = {
    "video": {"mov", "mp4", "mkv", "avi", "m4v", "webm"},
    "archive": {"zip", "rar", "7z", "tar", "gz", "tgz", "xz", "bz2"},
    "disk_image": {"dmg", "iso", "img", "pkg"},
    "data": {"csv", "db", "sqlite", "xlsx", "xls", "json", "parquet", "pkl", "npy", "h5", "sav", "dta"},
    "ai_model": {"pt", "pth", "safetensors", "gguf", "onnx", "ckpt"},
    "document": {"pdf", "doc", "docx", "ppt", "pptx", "txt", "md", "pages", "key", "numbers"},
    "image": {"png", "jpg", "jpeg", "heic", "gif", "webp", "tiff", "raw"},
}


def kind_of(path):
    ext = Path(path).suffix.lower().lstrip(".")
    for name, exts in KIND_BY_EXT.items():
        if ext in exts:
            return name
    return "other"


def item(size, path, atime=None):
    """แถวของรายการ atime (ถ้ามี) คือเวลาที่เปิดไฟล์ครั้งล่าสุดโดยประมาณ"""
    return {"size": size, "path": path, "category": scan.classify(path),
            "locked": scan.is_never(path), "kind": kind_of(path), "last_access": atime}


def with_explain(row):
    """เติมระดับความเสี่ยงและคำอธิบายจากสมุดตอนส่งออก (ไม่เก็บลงผลสแกน สมุดเปลี่ยนเมื่อไรก็ได้คำอธิบายใหม่)

    ส่งข้อความทั้งสองภาษา หน้าเว็บจึงสลับภาษาได้ทันทีโดยไม่ต้องขอข้อมูลใหม่
    """
    path = row["path"]
    e = scan.explain(path, LANGS[0])
    if e is not None:
        texts = {lang: scan.explain(path, lang) for lang in LANGS}
        e = {"id": e["id"], "app": e["app"], "manage_in": e["manage_in"],
             "app_missing": e["app_missing"],
             "text": {lang: {"what": t["what"], "loss": t["loss"]} for lang, t in texts.items()}}
    return {**row, "risk": scan.risk(path), "explain": e}


def explained(data):
    """ผลสแกนที่ทุกแถว (ไฟล์ใหญ่ cache โฟลเดอร์) มีคำอธิบายจากสมุด"""
    return {**data, **{k: [with_explain(x) for x in data.get(k, [])] for k in ("files", "cache", "folders")}}


def disk_free():
    return shutil.disk_usage(scan.HOME).free


def disk_now():
    total, used, free = shutil.disk_usage(scan.HOME)
    return {"total": total, "used": used, "free": free}


def api_scan(_body):
    """สแกนใหม่ทั้งหมดแล้วบันทึกเป็นผลล่าสุด"""
    atimes = {}
    with LOCK:
        rows = scan.cached_rows(refresh=True)
        files, buckets = scan.scan(atimes, rows)
    data = {
        "time": datetime.now().isoformat(timespec="seconds"),
        # clone ของ APFS ได้ reclaim (ที่คืนได้จริง) และ shared
        "files": clones.annotate([item(s, p, atimes.get(p)) for s, p in sorted(files, reverse=True) if not scan.is_never(p)]),
        "folders": [{"size": s, "name": k, "path": str(scan.HOME / k)}
                    for k, s in sorted(buckets.items(), key=lambda x: -x[1])[:100]],
        "cache": [item(s, str(p)) for s, p in scan.cache_candidates()],
    }
    scan.save_last_scan(data)
    return {**explained(data), "disk": disk_now()}


def api_last(_body):
    """คืนผลสแกนล่าสุดที่บันทึกไว้ ไม่สแกนใหม่ (ใช้ตอนเปิดหน้า)"""
    data = scan.load_last_scan()
    if data is None:
        return {"scanned": False}
    return {**explained(data), "disk": disk_now()}


def api_plan(body):
    """แผนคืนพื้นที่ให้ได้ target_bytes จากผลสแกนล่าสุด (ไม่สแกนใหม่ ยังไม่ลบอะไร)"""
    target = body.get("target_bytes")
    if isinstance(target, bool) or not isinstance(target, (int, float)) or not math.isfinite(target):
        return fail("api.plan.bad_target")
    data = scan.load_last_scan()
    if data is None:
        return {"scanned": False}
    p = plan.plan(int(target), plan.candidates(data))
    for step in p["steps"]:
        step["items"] = [with_explain(x) for x in step["items"]]
    p["manual"] = [with_explain(x) for x in p["manual"]]
    searched = {k: k in data for k in scan.DUP_KEYS}     # ค้นหาไฟล์ซ้ำ/โฟลเดอร์ซ้ำไว้แล้วหรือยัง
    return {**p, "scan_time": data.get("time"), "searched": searched,
            "stale": plan.is_stale(data.get("time"), datetime.now()), "stale_days": plan.STALE_DAYS}


def api_plan_apply(body):
    """ทำตามแผน: ตรวจซ้ำทุก path กับผลสแกนล่าสุด แล้วย้ายที่ผ่านไปถังขยะเป็นกลุ่มเดียว (แหล่งที่มา plan)

    คืนรายการที่ย้าย ที่ข้ามพร้อมเหตุผล ยอดที่แผนคาดไว้ และพื้นที่ว่างก่อน/หลัง
    """
    paths = body.get("paths")
    if not isinstance(paths, list) or not paths or not all(isinstance(p, str) for p in paths):
        return fail("api.plan_apply.none_selected")
    data = scan.load_last_scan()
    if data is None:
        return fail("api.plan_apply.no_scan")
    items = plan.candidates(data)
    ok, skipped = plan.vet(paths, items)
    if not ok:
        return {**fail("api.plan_apply.nothing_left"), "skipped": skipped}
    size = {i["path"]: i["size"] for i in items}
    free_before = disk_free()
    moved, output = capture_result(scan.move_to_trash, ok, "plan")
    if not moved:
        return {**fail("api.plan_apply.move_failed"), "skipped": skipped, "output": output}
    scan.clear_index()
    with LOCK:
        scan.prune_last_scan(plan.covered(ok, items))      # รวมแถวที่อยู่ข้างในโฟลเดอร์ที่ย้ายไป
    return {"ok": True, "moved": ok, "skipped": skipped, "expected": sum(size[p] for p in ok),
            "free_before": free_before, "free_after": disk_free(), "output": output}


def api_settings(body):
    """อ่านหรือบันทึกค่าตั้งค่า ถ้าค่าเปลี่ยนจะล้างผลสแกนที่บันทึกไว้"""
    s = scan.load_settings()
    if body:
        limits = {"min_mb": (1, 10240), "dup_min_mb": (1, 10240), "old_months": (1, 120)}
        for key, (lo, hi) in limits.items():
            if key in body:
                v = int(body[key])
                if not lo <= v <= hi:
                    raise ApiError("api.settings.range", field=tr(f"settings.field.{key}"), lo=lo, hi=hi)
                s[key] = v
        scan.save_settings(s)
        scan.clear_last_scan()
    return {**s, "home": str(scan.HOME)}


def api_exclude(body):
    """เพิ่มหรือเอาโฟลเดอร์ออกจากรายการยกเว้น (เฉพาะโฟลเดอร์ย่อยใน home)"""
    home = os.path.realpath(scan.HOME)
    path = os.path.realpath(body.get("path", ""))
    if path == home or not path.startswith(home + os.sep):
        raise ApiError("api.exclude.only_subfolders")
    entry = "~" + path[len(home):]
    s = scan.load_settings()
    if body.get("remove"):
        s["exclude"] = [x for x in s["exclude"] if x != entry]
    elif entry not in s["exclude"]:
        s["exclude"].append(entry)
    scan.save_settings(s)
    scan.clear_last_scan()
    return {**s, "home": str(scan.HOME)}


def api_report(_body):
    return {"output": capture(scan.mode_report)}


def api_snapshots(_body):
    return {"items": scan.list_snapshots()}


def api_diff(body):
    """เทียบกับ snapshot ที่เลือก (ถ้าไม่ระบุ ใช้ตัวล่าสุด) คืนเป็นโครงสร้างข้อมูล"""
    name = body.get("snapshot")
    if name and name not in {s["name"] for s in scan.list_snapshots()}:
        raise ApiError("api.snapshot.not_found")
    with LOCK:
        data = scan.diff_data(str(scan.SNAP_DIR / name) if name else None)
    if data is None:
        return fail("api.snapshot.none")
    return {"ok": True, **data}


def api_weekly(_body):
    """เทียบกับ snapshot ที่เก่ากว่า 7 วัน (ใหม่ที่สุดในกลุ่มนั้น)"""
    snap = scan.weekly_snapshot()
    if snap is None:
        return fail("api.weekly.none")
    with LOCK:
        data = scan.diff_data(str(snap))
    days = (datetime.now() - datetime.fromisoformat(data["time"])).days
    return {"ok": True, "days": days, **data}


def api_tools(body):
    return {"output": capture(scan.mode_tools, bool(body.get("apply")))}


def api_plan_tools(_body):
    """คำสั่งล้าง cache ที่ใช้ได้ พร้อมขนาดที่ประเมินได้ สำหรับส่วนแยกในแผน (เรียกแค่คำสั่งแสดงข้อมูล)"""
    return {"tools": scan.plan_cleaners()}


def api_plan_tools_run(body):
    """รันคำสั่งล้าง cache ที่ผู้ใช้เลือกและยืนยันแยกแล้ว ย้อนกลับไม่ได้ คืนผลของแต่ละคำสั่ง"""
    ids = body.get("ids")
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
        return fail("api.plan_tools.none_selected")
    if body.get("confirm") is not True:      # หน้าเว็บส่งมาหลังผู้ใช้ยืนยันแยกเท่านั้น
        return fail("api.plan_tools.unconfirmed")
    return {"results": scan.run_cleaners(ids)}


def api_brew_upgrade(body):
    """แพ็กเกจ Homebrew ที่ล้าสมัย หรืออัปเดตเมื่อส่ง apply: true (ไม่ล็อกเซิร์ฟเวอร์ระหว่างรอ)"""
    text, count = scan.brew_upgrade(bool(body.get("apply")))
    return {"output": text, "outdated": count}


def api_health(_body):
    """ตรวจสุขภาพเครื่อง (อ่านอย่างเดียว) คืนรหัสข้อความให้หน้าเว็บแปลเอง"""
    return {"results": health.run_checks()}


def api_health_updates(_body):
    """ตรวจอัปเดตระบบ (ช้า จึงแยกจาก api_health และไม่ล็อกเซิร์ฟเวอร์ระหว่างรอ)"""
    return {"result": health.check_updates()}


def api_children(body):
    """รายการในโฟลเดอร์หนึ่งภายใน home เรียงจากใหญ่ไปเล็ก (ไม่ตามลิงก์ออกนอก home และอ่านอย่างเดียว)"""
    home = os.path.realpath(scan.HOME)
    path = os.path.realpath(body.get("path") or home)
    if (path != home and not path.startswith(home + os.sep)) or not os.path.isdir(path):
        raise ApiError("api.browse.not_allowed")
    sizes = scan.dir_sizes()    # ใช้ดัชนีจากการสแกนล่าสุดถ้ามี จะได้ไม่ต้องเดินโฟลเดอร์ซ้ำทุกคลิก
    rows = []
    for name in os.listdir(path):
        p = os.path.join(path, name)
        if is_link_path(p):
            continue
        try:
            st = os.lstat(p)
        except OSError:
            continue
        is_dir = os.path.isdir(p)
        if not is_dir:
            size = disk_bytes(st)
        elif sizes is not None:
            size = sizes.get(p, 0)      # โฟลเดอร์ที่ถูกข้ามตาม SKIP_DIRS หรือยกเว้นจะไม่อยู่ในดัชนี
        else:
            size = scan.scanned_dir_size(p)
        rows.append({"name": name, "path": p, "size": size, "is_dir": is_dir})
    rows.sort(key=lambda r: -r["size"])
    return {"path": path, "parent": os.path.dirname(path) if path != home else None,
            "items": [with_explain(r) for r in rows[:200]], "indexed": sizes is not None}


def api_reveal(body):
    """เปิด Finder ไปที่ไฟล์หรือโฟลเดอร์นั้น (เฉพาะใน home และมีอยู่จริง)"""
    path = body.get("path", "")
    if not scan.in_home(path) or not os.path.exists(path):
        return fail("api.reveal.not_allowed")
    reveal(path)
    return {"ok": True, "output": ""}


def api_overview_start(_body):
    """เริ่มวัดทั้งดิสก์ในเบื้องหลัง (ไม่ถือ LOCK งานอื่นจึงใช้ได้ระหว่างรอ)"""
    overview.start()
    return {"ok": True}


def api_overview_status(_body):
    return overview.status()


def api_overview_cancel(_body):
    overview.cancel()
    return {"ok": True}


def api_overview_children(body):
    try:
        return overview.children(body.get("path"))
    except ValueError:
        raise ApiError("api.overview.not_allowed")
    except InterruptedError:
        raise ApiError("api.overview.superseded")      # มีการเจาะใหม่แทนที่ หน้าเว็บทิ้งคำตอบนี้อยู่แล้ว


def annotate_outside_lock(items):
    """เติมข้อมูล clone ของ APFS นอก LOCK (เดินไฟล์ทุกไฟล์ในโฟลเดอร์ได้นาน API อื่นไม่ต้องรอ)

    คืน (แถวที่เติมแล้ว, แถวที่ควรบันทึก) แถวที่ควรบันทึกไม่รวมที่หายไประหว่างคำนวณ
    เพราะอาจถูกย้ายไปถังขยะและตัดออกจากผลสแกนแล้ว บันทึกกลับเข้าไปจะทำให้มันโผล่มาอีก
    """
    existed = {x["path"] for x in items if os.path.lexists(x["path"])}
    items = clones.annotate(items)
    gone = {p for p in existed if not os.path.lexists(p)}
    return items, [x for x in items if x["path"] not in gone]


def api_duplicates(_body):
    """คืนรายการไฟล์ซ้ำแบบแบน ทุกแถวมี group และ keep (true = ฉบับที่เก็บไว้ ย้ายไม่ได้)"""
    atimes = {}
    with LOCK:
        groups = scan.find_duplicates(atimes, scan.cached_rows())
        items = []
        for gi, (size, paths) in enumerate(groups):
            keep = scan.keeper(paths)
            items += [{**item(size, p, atimes.get(p)), "keep": p == keep, "group": gi} for p in paths]
    items, keep_rows = annotate_outside_lock(items)
    with LOCK:
        scan.remember_duplicates("duplicates", keep_rows)     # แผนคืนพื้นที่ใช้ผลนี้ได้
    return {"items": [with_explain(x) for x in items]}


def api_folder_duplicates(_body):
    """โฟลเดอร์ซ้ำแบบแบน ทุกแถวมี group และ keep (true = ฉบับที่เก็บไว้ ย้ายไม่ได้)"""
    with LOCK:
        groups = scan.find_folder_duplicates(scan.cached_rows())
        items = []
        for gi, (size, paths, keep) in enumerate(groups):
            items += [{**item(size, p), "kind": "folder", "keep": p == keep, "group": gi} for p in paths]
    items, keep_rows = annotate_outside_lock(items)
    with LOCK:
        scan.remember_duplicates("folder_duplicates", keep_rows)
    return {"items": [with_explain(x) for x in items]}


def api_snapshot_delete(body):
    """ย้าย snapshot หนึ่งไฟล์ไปถังขยะ (รายงาน .md/.csv ไม่ถูกลบ)"""
    name = body.get("snapshot")
    if name not in {s["name"] for s in scan.list_snapshots()}:
        raise ApiError("api.snapshot.not_found")
    ok, output = capture_result(scan.move_to_trash, [str(scan.SNAP_DIR / name)], "snapshot")
    return {"ok": bool(ok), "output": output}


# การ์ดในหน้าเว็บที่ส่งรายการมาลบ (บันทึกเป็นแหล่งที่มาในประวัติการย้ายไปถังขยะ)
WEB_SOURCES = ("cache", "large", "duplicate", "folder_duplicate")


def api_trash_log(_body):
    """ประวัติการย้ายไปถังขยะ ใหม่สุดก่อน พร้อมสถานะสดของแต่ละรายการ (ดูอย่างเดียว)"""
    return {"batches": ledger.batches(), "reclaimed_total": ledger.reclaimed_total()}


def api_reclaimed(_body):
    """ยอด "คืนพื้นที่ไปแล้ว" สำหรับหัวหน้าเว็บ (ไม่ตรวจสถานะสดของทุกรายการ จึงเรียกได้บ่อย)"""
    return {"reclaimed_total": ledger.reclaimed_total()}


def api_restore(body):
    """ย้ายรายการจากประวัติกลับที่เดิม ids เป็น id ของกลุ่มหรือของรายการ คืนผลรายตัว"""
    ids = body.get("ids")
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
        return fail("api.restore.none_selected")
    results, output = capture_result(scan.restore, ids)
    scan.clear_index()      # รายการที่กลับมาต้องถูกนับในการเรียกดูโฟลเดอร์ครั้งถัดไป
    return {"results": results, "restored": sum(s == "restored" for s in results.values()), "output": output}


def api_trash(body):
    paths = body.get("paths") or []
    if not paths:
        return fail("api.trash.none_selected")
    personal = [p for p in paths if scan.holds_personal(p)]
    if personal and not body.get("confirm_personal"):     # ข้อมูลส่วนตัวต้องผ่านการยืนยันเพิ่มในหน้าเว็บก่อน
        return {**fail("api.trash.personal_unconfirmed", n=len(personal)), "personal": personal}
    source = body.get("source") if body.get("source") in WEB_SOURCES else "unknown"
    ok, output = capture_result(scan.move_to_trash, paths, source)
    scan.clear_index()      # ไฟล์ที่ย้ายไปแล้วต้องไม่ค้างในดัชนี
    if ok:
        with LOCK:
            scan.prune_last_scan(paths)     # รีเฟรชหน้าแล้วรายการที่ย้ายไปแล้วต้องไม่กลับมา
    return {"ok": bool(ok), "output": output or tr("api.trash.done")}


ROUTES = {
    "/api/scan": api_scan,
    "/api/last": api_last,
    "/api/plan": api_plan,
    "/api/plan_apply": api_plan_apply,
    "/api/plan_tools": api_plan_tools,
    "/api/plan_tools_run": api_plan_tools_run,
    "/api/settings": api_settings,
    "/api/exclude": api_exclude,
    "/api/report": api_report,
    "/api/snapshots": api_snapshots,
    "/api/diff": api_diff,
    "/api/folder_duplicates": api_folder_duplicates,
    "/api/tools": api_tools,
    "/api/brew_upgrade": api_brew_upgrade,
    "/api/weekly": api_weekly,
    "/api/snapshot_delete": api_snapshot_delete,
    "/api/health": api_health,
    "/api/health_updates": api_health_updates,
    "/api/trash": api_trash,
    "/api/trash_log": api_trash_log,
    "/api/restore": api_restore,
    "/api/reclaimed": api_reclaimed,
    "/api/reveal": api_reveal,
    "/api/duplicates": api_duplicates,
    "/api/children": api_children,
    "/api/overview_start": api_overview_start,
    "/api/overview_status": api_overview_status,
    "/api/overview_cancel": api_overview_cancel,
    "/api/overview_children": api_overview_children,
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/":
            return self._serve_static("index.html")
        if self.path.startswith("/static/"):
            return self._serve_static(self.path[len("/static/"):])
        self._send(404, b"not found", "text/plain")

    def _serve_static(self, rel):
        target = (STATIC_DIR / rel).resolve()
        if not target.is_relative_to(STATIC_DIR) or not target.is_file():
            return self._send(404, b"not found", "text/plain")
        ctype = MIME.get(target.suffix, "application/octet-stream")
        self._send(200, target.read_bytes(), ctype)

    def _from_own_page(self):
        """คำขอมาจากหน้าเว็บของเซิร์ฟเวอร์นี้หรือไม่

        Host กัน DNS rebinding, Origin กันเว็บอื่นที่เปิดในเบราว์เซอร์
        และบังคับ application/json เพราะเว็บอื่นส่ง text/plain หรือ form มาได้โดยเบราว์เซอร์ไม่ถามก่อน
        """
        hosts = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
        host = self.headers.get("Host")
        origin = self.headers.get("Origin")
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        return (host in hosts
                and (origin is None or origin in {f"http://{h}" for h in hosts})
                and ctype == "application/json")

    def do_POST(self):
        if not self._from_own_page():
            result = {"error": tr("error.forbidden"), "code": "error.forbidden", "vars": {}}
            return self._send(403, json.dumps(result, ensure_ascii=False).encode("utf-8"),
                              "application/json; charset=utf-8")
        scan.forget_installed_apps()                # ป้าย "ไม่พบแอป" อ่านแอปใหม่ทุกคำขอ
        length = int(self.headers.get("Content-Length", 0))
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
            set_lang(body.pop("lang", None))        # ภาษาของคำขอนี้ ไม่ให้ปนเข้าไปในข้อมูลของ route
            route = ROUTES.get(self.path)
            if route is None:
                result, code = {"error": tr("error.not_found"), "code": "error.not_found", "vars": {}}, 404
            else:
                result, code = route(body), 200
        except ApiError as e:
            result, code = {"error": tr(e.code, **e.vars), "code": e.code, "vars": e.vars}, 400
        except Exception as e:  # ข้อผิดพลาดที่ไม่คาดคิด: ส่งข้อความกลาง (แปลแล้ว) ส่วนรายละเอียดอยู่ใน detail
            result, code = {"error": tr("error.internal"), "code": "error.internal", "vars": {}, "detail": str(e)}, 500
        self._send(code, json.dumps(result, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")


def main():
    set_lang(os.environ.get("STORAGECHECK_LANG"))       # ภาษาของข้อความในเทอร์มินัล (หน้าเว็บส่งภาษามากับแต่ละคำขอ)
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    url = f"http://127.0.0.1:{PORT}/"
    print(tr("cli.gui_open", url=url))
    threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n" + tr("cli.gui_closed"))
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
