/* หน้าต่างภาพรวมทั้งดิสก์: อ่านอย่างเดียว ไม่มีปุ่มลบหรือเปิด Finder และไม่ต้องสแกนก่อน */

import { $, esc, fmt, shortPath } from "./dom.js";
import { api } from "./api.js";
import { state } from "./state.js";
import { t, onLangChange } from "./i18n.js";

const POLL_MS = 1000;
/* แถวที่ตัวเลขมาจาก diskutil โดยตรง นอกนั้นได้จากการเดินวัด จึงเป็นค่าประมาณ */
const EXACT = ["system", "volume", "overhead"];

let status = null;      // ผลล่าสุดของ /api/overview_status
let folder = null;      // ผลของ /api/overview_children ขณะเจาะดู (null = หน้าหมวด)
let failed = null;      // ข้อความผิดพลาดของคำขอล่าสุด
let trail = [];         // โฟลเดอร์ที่กดเข้ามาตามลำดับ กดย้อนจะถอยทีละชั้นจนถึงหน้าหมวด
let ticket = 0;         // เปลี่ยนทุกครั้งที่เปลี่ยนหน้า คำตอบที่มาช้าจะถูกทิ้ง

const open = () => state.sheet === overviewSheet;
const size = (n) => (n == null ? t("overview.unknown") : fmt(n));

function head(report) {
  return `<p><b>${esc(t("overview.used"))}</b> ${size(report.used)} · <b>${esc(t("overview.free"))}</b> ${size(report.free)}
    · <b>${esc(t("overview.important_free"))}</b> ${size(report.important_free)}</p>
    <p class="note">${esc(t("overview.time", { time: new Date(report.time).toLocaleString() }))}</p>`;
}

function categoryRow(r) {
  const name = t(`overview.cat.${r.id}`, { name: r.name });
  const approx = EXACT.includes(r.id) ? "" : ` <small class="muted">${esc(t("overview.approx"))}</small>`;
  return `
    <div class="entry${r.path ? ` nav" data-open="${esc(r.path)}` : ""}">
      <span class="sz">${fmt(r.size)}</span>
      <span class="name">${r.id === "invisible" ? "⚠ " : ""}${esc(name)}${approx}</span>
      <span>${r.path ? "▸" : ""}</span><span></span>
    </div>`;
}

function invisibleHelp(report) {
  const list = report.unreadable.map(p => `<div class="exrow">${esc(shortPath(p))}</div>`).join("");
  return `
    <details>
      <summary>${esc(t("overview.why"))}</summary>
      <p>${esc(t("overview.why_causes"))}</p>
      <p>${esc(t("overview.why_clones"))}</p>
      <p>${esc(t("overview.why_fda"))}</p>
      <p>${esc(t("overview.why_command"))}</p>
      <pre class="out">${esc(report.command)}</pre>
      <button class="btn quiet" type="button" id="ov-copy">${esc(t("overview.copy"))}</button>
      <p>${esc(t("overview.unreadable", { n: report.unreadable_count }))}</p>
      ${list}
    </details>`;
}

function topView() {
  const running = status.state === "running";
  let progress = "";
  if (running) {
    const pct = status.expected ? Math.min(99, Math.floor(status.bytes / status.expected * 100)) : 0;
    progress = `<div class="actions"><span>${esc(t("overview.measuring", { pct }))}</span>
      <button class="btn quiet" type="button" id="ov-cancel">${esc(t("overview.cancel"))}</button></div>`;
  }
  const error = status.state === "error" ? `<p>${esc(t("overview.error"))}</p>` : "";
  const report = status.report;
  const start = running ? "" : `<div class="actions"><button class="btn quiet" type="button" id="ov-start">${esc(t(report ? "overview.again" : "overview.start"))}</button></div>`;
  if (!report) return `${progress}${error}<p>${esc(t("overview.intro"))}</p>${start}`;
  return `${progress}${error}${head(report)}${report.rows.map(categoryRow).join("")}
    ${report.exceeded ? `<p class="note">${esc(t("overview.exceeded"))}</p>` : ""}
    ${invisibleHelp(report)}${start}`;
}

function folderView() {
  const rows = folder.items.map(x => `
    <div class="entry${x.is_dir ? ` nav" data-open="${esc(x.path)}` : ""}">
      <span class="sz">${x.unreadable ? esc(t("overview.unknown")) : fmt(x.size)}</span>
      <span class="name">${x.is_dir ? "📁" : "📄"} ${esc(x.name)}</span>
      <span>${x.is_dir ? "▸" : ""}</span><span></span>
    </div>`).join("");
  return `
    <div class="crumb"><button class="btn ghost" type="button" id="ov-up">${esc(t("browse.up"))}</button>
      <span class="muted">${esc(folder.path)}</span></div>
    <p class="note">${esc(t("overview.folder_note"))}</p>
    ${rows || `<div class="empty">${esc(t(folder.unreadable ? "overview.folder_unreadable" : "browse.empty"))}</div>`}`;
}

function render() {
  if (!open() || !status) return;
  const body = $("sheet-text");
  const error = failed ? `<p>${esc(t("browse.error", { message: failed }))}</p>` : "";
  body.innerHTML = error + (folder ? folderView() : topView());
  body.querySelectorAll("[data-open]").forEach(el => { el.onclick = () => { trail.push(el.dataset.open); show(el.dataset.open); }; });
  if ($("ov-start")) $("ov-start").onclick = () => act("/api/overview_start");
  if ($("ov-cancel")) $("ov-cancel").onclick = () => act("/api/overview_cancel");
  if ($("ov-copy")) $("ov-copy").onclick = () => navigator.clipboard.writeText(status.report.command);
  if ($("ov-up")) $("ov-up").onclick = () => { trail.pop(); return trail.length ? show(trail[trail.length - 1]) : top(); };
}

/* อ่านสถานะ แล้วถามซ้ำทุกวินาทีระหว่างวัด หยุดเมื่อปิดหน้าต่างหรือเปลี่ยนหน้า (งานในเครื่องยังวัดต่อ) */
async function poll(mine) {
  try {
    const next = await api("/api/overview_status");
    if (mine !== ticket || !open()) return;
    status = next;
    failed = null;
  } catch (e) {
    if (mine !== ticket || !open()) return;
    failed = e.message;
    status = status || { state: "idle", report: null };
  }
  render();
  if (status.state === "running") setTimeout(() => { if (mine === ticket && open()) poll(mine); }, POLL_MS);
}

function top() {
  folder = null;
  trail = [];
  return poll(++ticket);
}

async function act(route) {
  try {
    await api(route);
  } catch (e) {
    failed = e.message;
    return render();
  }
  return top();
}

async function show(path) {
  const mine = ++ticket;
  $("sheet-text").innerHTML = `<div class="empty">${esc(t("browse.loading"))}</div>`;
  try {
    const d = await api("/api/overview_children", { path });
    if (mine !== ticket || !open()) return;
    folder = d;
    failed = null;
  } catch (e) {
    if (mine !== ticket || !open()) return;
    failed = e.message;
  }
  render();
}

export const overviewSheet = {
  title: () => t("overview.title"),
  sub: () => t("overview.sub"),
  mode: "text",
  load: () => {
    status = null;
    failed = null;
    $("sheet-text").innerHTML = `<div class="empty">${esc(t("browse.loading"))}</div>`;
    return top();
  },
};

onLangChange(() => render());
