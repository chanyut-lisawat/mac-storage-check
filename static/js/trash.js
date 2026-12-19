/* ย้ายรายการที่เลือกไปถังขยะ (ผ่าน API ที่มีการตรวจเส้นทางฝั่งเซิร์ฟเวอร์) */

import { $, fmt, setBusy } from "./dom.js";
import { api } from "./api.js";
import { state } from "./state.js";
import { t } from "./i18n.js";
import { selectedPaths, renderList, updateSheetSum } from "./sheet.js";
import { renderCards } from "./cards.js";
import { alertBox, confirmBox } from "./dialog.js";
import { refreshReclaimed } from "./reclaimed.js";

/* ยืนยันอีกครั้งสำหรับข้อมูลส่วนตัว โดยแสดงชื่อรายการ (ลบแล้วหายถาวรเมื่อล้างถังขยะ) */
function confirmPersonal(paths) {
  const names = paths.slice(0, 5).map(p => `• ${p.split("/").pop()}`).join("\n");
  const more = paths.length > 5 ? `\n…` : "";
  return confirmBox(t("trash.personal_confirm", { n: paths.length }) + `\n\n${names}${more}`,
    { title: t("trash.personal_title"), confirmLabel: t("common.move_to_trash"), danger: true });
}

export async function trashSelected(afterRemove) {
  const paths = selectedPaths();
  if (!paths.length) return;
  const items = state.sheet.items().filter(x => paths.includes(x.path));
  const size = items.reduce((a, x) => a + x.size, 0);
  const vars = { n: paths.length, size: fmt(size) };
  let confirmed = false;

  const ok = await confirmBox(t("trash.confirm", vars),
    { title: t("common.move_to_trash"), confirmLabel: t("common.move_to_trash"), danger: true });
  if (!ok) return;
  const personal = items.filter(x => x.risk === "personal").map(x => x.path);
  if (personal.length) {
    if (!(await confirmPersonal(personal))) return;
    confirmed = true;
  }

  $("sheet-action").disabled = true;
  setBusy(true, t("trash.busy", vars));
  try {
    const source = state.sheet.source;
    let r = await api("/api/trash", { paths, confirm_personal: confirmed, source });
    // เซิร์ฟเวอร์ตรวจละเอียดกว่า (เช่นโฟลเดอร์ที่มีข้อมูลส่วนตัวข้างใน) ถ้าพบเพิ่มให้ยืนยันด้วยรายชื่อจากเซิร์ฟเวอร์แล้วลองใหม่
    if (!r.ok && r.code === "api.trash.personal_unconfirmed") {
      setBusy(false);
      if (!(await confirmPersonal(r.personal))) return;
      setBusy(true, t("trash.busy", vars));
      r = await api("/api/trash", { paths, confirm_personal: true, source });
    }
    if (!r.ok) {
      await alertBox(r.output, { title: t("trash.failed_title"), tone: "warn" });
      return;
    }
    afterRemove(paths);
    refreshReclaimed();
    renderList();
    renderCards();
    await alertBox(t("trash.done", vars), { title: t("trash.done_title"), tone: "ok" });
  } catch (e) {
    await alertBox(t("error.with_message", { message: e.message }), { title: t("trash.failed_title"), tone: "error" });
  } finally {
    setBusy(false);
    updateSheetSum();
  }
}
