const {
  app,
  BrowserWindow,
  ipcMain,
  dialog,
  screen,
  shell,
  Notification,
  session,
} = require("electron");
const { spawn } = require("node:child_process");
const path = require("node:path");
const fs = require("node:fs");
const readline = require("node:readline");
const home = path.join(app.getPath("appData"), "TrueDivCN");
fs.mkdirSync(home, { recursive: true });
app.setPath("userData", home);
if (process.platform === "win32") app.setAppUserModelId("TrueDiv.CN");
app.commandLine.appendSwitch("disable-background-networking");
app.commandLine.appendSwitch("lang", "zh-CN");
let win,
  engine,
  overlay,
  closing = false,
  lastState,
  latestCatalog;
if (!app.requestSingleInstanceLock()) app.quit();
else {
  app.on("second-instance", () => {
    win?.restore();
    win?.show();
    win?.focus();
  });
  app.whenReady().then(launch);
}
function send(m) {
  if (win && !win.isDestroyed()) win.webContents.send("message", m);
}
function write(command, value) {
  if (engine?.stdin?.writable)
    engine.stdin.write(JSON.stringify({ command, value }) + "\n");
  else send({ type: "error", text: "记账引擎未启动，请重新打开程序" });
}
function make(options) {
  const target = new BrowserWindow({
    ...options,
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false,
    },
  });
  target.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  target.webContents.on("will-navigate", (e) => e.preventDefault());
  return target;
}
function calibrate(box) {
  if (overlay) return;
  const bounds =
    process.platform === "win32" ? screen.screenToDipRect(null, box) : box;
  overlay = make({
    ...bounds,
    frame: false,
    transparent: true,
    hasShadow: false,
    alwaysOnTop: true,
    skipTaskbar: true,
    resizable: false,
  });
  let completed = false;
  const accept = (e, rect) => {
    if (e.sender !== overlay?.webContents) return;
    completed = true;
    write("calibrated", rect);
    overlay.close();
  };
  ipcMain.on("box", accept);
  overlay.on("closed", () => {
    ipcMain.removeListener("box", accept);
    overlay = null;
    if (!completed) write("calibrated", null);
  });
  overlay.loadFile(path.join(__dirname, "calibrate.html"));
}
function launch() {
  session.defaultSession.setPermissionRequestHandler((_, __, done) =>
    done(false),
  );
  win = make({
    width: 1150,
    height: 785,
    minWidth: 930,
    minHeight: 680,
    backgroundColor: "#11161e",
    title: "TrueDiv 国服",
  });
  win.loadFile(path.join(__dirname, "index.html"));
  win.on("closed", () => {
    closing = true;
    overlay?.close();
    engine?.stdin.end();
    win = null;
  });
  app.on("window-all-closed", () => app.quit());
  ipcMain.on("command", async (e, command, value) => {
    if (e.sender !== win?.webContents) return;
    if (command === "ready") {
      if (latestCatalog) send(latestCatalog);
      if (lastState) send(lastState);
    } else if (command === "choose") {
      const res = await dialog.showOpenDialog(win, {
        title: "选择游戏日志 Client.txt",
        filters: [{ name: "游戏日志", extensions: ["txt"] }],
        properties: ["openFile"],
      });
      if (!res.canceled) send({ type: "log", path: res.filePaths[0] });
    } else if (command === "folder") {
      await shell.openPath(home);
    } else if (command === "export" && lastState) {
      const res = await dialog.showSaveDialog(win, {
        title: "导出当前场次",
        defaultPath: "TrueDiv-" + Date.now() + ".json",
        filters: [{ name: "JSON", extensions: ["json"] }],
      });
      if (!res.canceled) {
        const { runs, session, elapsed, season, rate, market } = lastState;
        try {
          await fs.promises.writeFile(
            res.filePath,
            JSON.stringify(
              { session, elapsed, season, rate, market, runs },
              null,
              2,
            ),
          );
          send({ type: "notice", text: "记录已导出" });
        } catch {
          send({ type: "error", text: "无法保存，请换一个目录" });
        }
      }
    } else if (
      [
        "start",
        "stop",
        "new",
        "correct",
        "refresh",
        "save",
        "calibrated",
      ].includes(command)
    )
      write(command, value);
  });
  const packaged = fs.existsSync(
    path.join(process.resourcesPath, "engine", "python.exe"),
  );
  const root = packaged
    ? path.join(process.resourcesPath, "engine")
    : path.resolve(__dirname, "../..");
  const exe = packaged
    ? path.join(root, "python.exe")
    : path.join(
        root,
        ".venv",
        process.platform === "win32" ? "Scripts/python.exe" : "bin/python",
      );
  let err = "";
  const failure = () => {
    if (closing) return;
    lastState = {
      type: "fatal",
      text: "引擎未能运行。请保留以下诊断信息。\n" + err.slice(-1000),
    };
    send(lastState);
  };
  engine = spawn(exe, ["-B", "-X", "utf8", "-u", "-m", "cnclient", home], {
    cwd: root,
    windowsHide: true,
    stdio: ["pipe", "pipe", "pipe"],
  });
  engine.on("error", (e) => {
    err = e.message;
    failure();
  });
  engine.stdin.on("error", () => {});
  engine.on("exit", failure);
  engine.stderr.on("data", (buf) => {
    err = (err + buf.toString()).slice(-4000);
  });
  readline.createInterface({ input: engine.stdout }).on("line", (line) => {
    let m;
    try {
      m = JSON.parse(line);
    } catch {
      return;
    }
    if (m.type === "calibrate") {
      calibrate(m.bounds);
      return;
    }
    if (m.type === "catalog") latestCatalog = m;
    if (m.type === "state") lastState = m;
    if (m.type === "notice" && !win?.isFocused() && Notification.isSupported())
      new Notification({
        title: "TrueDiv 国服",
        body: m.text,
        silent: true,
      }).show();
    send(m);
  });
}
