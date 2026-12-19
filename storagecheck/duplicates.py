"""หาไฟล์ซ้ำและโฟลเดอร์ซ้ำ"""

import os
import sys

from .clones import files_under, split
from .config import HOME, SKIP_DIRS, TOP_N, dup_min_size, excluded_dirs
from .hashing import HashCache, _group_by_hash, hash_paths
from .i18n import tr
from .safety import is_never, move_to_trash
from .util import gb
from .walk import file_rows


def find_duplicates(atimes=None, rows=None):
    """คืนค่า [(ขนาดต่อไฟล์, [path, ...])] ของไฟล์ที่เนื้อหาเหมือนกันทุกไบต์

    ขั้นตอน: จัดกลุ่มตามขนาด -> hash 64 KB แรก -> hash ทั้งไฟล์ เพื่อให้ขั้นที่แพงทำน้อยที่สุด
    ถ้าส่ง atimes (dict) จะเก็บ atime ไว้ก่อนการ hash จะอ่านไฟล์
    """
    print(tr("cli.dups_finding"), file=sys.stderr)
    limit = dup_min_size()
    rows = file_rows() if rows is None else rows
    by_size, meta, seen_inodes = {}, {}, set()
    for p, size, _disk, atime, mtime, dev, ino in rows:
        if size < limit or is_never(p):
            continue
        key = (dev, ino)
        if key in seen_inodes:          # hard link ชี้ไปข้อมูลเดียวกัน ลบแล้วไม่คืนพื้นที่
            continue
        seen_inodes.add(key)
        if atimes is not None:
            atimes[p] = atime
        by_size.setdefault(size, []).append(p)
        meta[p] = (size, mtime)

    cache = HashCache()
    groups = []
    for size, paths in by_size.items():
        if len(paths) < 2:
            continue
        heads = hash_paths(paths, meta, True, cache)
        for same_head in _group_by_hash(paths, heads):
            if len(same_head) < 2:
                continue
            fulls = hash_paths(same_head, meta, False, cache)
            for same in _group_by_hash(same_head, fulls):
                if len(same) >= 2:
                    groups.append((size, sorted(same)))
    cache.save()
    groups.sort(key=lambda g: g[0] * (len(g[1]) - 1), reverse=True)
    return groups


def _mtime(path):
    """mtime ของไฟล์ หรือ -1 ถ้าไฟล์หายไประหว่างทาง (เช่นถูกย้ายหลังสร้างดัชนี) เพื่อไม่ให้ทั้งกลุ่มล้ม"""
    try:
        return os.path.getmtime(path)
    except OSError:
        return -1.0


def keeper(paths):
    """ฉบับที่แก้ไขล่าสุดในกลุ่มไฟล์ซ้ำ ซึ่งจะถูกเก็บไว้เสมอ"""
    return max(paths, key=_mtime)


def _walk_files(d, excluded):
    """ไฟล์ทั้งหมดใต้โฟลเดอร์ d โดยใช้กฎการข้ามเดียวกับดัชนีไฟล์"""
    out = []
    for root, dirs, names in os.walk(d, onerror=lambda e: None):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS and os.path.join(root, x) not in excluded]
        for name in names:
            p = os.path.join(root, name)
            if not os.path.islink(p):
                out.append(p)
    return out


