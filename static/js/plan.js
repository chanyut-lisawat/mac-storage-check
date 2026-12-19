/* หน้าต่างคืนพื้นที่: พิมพ์เป้า ดูแผนจากผลสแกนล่าสุด เรียงจากเสี่ยงน้อยไปมาก
   ติ๊กเลือกได้ทั้งขั้นหรือทีละรายการ แล้วย้ายที่เลือกไปถังขยะเป็นกลุ่มเดียว */

import { $, esc, fmt, shortPath, setBusy } from "./dom.js";
import { api } from "./api.js";
import { alertBox, confirmBox } from "./dialog.js";
import { refreshReclaimed } from "./reclaimed.js";
import { openSheet } from "./sheet.js";
import { runScan, loadLast } from "./scan.js";
import { state } from "./state.js";
import { riskBadge, explainText } from "./labels.js";
import { t, locale, onLangChange } from "./i18n.js";

let result = null;      // แผนล่าสุด เก็บไว้วาดใหม่เมื่อเปลี่ยนภาษา
let error = null;
let goalGb = "";
let chosen = new Set();  // path ที่ติ๊กไว้ เริ่มจากที่แผนเลือก

const pct = (part, whole) => Math.min(100, whole > 0 ? (part / whole) * 100 : 0);

function row(x, selectable) {
  const txt = explainText(x);
  const picked = selectable && chosen.has(x.path);
  const mark = selectable
    ? `<input type="checkbox" class="plan-pick" data-path="${esc(x.path)}"${picked ? " checked" : ""} aria-label="${esc(shortPath(x.path))}">`
    : `<span class="plan-mark" aria-hidden="true"></span>`;
  return `
    <div class="plan-item${picked ? " picked" : ""}">
      ${mark}
      <span class="sz" ${x.counted != null && x.counted < x.size ? `title="${esc(t("plan.counted_part", { size: fmt(x.size) }))}"` : ""}>${fmt(x.counted ?? x.size)}</span>
      <span class="name">${esc(shortPath(x.path).split("/").pop())}
        <small>${esc(shortPath(x.path))} · ${esc(t(`plan.source.${x.source}`))}</small>
        ${riskBadge(x)}
        ${txt ? `<small class="plan-what">${esc(txt.what)}</small>` : ""}
      </span>
    </div>`;
}

/* ยอดตามที่ติ๊กอยู่: ขั้นนี้ และสะสมถึงขั้นนี้ (รายการใต้โฟลเดอร์ที่ติ๊กแล้วไม่นับซ้ำ) */
function stepSums() {
  const top = new Set(picked().map(x => x.path));
  let cumulative = 0;
  return result.steps.map(s => {
    const subtotal = s.items.filter(x => top.has(x.path)).reduce((a, x) => a + x.size, 0);
    cumulative += subtotal;
    return { subtotal, cumulative };
  });
}

function step(s, target, i, sums) {
  const all = s.items.length && s.items.every(x => chosen.has(x.path));
  return `
    <section class="plan-step">
      <h3><label><input type="checkbox" class="plan-pick-step" data-step="${i}"${all ? " checked" : ""} title="${esc(t("plan.pick_step"))}">
        ${esc(t(`risk.${s.risk}`))}</label> <span>${esc(t("plan.step_sum", { size: fmt(sums.subtotal), total: fmt(sums.cumulative) }))}</span></h3>
      <div class="meter"><span style="width:${pct(sums.cumulative, target)}%"></span></div>
      ${s.items.map(x => row(x, true)).join("")}
    </section>`;
}

const inside = (p, folder) => p === folder || p.startsWith(folder.replace(/\/$/, "") + "/");

/* รายการที่ติ๊กไว้ โดยตัดตัวที่อยู่ใต้โฟลเดอร์ที่ติ๊กแล้ว (ไปพร้อมโฟลเดอร์ ไม่นับซ้ำ) */
function picked() {
  const items = result.steps.flatMap(s => s.items).filter(x => chosen.has(x.path));
  return items.filter(x => !items.some(o => o.path !== x.path && inside(x.path, o.path)));
}

