const $ = (id) => document.getElementById(id);
const text = (id, s) => {
  $(id).textContent = s;
};
const bind = (id, fn) => {
  $(id).onclick = fn;
};
const send = window.client.command;
let state,
  settings,
  labels = {},
  units = {},
  selected,
  toastTimer,
  loaded = false,
  dirty = false,
  shown = "";
const fmt = (n) => (n == null ? "—" : Number(n.toFixed(4)).toString());
const time = (sec, full = false) =>
  [Math.floor(sec / 3600), Math.floor(sec / 60) % 60, sec % 60]
    .slice(full || sec >= 3600 ? 0 : 1)
    .map((n) => String(n).padStart(2, "0"))
    .join(":");
const stage = {
  idle: "准备记账",
  base: "等待首次读包",
  ready: "背包已读取",
  map: "正在刷图",
  return: "等待回城读包",
};
const name = (k) => labels[k] || k;
function toast(s, warn = false) {
  clearTimeout(toastTimer);
  const el = $("review").open ? $("flags") : $("toast");
  el.textContent = s;
  el.hidden = false;
  el.className = warn ? "warn" : "";
  if (el === $("toast"))
    toastTimer = setTimeout(() => (el.hidden = true), warn ? 8500 : 3600);
}
function show(key) {
  for (const el of document.querySelectorAll("section"))
    el.hidden = el.id !== key;
  for (const el of document.querySelectorAll("nav button"))
    el.classList.toggle("active", el.dataset.view === key);
  if (key === "prices") market();
  window.scrollTo(0, 0);
}
for (const el of document.querySelectorAll("nav button"))
  el.onclick = () => show(el.dataset.view);
