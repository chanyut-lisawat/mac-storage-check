/* escape ข้อความก่อนใส่ใน innerHTML แยกเป็นโมดูลเล็กที่ไม่ import อะไร เพื่อให้ dom.js และ dialog.js ใช้ร่วมกันได้โดยไม่ import วนกัน */

export function esc(s) {
  return String(s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
}
