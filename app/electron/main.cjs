// ClickMaker Electron main process: starts the Python engine, owns windows, tray and OS dialogs.
const { app, BrowserWindow, ipcMain, dialog, shell, Tray, Menu, nativeImage, globalShortcut, Notification } = require("electron");
const { spawn } = require("child_process");
const crypto = require("crypto");
const fs = require("fs");
const path = require("path");

const isDev = !app.isPackaged;
let win = null;
let tray = null;
let engine = null;
let engineInfo = null; // { port, token }
let quitting = false;
let restarts = 0;
const token = crypto.randomBytes(16).toString("hex");

if (!app.requestSingleInstanceLock()) {
  app.quit();
}
app.on("second-instance", () => showWindow());

function engineDir() {
  return isDev ? path.join(__dirname, "..", "..", "engine") : path.join(process.resourcesPath, "engine");
}

function pythonExe() {
  if (process.env.CLICKMAKER_PYTHON) return process.env.CLICKMAKER_PYTHON;
  const dir = engineDir();
  // The installed app runs its bundled Python first; a .venv (from setup.ps1) is for running from source.
  const bundled = path.join(dir, "python", "python.exe");
  const candidates = process.platform === "win32"
    ? (isDev ? [path.join(dir, ".venv", "Scripts", "python.exe"), bundled]
             : [bundled, path.join(dir, ".venv", "Scripts", "python.exe")])
    : [path.join(dir, ".venv", "bin", "python")];
  for (const c of candidates) if (fs.existsSync(c)) return c;
  return process.platform === "win32" ? "python" : "python3";
}

function log(line) {
  try {
    fs.appendFileSync(path.join(app.getPath("userData"), "engine.log"), `[${new Date().toISOString()}] ${line}\n`);
  } catch {}
}

function startEngine() {
  return new Promise((resolve, reject) => {
    const dataDir = path.join(app.getPath("appData"), "ClickMaker");
    const py = pythonExe();
    log(`starting engine v${app.getVersion()}: ${py} in ${engineDir()}`);
    engine = spawn(py, ["-u", "-m", "clickmaker.main", "--port", "0", "--data-dir", dataDir], {
      cwd: engineDir(),
      env: { ...process.env, CLICKMAKER_TOKEN: token, PYTHONIOENCODING: "utf-8" },
      windowsHide: true,
    });
    let ready = false;
    const timer = setTimeout(() => { if (!ready) reject(new Error("Engine did not start within 60 seconds. See engine.log.")); }, 60000);
    engine.stdout.on("data", (b) => {
      const s = b.toString();
      log(s.trim());
      const m = s.match(/CLICKMAKER_READY port=(\d+)/);
      if (m && !ready) {
        ready = true;
        clearTimeout(timer);
        engineInfo = { port: Number(m[1]), token };
        resolve(engineInfo);
      }
    });
    engine.stderr.on("data", (b) => log("ERR " + b.toString().trim()));
    engine.on("error", (e) => { log("spawn error " + e.message); if (!ready) reject(e); });
    engine.on("exit", (code) => {
      log(`engine exited ${code}`);
      engineInfo = null;
      if (!ready) { clearTimeout(timer); reject(new Error(`Engine exited (code ${code}). Run setup.ps1, then check engine.log.`)); return; }
      if (!quitting && restarts < 5) {
        restarts++;
        setTimeout(() => startEngine().then((info) => win && win.webContents.send("engine:restarted", info)).catch(() => {}), 1500);
      }
    });
  });
}