function cell(node, value, cls = "") {
  const td = document.createElement("td");
  td.textContent = value;
  td.className = cls;
  node.append(td);
  return td;
}
function market() {
  const query = $("query").value.trim().toLowerCase();
  const results = Object.keys(labels).filter((k) =>
    (labels[k] + " " + k).toLowerCase().includes(query),
  );
  results.sort((a, b) => (units[b] || 0) - (units[a] || 0));
  text(
    "total",
    Object.keys(units).length + " 项可估值 · 匹配 " + results.length + " 项",
  );
  $("priceRows").replaceChildren();
  for (const k of results) {
    const tr = document.createElement("tr");
    cell(tr, name(k));
    cell(tr, k);
    cell(tr, units[k] ? fmt(units[k] * state.rate) : "—");
    cell(tr, fmt(units[k]), units[k] ? "good" : "");
    $("priceRows").append(tr);
  }
}
function draw() {
  if (!state || !settings) return;
  const s = state,
    running = s.stage !== "idle",
    manual = !settings.log;
  const current = (i) => s.active === i && ["map", "return"].includes(s.stage);
  const done = s.runs.filter((_, i) => !current(i));
  const needs = done.filter(
    (r) => r.warnings.length || r.pending.length || r.net == null,
  ).length;
  const sum = (k) => done.reduce((a, r) => a + r[k], 0);
  const total =
    done.length && done.every((r) => r.net != null) ? sum("net") : null;
  const rate = (sec) =>
    total == null || sec < 60 ? "—" : fmt((3600 * total) / sec);
  text(
    "session",
    "场次 " +
      String(s.session).padStart(2, "0") +
      "　/　" +
      (running ? "计时中" : "已停止"),
  );
  text("clock", time(s.elapsed, true));
  text("start", running ? "■　停止记账" : "▶　开始记账");
  $("start").disabled = false;
  $("start").classList.toggle("stop", running);
  $("fresh").disabled = running;
  $("export").disabled = !s.runs.length;
  text(
    "connection",
    (s.found ? "游戏已置前" : "等待游戏置前") +
      (settings.pad
        ? "　·　" +
          (s.controller
            ? "手柄已连接"
            : settings.shortcut
              ? "未检测到手柄"
              : "R3 已关闭")
        : ""),
  );
  text("rate", rate(s.elapsed));
  text("maprate", "图内净时薪　" + rate(sum("seconds")));
  text("net", fmt(total));
  text("gross", "通货估值　" + fmt(total == null ? null : sum("gross")));
  text("cost", fmt(sum("cost")));
  text("maps", done.length);
  text(
    "avg",
    "平均用时　" +
      (done.length ? time(Math.round(sum("seconds") / done.length)) : "—"),
  );
  const per =
    settings.waystone + settings.tablets.reduce((a, [p, n]) => a + p / n, 0);
  text("per", per ? "新图分摊　" + fmt(per) + " E" : "未配置地图成本");
  $("dot").classList.toggle("on", running);
  text("stage", stage[s.stage]);
  text(
    "mode",
    (manual ? "手动进出图" : "自动记账") +
      "　·　" +
      (settings.pad ? "手柄" : "键鼠") +
      "　·　" +
      (s.area || "等待区域"),
  );
  const key = settings.pad && settings.shortcut ? "双击 R3 或按 F8" : "按 F8";
  let note = s.note;
  if (manual && running)
    note =
      (s.stage === "map" ? "回城打开背包，存仓前" : "进图前打开背包，") +
      key +
      (s.stage === "map" ? " 结算。" : " 开始本图。");
  if (!running)
    note = manual
      ? "选择 Client.txt 开启自动记账，或直接开始并用 " + key + " 分别读包。"
      : "开始后切回藏身处，打开背包等待读取，进出地图自动计时。";
  text("guide", note);
  text(
    "track",
    [
      s.status,
      s.baseWarnings.length
        ? "背包有未识别格"
        : s.base
          ? "背包 " + Object.keys(s.base).length + " 种"
          : "F9 校准背包",
      s.rate
        ? "1 D ≈ " + fmt(s.rate) + " E" + (s.stale ? "（旧价）" : "")
        : "未加载行情 · 只记录数量",
    ].join("　/　"),
  );
  text("warnings", needs ? needs + " 张含待估或待核项，时薪仅供参考" : "");
  $("warnings").className = "warn";
  text("market", s.rate ? "查看行情　›" : "加载行情　›");
  text("refresh", s.loading ? "刷新中…" : "刷新国服行情");
  $("refresh").disabled = s.loading;
  text(
    "ratio",
    s.rate
      ? "1 神圣石 ≈ " + fmt(s.rate) + " 崇高石"
      : "暂无行情 · 可先记录数量",
  );
  text(
    "date",
    (s.market ? s.season + "　·　" + s.market + " 北京时间　·　" : "") +
      "来源 poecurrency.top，按买卖首档中点估值，缺价不回填国际服报价。",
  );
  text(
    "marketError",
    s.marketError || (s.stale ? "行情快照已超过 6 小时，请刷新。" : ""),
  );
  const signature = JSON.stringify([s.runs, s.stage, s.market]);
  if (signature === shown) return;
  shown = signature;
  if (!$("prices").hidden) market();
  $("empty").hidden = s.runs.length > 0;
  $("lines").replaceChildren();
  s.runs.forEach((run, i) => {
    const tr = document.createElement("tr");
    const label = cell(tr, i + 1 + ". " + run.key[0]);
    const sub = document.createElement("small");
    sub.textContent =
      run.time + (run.entries > 1 ? "　进入 " + run.entries + " 次" : "");
    label.append(sub);
    const pairs = Object.entries(run.counts);
    cell(tr, time(run.seconds));
    cell(
      tr,
      pairs
        .slice(0, 2)
        .map(([k, v]) => name(k) + " ×" + v)
        .join(" · ") +
        (pairs.length > 2 ? " 等 " + pairs.length + " 种" : "") || "—",
    );
    cell(tr, fmt(run.cost));
    cell(tr, fmt(run.net), run.net > 0 ? "good" : run.net < 0 ? "warn" : "");
    const status = current(i)
      ? stage[s.stage]
      : run.warnings.length
        ? "需复核"
        : run.net == null || run.pending.length
          ? "待估价"
          : run.edited
            ? "已修正"
            : "已结算";
    cell(tr, status, ["需复核", "待估价"].includes(status) ? "warn" : "");
    tr.onclick = () => (current(i) ? toast("本图仍在进行中") : review(i));
    $("lines").prepend(tr);
  });
}
function boxStatus() {
  const rect = settings[$("pad").value === "pad" ? "padBox" : "mouseBox"];
  text("boxStatus", rect ? "自定义框 · 已校准" : "默认区域 · 尚未校准");
}
function config(c) {
  labels = c.labels;
  units = c.units;
  settings = c.settings;
  if (!dirty || !loaded) {
    $("pad").value = settings.pad ? "pad" : "mouse";
    $("log").value = settings.log;
    for (const k of ["online", "shortcut"]) $(k).checked = settings[k];
    $("waystone").value = settings.waystone;
    settings.tablets.forEach(([p, n], i) => {
      $("p" + i).value = p;
      $("n" + i).value = n;
    });
    loaded = true;
  }
  boxStatus();
  shown = "";
  $("addItem").replaceChildren(
    ...Object.keys(labels)
      .sort((a, b) => name(a).localeCompare(name(b), "zh"))
      .map((k) => new Option(name(k) + " · " + k, k)),
  );
  $("addItem").value = "exalted";
}
function item(k, v) {
  const el = document.createElement("div");
  el.className = "item";
  const label = document.createElement("span");
  label.textContent = name(k);
  const num = document.createElement("input");
  num.type = "number";
  num.min = 0;
  num.max = 1000000;
  num.value = v;
  num.dataset.key = k;
  const est = document.createElement("small");
  const unit = state.runs[selected].units[k] ?? units[k];
  num.oninput = () =>
    (est.textContent = unit ? fmt(unit * num.value) + " D" : "待估");
  num.oninput();
  el.append(label, num, est);
  $("items").append(el);
}
function review(i) {
  const r = state.runs[i];
  selected = i;
  text("title", "第 " + (i + 1) + " 张 · " + r.key[0]);
  text(
    "flags",
    r.warnings.concat(r.pending.map((k) => name(k) + " 未定价")).join("，") ||
      "填入本图新增数量。改成 0 可移除此项。",
  );
  $("items").replaceChildren();
  for (const [k, v] of Object.entries(r.counts)) item(k, v);
  $("editCost").value = r.cost;
  $("review").showModal();
}
bind("close", () => $("review").close());
bind("plus", () => {
  const k = $("addItem").value;
  if (
    !Array.from($("items").querySelectorAll("input")).some(
      (el) => el.dataset.key === k,
    )
  )
    item(k, 1);
});
bind("confirm", () => {
  const counts = {};
  for (const el of $("items").querySelectorAll("input")) {
    if (!el.value || !el.checkValidity()) return toast("请填写有效数量", true);
    counts[el.dataset.key] = Number(el.value);
  }
  if (!$("editCost").value || !$("editCost").checkValidity())
    return toast("请填写成本", true);
  send("correct", {
    index: selected,
    counts,
    cost: Number($("editCost").value),
  });
});
bind("start", () => send(state.stage === "idle" ? "start" : "stop"));
bind("fresh", () => {
  if (
    !state.runs.length ||
    confirm("归档当前场次并新建？记录将保留在本地数据目录。")
  )
    send("new");
});
bind("market", () => show("prices"));
bind("config", () => show("settings"));
for (const k of ["refresh", "folder", "export", "choose"])
  bind(k, () => send(k));
