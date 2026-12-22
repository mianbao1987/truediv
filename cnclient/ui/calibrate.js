let x = innerWidth * 0.66,
  y = innerHeight * 0.55,
  anchor = null,
  locked = false,
  keys = [],
  last = 0;
const box = document.querySelector("#box"),
  cursor = document.querySelector("#pointer"),
  help = document.querySelector("#help");
function move(dx, dy) {
  if (locked) return;
  x = Math.max(0, Math.min(innerWidth, x + dx));
  y = Math.max(0, Math.min(innerHeight, y + dy));
  Object.assign(cursor.style, { left: x + "px", top: y + "px" });
  if (anchor)
    Object.assign(box.style, {
      left: anchor.x + "px",
      top: anchor.y + "px",
      width: Math.max(0, x - anchor.x) + "px",
      height: Math.max(0, y - anchor.y) + "px",
    });
}
function mark() {
  if (!anchor) {
    anchor = { x, y };
    help.textContent = "选择最后一格右下角，让网格与背包对齐";
    return;
  }
  if (locked) {
    window.client.box([
      anchor.x / innerWidth,
      anchor.y / innerHeight,
      (x - anchor.x) / innerWidth,
      (y - anchor.y) / innerHeight,
    ]);
    return;
  }
  const ratio = (x - anchor.x) / (y - anchor.y);
  if (y - anchor.y < 100 || ratio < 2.12 || ratio > 2.7) {
    help.textContent = "比例不符，请重新选左上角（只框格子，不含边框）";
    anchor = null;
    box.style.width = "0";
    box.style.height = "0";
    return;
  }
  locked = true;
  help.textContent = "检查网格 · 再按一次确认保存，右键或 B 重新框选";
}
function back() {
  if (anchor) {
    anchor = null;
    locked = false;
    box.style.width = box.style.height = "0";
    help.textContent = "选择 12 × 5 背包格左上角";
  } else window.client.box(null);
}
onmousemove = (e) => move(e.clientX - x, e.clientY - y);
onclick = (e) => {
  move(e.clientX - x, e.clientY - y);
  mark();
};
oncontextmenu = (e) => {
  e.preventDefault();
  back();
};
onkeydown = (e) => {
  if (e.key === "Escape") window.client.box(null);
  if (e.key === "Enter" && !e.repeat) mark();
  const s = e.shiftKey ? 10 : 1;
  move(
    s * ((e.key === "ArrowRight") - (e.key === "ArrowLeft")),
    s * ((e.key === "ArrowDown") - (e.key === "ArrowUp")),
  );
};
function tick(t) {
  const pad = Array.from(navigator.getGamepads()).find(Boolean);
  if (pad && t - last > 25) {
    last = t;
    const now = pad.buttons.map((b) => b.pressed);
    const delta = (v) => (Math.abs(v) > 0.18 ? v * 11 : 0);
    move(
      delta(pad.axes[0]) + (+now[15] - now[14] || 0),
      delta(pad.axes[1]) + (+now[13] - now[12] || 0),
    );
    if (now[0] && !keys[0]) mark();
    if (now[1] && !keys[1]) back();
    keys = now;
  }
  requestAnimationFrame(tick);
}
move(0, 0);
requestAnimationFrame(tick);