function createWindow() {
  win = new BrowserWindow({
    width: 1440, height: 920, minWidth: 1100, minHeight: 700, backgroundColor: "#09090c",
    title: "ClickMaker", autoHideMenuBar: true, show: false,
    icon: path.join(__dirname, "icon.png"),
    webPreferences: { preload: path.join(__dirname, "preload.cjs"), contextIsolation: true, nodeIntegration: false, sandbox: false },
  });
  win.once("ready-to-show", () => win.show());
  // A video saved from a player menu comes from the engine's /media address, which has no file name:
  // offer a proper .mp4 name in the Videos\ClickMaker folder instead of a file called "media".
  win.webContents.session.on("will-download", (_e, item) => {
    const name = item.getFilename() || "";
    const file = /\.(mp4|mov|mkv|webm)$/i.test(name) ? name : `ClipMaker clip ${new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-")}.mp4`;
    item.setSaveDialogOptions({ title: "Save clip", defaultPath: path.join(app.getPath("videos"), "ClickMaker", file),
      filters: [{ name: "Video", extensions: ["mp4"] }] });
  });
  win.webContents.setWindowOpenHandler(({ url }) => { shell.openExternal(url); return { action: "deny" }; });
  win.webContents.on("will-navigate", (e, url) => {
    if (!url.startsWith("file://") && !url.startsWith("http://localhost:5173")) { e.preventDefault(); shell.openExternal(url); }
  });
  if (process.env.VITE_DEV_SERVER_URL) win.loadURL(process.env.VITE_DEV_SERVER_URL);
  else win.loadFile(path.join(__dirname, "..", "dist", "index.html"));
  win.on("close", (e) => {
    if (!quitting && tray) { e.preventDefault(); win.hide(); }
  });
}

function showWindow() {
  if (!win) return;
  if (win.isMinimized()) win.restore();
  win.show();
  win.focus();
}

function createTray() {
  const iconPath = path.join(__dirname, "icon.png");
  const img = fs.existsSync(iconPath) ? nativeImage.createFromPath(iconPath).resize({ width: 16, height: 16 }) : nativeImage.createEmpty();
  tray = new Tray(img);
  tray.setToolTip("ClickMaker (scheduled posts keep running here)");
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: "Open ClickMaker", click: showWindow },
    { type: "separator" },
    { label: "Quit (stops scheduled posting)", click: () => { quitting = true; app.quit(); } },
  ]));
  tray.on("double-click", showWindow);
}

