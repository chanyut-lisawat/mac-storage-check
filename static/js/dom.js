/* ตัวช่วยเกี่ยวกับ DOM และการจัดรูปแบบข้อความ */

import { alertBox } from "./dialog.js";
import { t } from "./i18n.js";

export { esc } from "./html.js";

export const $ = (id) => document.getElementById(id);

export const GB = 1024 ** 3;   // ฐาน 1024 เหมือน CLI (util.gb) จึงตรงกันทั้งสองที่
const MB = 1024 ** 2;

export function fmt(bytes) {
  if (!bytes) return "0 MB";
  if (bytes >= GB) return (bytes / GB).toFixed(1) + " GB";
  return Math.max(1, Math.round(bytes / MB)) + " MB";
}

/* พื้นที่ที่ได้คืนถ้าลบแถวนี้: reclaim เมื่อเซิร์ฟเวอร์บอกว่าใช้ block ร่วมกับไฟล์อื่น (clone ของ APFS) */
export const freed = (x) => x.reclaim ?? x.size;

let home = null;     // home จากเซิร์ฟเวอร์ (/api/settings) ใช้แทนรูปแบบ /Users/<ชื่อ> เมื่อรู้แล้ว

export function setHome(h) {
  home = h ? h.replace(/\/$/, "") : null;
}

export function shortPath(p) {
  if (home && (p === home || p.startsWith(home + "/"))) return "~" + p.slice(home.length);
  return p.replace(/^\/Users\/[^/]+/, "~");
}

/* เปิด/ปิดสถานะกำลังทำงาน: แถบลอยด้านล่างมองเห็นได้เสมอ แม้เปิดหน้าต่างรายการค้างอยู่ */
export function setBusy(on, text) {
  $("busy").hidden = !on;
  if (text) $("busy-text").textContent = text;
  $("scan-btn").disabled = on;
  document.querySelectorAll(".card .btn, .more .btn").forEach(b => b.disabled = on);
}

/* รันงานที่ใช้เวลานาน พร้อมแจ้งข้อผิดพลาดถ้ามี */
export async function job(text, fn) {
  setBusy(true, text);
  try { return await fn(); }
  catch (e) { await alertBox(t("error.with_message", { message: e.message }), { tone: "error", title: t("dialog.job_failed") }); }
  finally { setBusy(false); }
}