bind("clear", () => {
  $("log").value = "";
  dirty = true;
});
bind("reset", () => {
  if (($("pad").value === "pad") !== settings.pad)
    return toast("请先保存布局", true);
  send("calibrated", []);
});
$("query").oninput = market;
$("settings").oninput = () => (dirty = true);
$("pad").onchange = boxStatus;
bind("save", () => {
  for (const el of $("settings").querySelectorAll("input[type=number]"))
    if (!el.value || !el.checkValidity())
      return toast("请检查石板价格与使用次数", true);
  send("save", {
    pad: $("pad").value === "pad",
    log: $("log").value,
    online: $("online").checked,
    shortcut: $("shortcut").checked,
    waystone: +$("waystone").value,
    tablets: [0, 1, 2].map((i) => [+$("p" + i).value, +$("n" + i).value]),
  });
});
window.client.on((m) => {
  if (m.type === "catalog") config(m);
  if (m.type === "log") {
    $("log").value = m.path;
    dirty = true;
  }
  if (m.type === "state") {
    state = m;
    draw();
  }
  if (m.type === "saved") {
    dirty = false;
    $("review").close();
    show("ledger");
    toast("已保存");
  }
  if (m.type === "error" || m.type === "notice")
    toast(m.text, m.type === "error");
  if (m.type === "fatal") {
    text("connection", "引擎异常");
    text("guide", m.text);
    $("start").disabled = true;
  }
});
send("ready");
