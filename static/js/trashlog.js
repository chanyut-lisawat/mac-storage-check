/* หน้าต่าง "ย้ายไปถังขยะล่าสุด": ประวัติพร้อมสถานะสด และย้ายกลับได้ทั้งกลุ่มหรือทีละรายการ */

import { $, esc, fmt, shortPath, setBusy } from "./dom.js";
import { alertBox, confirmBox } from "./dialog.js";
import { refreshReclaimed } from "./reclaimed.js";
import { api, revealInFinder } from "./api.js";
import { state } from "./state.js";
import { t, locale, onLangChange } from "./i18n.js";

let data = null;        // ผลล่าสุด เก็บไว้วาดใหม่เมื่อเปลี่ยนภาษา
let error = null;

const when = (iso) => new Date(iso).toLocaleString(locale(), { dateStyle: "medium", timeStyle: "short" });

function item(i) {
  const reveal = i.state === "in_trash"
    ? `<span class="log-actions">
        <button class="btn quiet log-reveal" type="button" data-path="${esc(i.trashed)}">${esc(t("common.finder_open"))}</button>
        <button class="btn quiet log-restore" type="button" data-id="${esc(i.id)}">${esc(t("restore.btn"))}</button></span>`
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
  const inTrash = b.items.filter(i => i.state === "in_trash").length;
  const all = inTrash > 1
    ? `<button class="btn quiet log-restore" type="button" data-id="${esc(b.id)}">${esc(t("restore.btn_all", { n: inTrash }))}</button>`
    : "";
  return `
    <section class="log-batch">
      <h3>${esc(when(b.time))} · ${esc(t(`trash_log.source.${b.source}`))}
        <span>${esc(t("trash_log.items", { n: b.items.length }))} · ${fmt(size)} ${all}</span></h3>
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
  $("sheet-text").innerHTML = `<p class="plan-summary">${esc(t("trash_log.total", { total: fmt(data.reclaimed_total) }))} · ${esc(t("reclaimed.note"))}</p>
    <p class="note">${esc(t("trash_log.note"))}</p>` + data.batches.map(batch).join("");
  document.querySelectorAll("#sheet-text .log-reveal").forEach(b => { b.onclick = () => revealInFinder(b.dataset.path); });
  document.querySelectorAll("#sheet-text .log-restore").forEach(b => { b.onclick = () => restore(b.dataset.id); });
}

/* รายการในถังขยะของ id (กลุ่มหรือรายการเดียว) ใช้บอกจำนวนในข้อความยืนยัน */
function inTrashFor(id) {
  const all = data.batches.flatMap(b => b.id === id ? b.items : b.items.filter(i => i.id === id));
  return all.filter(i => i.state === "in_trash");
}

async function restore(id) {
  const items = inTrashFor(id);
  const vars = { n: items.length, size: fmt(items.reduce((a, i) => a + i.size, 0)) };
  const ok = await confirmBox(t("restore.confirm", vars), { title: t("restore.btn"), confirmLabel: t("restore.btn") });
  if (!ok) return;
  setBusy(true, t("restore.busy", vars));
  let r = null;
  try {
    r = await api("/api/restore", { ids: [id] });
  } catch (e) {
    await alertBox(t("error.with_message", { message: e.message }), { title: t("restore.failed_title"), tone: "error" });
  } finally {
    setBusy(false);
  }
  if (r) {
    if (r.code) {
      await alertBox(r.message, { title: t("restore.failed_title"), tone: "warn" });
    } else {
      const byId = Object.fromEntries(data.batches.flatMap(b => b.items).map(i => [i.id, i]));
      const failed = Object.entries(r.results).filter(([, s]) => s !== "restored")
        .map(([iid, s]) => `• ${byId[iid] ? byId[iid].original.split("/").pop() : iid}: ${t(`restore.status.${s}`)}`);
      const text = [t("restore.done", { n: r.restored }), ...failed, "", t("restore.rescan")].join("\n");
      await alertBox(text, { title: t("restore.done_title"), tone: failed.length ? "warn" : "ok" });
    }
  }
  refreshReclaimed();
  if (state.sheet === trashLogSheet) trashLogSheet.load();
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