// ---------------------------------------------------------------- IPC
ipcMain.handle("engine:info", () => engineInfo);
ipcMain.handle("dialog:video", async () => {
  const r = await dialog.showOpenDialog(win, {
    properties: ["openFile"],
    filters: [{ name: "Video", extensions: ["mp4", "mov", "mkv", "avi", "webm", "m4v", "mts", "m2ts", "wmv", "flv", "ts", "mxf"] }, { name: "All files", extensions: ["*"] }],
  });
  return r.canceled ? null : r.filePaths[0];
});
ipcMain.handle("dialog:file", async (_e, filters) => {
  const r = await dialog.showOpenDialog(win, { properties: ["openFile"], filters: filters || [] });
  return r.canceled ? null : r.filePaths[0];
});
ipcMain.handle("dialog:folder", async () => {
  const r = await dialog.showOpenDialog(win, { properties: ["openDirectory", "createDirectory"] });
  return r.canceled ? null : r.filePaths[0];
});
ipcMain.handle("shell:open", (_e, p) => shell.openPath(p));
ipcMain.handle("shell:show", (_e, p) => shell.showItemInFolder(p));
ipcMain.handle("shell:external", (_e, url) => {
  if (/^https:\/\//.test(url)) return shell.openExternal(url);
});
ipcMain.handle("app:loginItem", (_e, on) => {
  if (typeof on === "boolean") app.setLoginItemSettings({ openAtLogin: on, args: ["--hidden"] });
  return app.getLoginItemSettings().openAtLogin;
});
ipcMain.handle("app:version", () => app.getVersion());

// Meta (Facebook + Instagram) sign-in: the desktop "login_success" flow inside our own window.
ipcMain.handle("meta:login", (_e, { appId, version }) => new Promise((resolve, reject) => {
  const redirect = "https://www.facebook.com/connect/login_success.html";
  const scope = ["pages_show_list", "pages_read_engagement", "pages_manage_posts", "business_management",
    "instagram_basic", "instagram_content_publish", "publish_video"].join(",");
  const url = `https://www.facebook.com/${version || "v23.0"}/dialog/oauth?client_id=${encodeURIComponent(appId)}` +
    `&redirect_uri=${encodeURIComponent(redirect)}&response_type=token&scope=${scope}&display=popup`;
  const w = new BrowserWindow({ width: 620, height: 760, parent: win, modal: true, title: "Connect Facebook & Instagram",
    autoHideMenuBar: true, webPreferences: { partition: "meta-login" } });
  let done = false;
  const check = (u) => {
    if (!u.startsWith(redirect)) return;
    const frag = new URLSearchParams((u.split("#")[1] || u.split("?")[1] || ""));
    done = true;
    w.close();
    if (frag.get("access_token")) resolve(frag.get("access_token"));
    else reject(new Error(frag.get("error_description") || frag.get("error_reason") || "Sign-in was cancelled"));
  };
  w.webContents.on("will-redirect", (_ev, u) => check(u));
  w.webContents.on("did-navigate", (_ev, u) => check(u));
  w.on("closed", () => { if (!done) reject(new Error("Sign-in window closed")); });
  w.loadURL(url);
}));

// ---------------------------------------------------------------- OBS sermon marks
// Ctrl+Alt+S / Ctrl+Alt+E work while OBS is in front: they tell the engine the sermon starts or ends now.
function obsMark(kind) {
  if (!engineInfo) return;
  const body = JSON.stringify({ kind });
  const req = require("http").request({ host: "127.0.0.1", port: engineInfo.port, path: "/obs/mark", method: "POST",
    headers: { "Content-Type": "application/json", "X-CM-Token": engineInfo.token, "Content-Length": Buffer.byteLength(body) } }, (res) => {
    let data = "";
    res.on("data", (c) => (data += c));
    res.on("end", () => {
      let msg;
      try {
        const js = JSON.parse(data || "{}");
        if (res.statusCode === 200) {
          const s = Math.floor(js.t_ms / 1000);
          msg = `Sermon ${kind === "start" ? "start" : "end"} marked at ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
        } else msg = js.detail || `Couldn't mark (${res.statusCode})`;
      } catch { msg = "Couldn't mark the sermon"; }
      if (Notification.isSupported()) new Notification({ title: "ClipMaker", body: msg, silent: true }).show();
    });
  });
  req.on("error", () => {});
  req.end(body);
}

function registerShortcuts() {
  for (const [keys, kind] of [["CommandOrControl+Alt+S", "start"], ["CommandOrControl+Alt+E", "end"]]) {
    try { if (!globalShortcut.register(keys, () => obsMark(kind))) log(`shortcut ${keys} is taken by another app`); } catch {}
  }
}
app.on("will-quit", () => globalShortcut.unregisterAll());

// ---------------------------------------------------------------- lifecycle
app.whenReady().then(async () => {
  createWindow();
  createTray();
  registerShortcuts();
  if (process.argv.includes("--hidden")) win.once("ready-to-show", () => win.hide());
  try {
    await startEngine();
    win.webContents.send("engine:ready", engineInfo);
  } catch (e) {
    log("engine failed: " + e.message);
    win.webContents.send("engine:error", e.message);
  }
});

app.on("before-quit", () => {
  quitting = true;
  if (engine && !engine.killed) {
    try {
      // kill the whole tree so no FFmpeg render keeps running after the app closes
      if (process.platform === "win32") spawn("taskkill", ["/pid", String(engine.pid), "/T", "/F"], { windowsHide: true });
      else engine.kill();
    } catch {}
  }
});
app.on("window-all-closed", () => { if (process.platform !== "darwin" && !tray) app.quit(); });
