/* หน้าต่างคืนพื้นที่: พิมพ์เป้า แล้วดูแผนจากผลสแกนล่าสุด เรียงจากเสี่ยงน้อยไปมาก (ดูอย่างเดียว ยังไม่ลบ) */

import { $, esc, fmt, shortPath } from "./dom.js";
import { api } from "./api.js";
import { openSheet } from "./sheet.js";
import { runScan } from "./scan.js";
import { state } from "./state.js";
import { riskBadge, explainText } from "./labels.js";
import { t, locale, onLangChange } from "./i18n.js";

let result = null;      // แผนล่าสุด เก็บไว้วาดใหม่เมื่อเปลี่ยนภาษา
let error = null;
let goalGb = "";

const pct = (part, whole) => Math.min(100, whole > 0 ? (part / whole) * 100 : 0);

function row(x, picked) {
  const txt = explainText(x);
  return `
    <div class="plan-item${picked ? " picked" : ""}">
      <span class="plan-mark" aria-hidden="true">${picked ? "✓" : ""}</span>
      <span class="sz" ${x.counted != null && x.counted < x.size ? `title="${esc(t("plan.counted_part", { size: fmt(x.size) }))}"` : ""}>${fmt(x.counted ?? x.size)}</span>
      <span class="name">${esc(shortPath(x.path).split("/").pop())}
        <small>${esc(shortPath(x.path))} · ${esc(t(`plan.source.${x.source}`))}</small>
        ${riskBadge(x)}
        ${txt ? `<small class="plan-what">${esc(txt.what)}</small>` : ""}
      </span>
    </div>`;
}

function step(s, target) {
  const picked = new Set(s.selected);
  return `
    <section class="plan-step">
      <h3>${esc(t(`risk.${s.risk}`))} <span>${esc(t("plan.step_sum", { size: fmt(s.subtotal), total: fmt(s.cumulative) }))}</span></h3>
      <div class="meter"><span style="width:${pct(s.cumulative, target)}%"></span></div>
      ${s.items.map(x => row(x, picked.has(x.path))).join("")}
    </section>`;
}

function summary(p) {
  const when = p.scan_time ? new Date(p.scan_time).toLocaleString(locale(), { dateStyle: "medium", timeStyle: "short" }) : "–";
  const head = p.shortfall > 0
    ? t("plan.short", { size: fmt(p.selected_total), target: fmt(p.target), missing: fmt(p.shortfall) })
    : t("plan.enough", { size: fmt(p.selected_total), target: fmt(p.target) });
  const unchecked = ["duplicates", "folder_duplicates"].filter(k => p.searched && !p.searched[k]);
  const hint = unchecked.length
    ? `<p class="note">${esc(t("plan.unchecked", { what: unchecked.map(k => t(`plan.unchecked.${k}`)).join(t("plan.and")) }))}</p>`
    : "";
  const stale = p.stale
    ? `<p class="plan-stale">${esc(t("plan.stale", { n: p.stale_days }))} <button class="btn quiet" type="button" id="plan-rescan">${esc(t("plan.rescan"))}</button></p>`
    : "";
  return `<p class="plan-summary${p.shortfall > 0 ? " short" : ""}">${esc(head)}</p>
    <p class="note">${esc(t("plan.from_scan", { time: when }))}</p>${stale}${hint}`;
}

function body() {
  if (error) return `<div class="empty">${esc(error)}</div>`;
  if (!result) return "";
  if (result.scanned === false) return `<div class="empty">${esc(t("plan.no_scan"))}</div>`;
  const p = result;
  if (!p.steps.length && !p.manual.length) return `<div class="empty">${esc(t("plan.empty"))}</div>`;
  const manual = p.manual.length ? `
    <section class="plan-step">
      <h3>${esc(t("plan.manual"))}</h3>
      <p class="note">${esc(t("plan.manual_note"))}</p>
      ${p.manual.map(x => row(x, false)).join("")}
    </section>` : "";
  return summary(p) + p.steps.map(s => step(s, p.target)).join("") + manual +
    `<p class="note">${esc(t("plan.view_only"))}</p>`;
}

function render() {
  $("sheet-text").innerHTML = `
    <form class="plan-goal" id="plan-form">
      <label>${esc(t("plan.goal"))} <input type="number" id="plan-gb" min="0.1" step="any" value="${esc(goalGb)}" placeholder="20"> GB</label>
      <button class="btn" type="submit">${esc(t("plan.make"))}</button>
    </form>
    <div id="plan-body">${body()}</div>`;
  $("plan-form").onsubmit = (e) => { e.preventDefault(); makePlan(); };
  const rescan = $("plan-rescan");
  if (rescan) rescan.onclick = async () => {
    await runScan();
    if (state.sheet === planSheet) makePlan();
  };
}

async function makePlan() {
  goalGb = $("plan-gb").value.trim();
  const gb = Number(goalGb);
  error = null;
  result = null;
  if (!goalGb || !Number.isFinite(gb) || gb <= 0) {
    error = t("plan.bad_goal");
    return render();
  }
  $("plan-body").innerHTML = `<div class="empty">${esc(t("plan.loading"))}</div>`;
  try {
    const r = await api("/api/plan", { target_bytes: Math.round(gb * 1e9) });   // GB แบบทศนิยม ตรงกับที่ fmt แสดง
    if (r.ok === false) error = r.message;
    else result = r;
  } catch (e) {
    error = t("error.with_message", { message: e.message });
  }
  if (state.sheet === planSheet) render();
}

/* เปิดแผนพร้อมเป้า (ไบต์) แล้วจัดแผนทันที ใช้จากการ์ดพื้นที่ว่างในหน้าสุขภาพเครื่อง */
export function openPlanFor(bytes) {
  goalGb = String(Math.ceil(bytes / 1e8) / 10);       // GB ทศนิยม ปัดขึ้น 0.1 ให้ได้ไม่ต่ำกว่าเป้า
  openSheet(planSheet);
  makePlan();
}

export const planSheet = {
  title: () => t("plan.title"),
  sub: () => t("plan.sub"),
  mode: "text",
  load: () => {
    result = null;
    error = null;
    render();
    $("plan-gb").focus();
  },
};

onLangChange(() => { if (state.sheet === planSheet) render(); });
