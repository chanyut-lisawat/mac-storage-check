"""ส่วนที่ผูกกับระบบปฏิบัติการ: ตอนนี้รองรับเฉพาะ macOS"""

import sys

from ..i18n import tr


if sys.platform == "darwin":
    from .macos import APP_DIRS, CACHE, DATA_ROOT, NEVER, TRASH_DIRS, bundle_ids, clone_info, disk_bytes, disk_facts, is_dataless, rename_excl, is_link, is_link_path, reveal, trash
else:
    raise RuntimeError(tr("cli.unsupported_platform", name=sys.platform))
