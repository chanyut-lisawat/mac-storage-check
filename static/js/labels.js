/* ป้ายที่แสดงของรหัสประเภทไฟล์ (รหัสมาจาก gui.py: kind_of) ข้อความอยู่ใน static/locales */

import { t, getLang } from "./i18n.js";
import { esc } from "./html.js";

export function kindLabel(code) {
  return t(`kind.${code}`);
}

/* ป้ายของระดับความเสี่ยง (รหัสมาจาก safety.risk) */
export function riskLabel(code) {
  return t(`risk.${code}`);
}

/* ข้อความคำอธิบายของแถวตามภาษาปัจจุบัน (หรือ null ถ้าสมุดไม่รู้จัก) */
export function explainText(x) {
  return x.explain ? (x.explain.text[getLang()] || x.explain.text.th) : null;
}

/* ป้าย "แอปนี้ถูกลบไปแล้ว" เมื่อสมุดรู้จักแอปแต่ไม่พบในเครื่อง */
export function missingBadge(x) {
  if (!x.explain || !x.explain.app_missing) return "";
  return `<span class="app-missing" title="${esc(t("explain.app_missing_hint"))}">${esc(t("explain.app_missing"))}</span>`;
}

/* ป้ายความเสี่ยงและชื่อแอปแบบย่อ คำอธิบายเต็มอยู่ใน tooltip (ใช้ในแถวที่กดแล้วเข้าโฟลเดอร์) */
export function riskBadge(x) {
  if (!x.risk) return "";
  const txt = explainText(x);
  const tip = txt ? `${txt.what}\n${t("explain.loss")} ${txt.loss}` : t("explain.unknown");
  return `<span class="risk-inline" title="${esc(tip)}"><span class="risk risk-${esc(x.risk)}">${esc(riskLabel(x.risk))}</span>` +
    (x.explain ? ` <span class="app">${esc(x.explain.app)}</span>` : "") + missingBadge(x) + `</span>`;
}