def find_folder_duplicates(rows=None):
    """คืนค่า [(ขนาดรวมของโฟลเดอร์, [โฟลเดอร์ที่เนื้อหาเหมือนกัน], ฉบับที่เก็บไว้)]

    - โฟลเดอร์ที่มีรายการห้ามลบอยู่ข้างใน จะไม่ถูกนับ
    - รายงานเฉพาะโฟลเดอร์ระดับบนสุดของกลุ่ม โฟลเดอร์ที่อยู่ในกลุ่มซ้ำอื่นอยู่แล้วจะถูกข้าม
    - รวมค่าจากล่างขึ้นบนในรอบเดียว, คัดด้วยชื่อไฟล์และขนาดก่อน แล้วจึง hash เฉพาะที่เหลือ
    """
    print(tr("cli.fdups_finding"), file=sys.stderr)
    limit = dup_min_size()
    home = str(HOME)
    rows = file_rows() if rows is None else rows
    excluded = excluded_dirs()

    # ขั้นที่ 1: ค่าของไฟล์ที่อยู่ในโฟลเดอร์นั้นโดยตรง
    direct, bad_direct, meta = {}, set(), {}
    for p, fsize, _disk, _atime, fmtime, _dev, _ino in rows:
        meta[p] = (fsize, fmtime)
        d = os.path.dirname(p)
        if is_never(p):
            bad_direct.add(d)
            continue
        acc = direct.setdefault(d, [0, 0, 0.0])
        acc[0] += 1
        acc[1] += fsize
        acc[2] = max(acc[2], fmtime)

    # ขั้นที่ 2: เพิ่มโฟลเดอร์บรรพบุรุษทั้งหมด แล้วรวมค่าจากลึกที่สุดขึ้นไปหาพ่อแม่ในรอบเดียว
    dirs = set()
    for d in list(direct) + list(bad_direct):
        while d.startswith(home + os.sep) and d not in dirs:
            dirs.add(d)
            d = os.path.dirname(d)
    count, size, mtime, bad = {}, {}, {}, set()
    for d in dirs:
        count[d], size[d], mtime[d] = direct.get(d, [0, 0, 0.0])
        if d in bad_direct:
            bad.add(d)
    for d in sorted(dirs, key=lambda x: x.count(os.sep), reverse=True):
        parent = os.path.dirname(d)
        if parent not in dirs:
            continue
        count[parent] += count[d]
        size[parent] += size[d]
        mtime[parent] = max(mtime[parent], mtime[d])
        if d in bad:
            bad.add(parent)

    candidates = [d for d in dirs if d not in bad and size[d] >= limit and not is_never(d)]
    by_shape = {}
    for d in candidates:
        by_shape.setdefault((count[d], size[d]), []).append(d)

    # ขั้นที่ 3: คัดด้วยชื่อไฟล์และขนาดก่อน ถ้าไม่ตรงก็ไม่ต้อง hash
    cache = HashCache()
    fp_groups = []
    for members in by_shape.values():
        if len(members) < 2:
            continue
        lists = {d: _walk_files(d, excluded) for d in members}
        by_sig = {}
        for d in members:
            sig = tuple(sorted((os.path.relpath(p, d), meta[p][0]) for p in lists[d] if p in meta))
            by_sig.setdefault(sig, []).append(d)
        for same_sig in by_sig.values():
            if len(same_sig) < 2:
                continue
            # ขั้นที่ 4: hash เฉพาะโฟลเดอร์ที่ผ่านการคัดด้วยชื่อและขนาดแล้ว
            paths = [p for d in same_sig for p in lists[d] if p in meta]
            hashes = hash_paths(paths, meta, False, cache)
            by_fp = {}
            for d in same_sig:
                names = [p for p in lists[d] if p in meta]
                if any(p not in hashes for p in names):
                    continue
                fp = tuple(sorted((os.path.relpath(p, d), hashes[p]) for p in names))
                by_fp.setdefault(fp, []).append(d)
            fp_groups += [g for g in by_fp.values() if len(g) >= 2]
    cache.save()

    # ตัดโฟลเดอร์ที่มีบรรพบุรุษอยู่ในกลุ่มซ้ำอื่นแล้ว เพื่อไม่ให้รายงานซ้ำซ้อน
    in_groups = {d for g in fp_groups for d in g}

    def has_group_ancestor(d):
        a = os.path.dirname(d)
        while a.startswith(home + os.sep):
            if a in in_groups:
                return True
            a = os.path.dirname(a)
        return False

    out = []
    for g in fp_groups:
        top = [d for d in g if not has_group_ancestor(d)]
        if len(top) >= 2:
            keep = max(top, key=lambda d: mtime[d])
            out.append((size[top[0]], sorted(top), keep))
    out.sort(key=lambda r: r[0] * (len(r[1]) - 1), reverse=True)
    return out


DUP_KEYS = {"none": "cli.dups_none", "header": "cli.dups_header", "plan": "cli.dups_plan", "moved": "cli.dups_moved"}
FOLDER_DUP_KEYS = {"none": "cli.fdups_none", "header": "cli.fdups_header", "plan": "cli.fdups_plan",
                   "moved": "cli.fdups_moved"}


def _report_and_apply(groups, keys, apply):
    """แสดงกลุ่มซ้ำและแผนลบ แล้วย้ายไปถังขยะเมื่อ apply=True ใช้ร่วมกันทั้งไฟล์ซ้ำและโฟลเดอร์ซ้ำ

    groups = [(ขนาดต่อรายการ, [path, ...], ฉบับที่เก็บไว้)]
    keys = DUP_KEYS หรือ FOLDER_DUP_KEYS ข้อความที่ต่างกันระหว่างไฟล์กับโฟลเดอร์
    """
    if not groups:
        print(tr(keys["none"], min=dup_min_size() // 1024**2))
        return

    # ยอดที่คืนได้จริงของแต่ละกลุ่ม: สำเนาที่เป็น clone ของ APFS ใช้พื้นที่ร่วมกัน ลบแล้วได้คืนน้อยกว่าขนาดไฟล์
    sums = [[sum(x) for x in split([files_under(p) for p in paths if p != keep])] for _, paths, keep in groups]
    print("\n" + tr(keys["header"], n=len(groups), reclaim=gb(sum(got for got, _ in sums)).strip()))
    for (size, paths, keep), (got, full) in zip(groups[:TOP_N], sums):
        print("\n" + tr("cli.dups_group", size=gb(size), count=len(paths), reclaim=gb(got).strip()))
        if got < full:
            print(tr("cli.dups_shared", reclaim=gb(got).strip()))
        for p in paths:
            print(f"  {p}" + (f"  {tr('cli.dups_keep')}" if p == keep else ""))
    if len(groups) > TOP_N:
        print("\n" + tr("cli.dups_more", n=len(groups) - TOP_N))

    to_remove = [p for _, paths, keep in groups for p in paths if p != keep]
    print("\n" + tr(keys["plan"], n=len(to_remove)))
    if not apply:
        print(tr("cli.dups_dry_run"))
        return
    if move_to_trash(to_remove, "cli"):
        print(tr(keys["moved"], n=len(to_remove)))


def mode_duplicates(apply):
    groups = [(size, paths, keeper(paths)) for size, paths in find_duplicates()]
    _report_and_apply(groups, DUP_KEYS, apply)


def mode_folder_duplicates(apply):
    _report_and_apply(find_folder_duplicates(), FOLDER_DUP_KEYS, apply)
