/* บรรทัด "คืนพื้นที่ไปแล้ว X" ใต้หัวหน้าเว็บ: ยอดสะสมจากประวัติถังขยะ หักส่วนที่ย้ายกลับแล้ว */

import { $, fmt } from "./dom.js";
import { api } from "./api.js";
import { t, onLangChange } from "./i18n.js";

let total = 0;

function render() {
  const el = $("reclaimed");
  el.hidden = total <= 0;
  el.textContent = `${t("reclaimed.hero", { total: fmt(total) })} · ${t("reclaimed.note")}`;
}

/* อ่านยอดใหม่จากเซิร์ฟเวอร์ เรียกตอนเปิดหน้า และหลังย้ายไปถังขยะหรือย้ายกลับ */
export async function refreshReclaimed() {
  try {
    total = (await api("/api/reclaimed", {})).reclaimed_total || 0;
  } catch {
    return;     // แสดงยอดไม่ได้ไม่ควรขวางการใช้งานอื่น
  }
  render();
}

onLangChange(render);
