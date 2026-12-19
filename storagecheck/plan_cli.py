"""คำสั่ง CLI plan <ขนาด>: แสดงแผนคืนพื้นที่ และย้ายรายการที่แผนเลือกไปถังขยะเมื่อใส่ --yes"""

import math
import re
import shutil

from datetime import datetime

from . import history, safety
from .i18n import tr
from .plan import STALE_DAYS, candidates, covered, is_stale, plan, vet
from .safety import risk_label
from .util import gb


UNITS = {"gb": 1024 ** 3, "mb": 1024 ** 2}    # หน่วยเดียวกับที่ CLI แสดงผล (gb() ใช้ฐาน 1024)


def parse_size(text):
    """ขนาดเป้าจาก CLI เช่น 20GB, 1.5 gb, 500MB หรือตัวเลขเปล่า (GB) คืนไบต์ หรือ None ถ้ารูปแบบผิดหรือไม่มากกว่า 0"""
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(gb|mb)?\s*", text or "", flags=re.I)
    if not m:
        return None
    value = float(m.group(1)) * UNITS[(m.group(2) or "gb").lower()]
    return int(value) if math.isfinite(value) and value >= 1 else None


def _print_plan(p, data):
    size = lambda n: gb(n).strip()
    head = (tr("plan.short", size=size(p["selected_total"]), target=size(p["target"]), missing=size(p["shortfall"]))
            if p["shortfall"] > 0 else tr("plan.enough", size=size(p["selected_total"]), target=size(p["target"])))
    print("\n" + tr("plan.cli.header", target=size(p["target"])))
    print(head)
    print(tr("plan.from_scan", time=str(data.get("time", "–")).replace("T", " ")[:16]))
    if is_stale(data.get("time"), datetime.now()):
        print(tr("plan.stale", n=STALE_DAYS))
    for step in p["steps"]:
        print(f"\n[{risk_label(step['risk'])}]  "
              + tr("plan.step_sum", size=size(step["subtotal"]), total=size(step["cumulative"])))
        picked = set(step["selected"])
        for x in step["items"]:
            mark = "✓" if x["path"] in picked else " "
            source = tr(f"plan.source.{x['source']}")
            print(f"  {mark} {gb(x.get('counted', x['size']))}  {x['path']}  ({source})")
    if p["manual"]:
        print(f"\n[{tr('plan.manual')}]  {tr('plan.manual_note')}")
        for x in p["manual"]:
            print(f"    {gb(x['size'])}  {x['path']}")
    print("\n" + tr("plan.cli.tools_note"))


def mode_plan(size_text, apply):
    """คำสั่ง CLI plan <ขนาด>: แสดงแผนจากผลสแกนล่าสุด ใส่ --yes ย้ายรายการที่แผนเลือก (✓) ไปถังขยะเป็นกลุ่มเดียว

    คำสั่งล้าง cache ที่ย้อนกลับไม่ได้ไม่ทำจากโหมดนี้ (ใช้โหมด tools) คืน False เมื่อไม่ได้ทำตามที่ขอ
    """
    target = parse_size(size_text)
    if target is None:
        print(tr("plan.cli.bad_size", text=size_text))
        return False
    data = history.load_last_scan()
    if data is None:
        print(tr("plan.no_scan"))
        return False
    items = candidates(data)
    p = plan(target, items)
    _print_plan(p, data)
    selected = [path for step in p["steps"] for path in step["selected"]]
    if not apply:
        print("\n" + tr("plan.cli.dry_run"))
        return True
    if is_stale(data.get("time"), datetime.now()):      # --yes ไม่มีการยืนยันอีกรอบ จึงไม่ทำจากผลสแกนเก่า
        print("\n" + tr("plan.cli.stale_refused", n=STALE_DAYS))
        return False
    if not selected:
        print("\n" + tr("plan.cli.nothing"))
        return True
    ok, skipped = vet(selected, items)
    for s in skipped:
        why = tr(f"plan.skip.{s['reason']}")
        print(f"  {tr('plan.cli.skipped')} {s['path']}: {why}")
    if not ok:
        print(tr("api.plan_apply.nothing_left"))
        return False
    free_before = shutil.disk_usage(safety.HOME).free
    if not safety.move_to_trash(ok, "plan"):
        return False
    history.prune_last_scan(covered(ok, items))
    free_after = shutil.disk_usage(safety.HOME).free
    print("\n" + tr("plan.cli.done", n=len(ok), before=gb(free_before).strip(), after=gb(free_after).strip()))
    print(tr("plan.apply_note"))
    return True