function applyBar() {
  const items = picked();
  const size = items.reduce((a, x) => a + x.size, 0);
  return `<div class="plan-apply">
      <button class="btn" type="button" id="plan-apply"${items.length ? "" : " disabled"}>
        ${esc(items.length ? t("plan.apply", { n: items.length, size: fmt(size) }) : t("plan.apply_none"))}</button>
      <p class="note">${esc(t("plan.apply_note"))}</p></div>`;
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
  return summary(p) + `<p class="note">${esc(t("plan.view_only"))}</p>` +
    (sums => p.steps.map((s, i) => step(s, p.target, i, sums[i])).join(""))(stepSums()) + manual + (p.steps.length ? applyBar() : "");
}

function render() {
  $("sheet-text").innerHTML = `
    <form class="plan-goal" id="plan-form">
      <label>${esc(t("plan.goal"))} <input type="number" id="plan-gb" min="0.1" step="any" value="${esc(goalGb)}" placeholder="20"> GB</label>
      <button class="btn" type="submit">${esc(t("plan.make"))}</button>
    </form>
    <div id="plan-body"></div>`;
  $("plan-form").onsubmit = (e) => { e.preventDefault(); makePlan(); };
  renderBody();
}

/* วาดเฉพาะส่วนแผน (ติ๊กเลือกแล้วช่องเป้าและตำแหน่งที่เลื่อนอยู่ไม่ถูกรีเซ็ต) */
function renderBody() {
  $("plan-body").innerHTML = body();
  document.querySelectorAll("#plan-body .plan-pick").forEach(b => {
    b.onchange = () => { b.checked ? chosen.add(b.dataset.path) : chosen.delete(b.dataset.path); renderBody(); };
  });
  document.querySelectorAll("#plan-body .plan-pick-step").forEach(b => {
    b.onchange = () => {
      result.steps[+b.dataset.step].items.forEach(x => b.checked ? chosen.add(x.path) : chosen.delete(x.path));
      renderBody();
    };
  });
  const apply = $("plan-apply");
  if (apply) apply.onclick = applyPlan;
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
    else {
      result = r;
      chosen = new Set((r.steps || []).flatMap(s => s.selected));
    }
  } catch (e) {
    error = t("error.with_message", { message: e.message });
  }
  if (state.sheet === planSheet) render();
}

function resultText(r) {
  const byPath = (paths) => paths.map(p => p.split("/").pop());
  const lines = [t("plan.apply_done", { n: r.moved.length, expected: fmt(r.expected),
                                         before: fmt(r.free_before), after: fmt(r.free_after) })];
  if (r.skipped.length) {
    lines.push("", t("plan.apply_skipped", { n: r.skipped.length }));
    r.skipped.forEach(s => lines.push(`• ${byPath([s.path])[0]}: ${t(`plan.skip.${s.reason}`)}`));
  }
  lines.push("", t("plan.apply_note"));
  return lines.join("\n");
}

async function applyPlan() {
  const items = picked();
  if (!items.length) return;
  const vars = { n: items.length, size: fmt(items.reduce((a, x) => a + x.size, 0)) };
  const ok = await confirmBox(t("plan.apply_confirm", vars),
    { title: t("common.move_to_trash"), confirmLabel: t("common.move_to_trash"), danger: true });
  if (!ok) return;
  setBusy(true, t("plan.apply_busy", vars));
  let r = null;
  try {
    r = await api("/api/plan_apply", { paths: items.map(x => x.path) });
  } catch (e) {
    await alertBox(t("error.with_message", { message: e.message }), { title: t("plan.apply_failed_title"), tone: "error" });
  } finally {
    setBusy(false);
  }
  if (!r) return;
  if (r.ok) {
    refreshReclaimed();
    loadLast();         // การ์ดและรายการในหน้าหลักต้องไม่มีสิ่งที่ย้ายไปแล้ว
    await alertBox(resultText(r), { title: t("plan.apply_done_title"), tone: r.skipped.length ? "warn" : "ok" });
  } else {
    const why = (r.skipped || []).map(s => `• ${s.path.split("/").pop()}: ${t(`plan.skip.${s.reason}`)}`);
    await alertBox([r.message, r.output, ...why].filter(Boolean).join("\n"), { title: t("plan.apply_failed_title"), tone: "warn" });
  }
  if (state.sheet === planSheet) makePlan();      // ผลสแกนถูกตัดรายการที่ย้ายแล้ว แผนใหม่จึงไม่มีรายการเดิม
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
