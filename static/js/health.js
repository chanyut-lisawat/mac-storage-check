/* หน้าต่างสุขภาพเครื่อง: อ่านสถานะอย่างเดียว ไม่มีปุ่มแก้ไขใด ๆ และไม่ต้องสแกนก่อน */

import { $, esc } from "./dom.js";
import { api } from "./api.js";
import { state } from "./state.js";
import { t, onLangChange } from "./i18n.js";
import { openPlanFor } from "./plan.js";

const ICON = { ok: "🟢", warn: "🟡", bad: "🔴", unknown: "⚪" };
let results = null;     // เก็บผลล่าสุดไว้วาดใหม่เมื่อเปลี่ยนภาษา
let updates = null;     // ผลตรวจอัปเดต (null = ยังไม่ได้ตรวจ) 
let checking = false;

const row = (r) => `
    <div class="health-row ${esc(r.status)}">
      <span class="health-icon" aria-hidden="true">${ICON[r.status]}</span>
      <div class="health-main">
        <strong>${esc(t(`health.name.${r.id}`))}</strong>
        <span>${esc(t(r.key, r.vars))}</span>
        ${r.hint ? `<span class="health-hint">${esc(t(r.hint))}</span>` : ""}
        ${r.reclaim_bytes > 0 ? `<button class="btn quiet health-plan" type="button" data-bytes="${esc(String(r.reclaim_bytes))}">${esc(t("health.plan_btn", { pct: r.vars.warn_pct }))}</button>` : ""}
      </div>
      <span class="health-badge">${esc(t(`health.status.${r.status}`))}</span>
    </div>`;

function updatesBlock() {
  if (checking) return `<div class="empty">${esc(t("health.updates.loading"))}</div>`;
  if (updates) return row(updates);
  return `<div class="actions"><button class="btn quiet" id="health-updates-btn">${esc(t("health.updates.btn"))}</button></div>`;
}

function render() {
  if (!results) return;
  $("sheet-text").innerHTML = `${results.map(row).join("")}${updatesBlock()}<p class="note">${esc(t("health.note"))}</p>`;
  const btn = $("health-updates-btn");
  if (btn) btn.onclick = checkUpdates;
  const planBtn = document.querySelector("#sheet-text .health-plan");
  if (planBtn) planBtn.onclick = () => openPlanFor(Number(planBtn.dataset.bytes));
}

async function checkUpdates() {
  checking = true;
  render();
  try {
    updates = (await api("/api/health_updates", {})).result;
  } catch (e) {
    updates = { id: "updates", status: "unknown", key: "health.unknown.msg", hint: null, vars: {} };
  }
  checking = false;
  if (state.sheet === healthSheet) render();
}

export const healthSheet = {
  title: () => t("health.title"),
  sub: () => t("health.sub"),
  mode: "text",
  load: async () => {
    results = null;
    updates = null;
    checking = false;
    $("sheet-text").innerHTML = `<div class="empty">${esc(t("health.loading"))}</div>`;
    results = (await api("/api/health", {})).results;
    if (state.sheet === healthSheet) render();
  },
};

onLangChange(() => { if (state.sheet === healthSheet) render(); });
