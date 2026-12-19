/* หน้าต่าง "ย้ายไปถังขยะล่าสุด": ประวัติพร้อมสถานะสดของแต่ละรายการ (ดูอย่างเดียว ยังย้ายกลับไม่ได้) */

import { $, esc, fmt, shortPath } from "./dom.js";
import { api, revealInFinder } from "./api.js";
import { state } from "./state.js";
import { t, locale, onLangChange } from "./i18n.js";

let data = null;        // ผลล่าสุด เก็บไว้วาดใหม่เมื่อเปลี่ยนภาษา
let error = null;

const when = (iso) => new Date(iso).toLocaleString(locale(), { dateStyle: "medium", timeStyle: "short" });

function item(i) {
  const reveal = i.state === "in_trash"
    ? `<button class="btn quiet log-reveal" type="button" data-path="${esc(i.trashed)}">${esc(t("common.finder_open"))}</button>`
    : "";
  return `
    <div class="log-item ${esc(i.state)}">
      <span class="sz">${fmt(i.size)}</span>
      <span class="name">${esc(i.original.split("/").pop())}<small>${esc(shortPath(i.original))}</small></span>
      <span class="log-state">${esc(t(`trash_log.state.${i.state}`))}</span>
      ${reveal}
    </div>`;
}

function batch(b) {
  const size = b.items.reduce((a, i) => a + i.size, 0);
  return `
    <section class="log-batch">
      <h3>${esc(when(b.time))} · ${esc(t(`trash_log.source.${b.source}`))}
        <span>${esc(t("trash_log.items", { n: b.items.length }))} · ${fmt(size)}</span></h3>
      ${b.items.map(item).join("")}
    </section>`;
}

function render() {
  if (error) {
    $("sheet-text").innerHTML = `<div class="empty">${esc(error)}</div>`;
    return;
  }
  if (!data) return;
  if (!data.batches.length) {
    $("sheet-text").innerHTML = `<div class="empty">${esc(t("trash_log.none"))}</div>`;
    return;
  }
  $("sheet-text").innerHTML = `<p class="plan-summary">${esc(t("trash_log.total", { total: fmt(data.reclaimed_total) }))}</p>
    <p class="note">${esc(t("trash_log.note"))}</p>` + data.batches.map(batch).join("");
  document.querySelectorAll("#sheet-text .log-reveal").forEach(b => { b.onclick = () => revealInFinder(b.dataset.path); });
}

export const trashLogSheet = {
  title: () => t("trash_log.title"),
  sub: () => t("trash_log.sub"),
  mode: "text",
  load: async () => {
    data = null;
    error = null;
    $("sheet-text").innerHTML = `<div class="empty">${esc(t("trash_log.loading"))}</div>`;
    try {
      data = await api("/api/trash_log", {});
    } catch (e) {
      error = t("error.with_message", { message: e.message });
    }
    if (state.sheet === trashLogSheet) render();
  },
};

onLangChange(() => { if (state.sheet === trashLogSheet) render(); });
