/**
 * Excel Intelligence desktop shell.
 * Starts the bundled Python backend on a random local port, then shows the UI in a locked-down window.
 */
const { app, BrowserWindow, dialog, ipcMain, session, shell } = require("electron");
const { spawn } = require("node:child_process");
const net = require("node:net");
const path = require("node:path");
const fs = require("node:fs");
const http = require("node:http");

const isDev = !app.isPackaged;
const SMOKE = process.env.EI_SMOKE || "";
let backend = null;
let win = null;
let port = 0;
let quitting = false;
const logLines = [];

function logLine(s) {
  logLines.push(String(s).trim());
  if (logLines.length > 200) logLines.shift();
  if (isDev) process.stdout.write(`[backend] ${s}`);
}

function dataDir() {
  const dir = path.join(app.getPath("userData"), "data");
  fs.mkdirSync(dir, { recursive: true });
  return dir;
}

function staticDir() {
  return isDev ? path.join(__dirname, "..", "frontend", "dist") : path.join(process.resourcesPath, "ui");
}

function freePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.once("error", reject);
    srv.listen(0, "127.0.0.1", () => {
      const p = srv.address().port;
      srv.close(() => resolve(p));
    });
  });
}

function backendCommand() {
  if (isDev) {
    return {
      cmd: process.env.EI_PYTHON || "python3",
      args: ["-m", "excel_intelligence"],
      cwd: path.join(__dirname, "..", "backend"),
      extraEnv: {},
    };
  }
  const root = process.resourcesPath;
  const pyDir = path.join(root, "runtime", "python");
  const cmd = process.platform === "win32" ? path.join(pyDir, "python.exe") : path.join(pyDir, "bin", "python3");
  return {
    cmd,
    args: ["-m", "excel_intelligence"],
    cwd: path.join(root, "runtime", "app"),
    extraEnv: process.platform === "win32" ? {} : { LD_LIBRARY_PATH: path.join(pyDir, "lib") },
  };
}

function health(timeoutMs = 500) {
  return new Promise((resolve) => {
    const req = http.get({ host: "127.0.0.1", port, path: "/api/health", timeout: timeoutMs }, (res) => {
      res.resume();
      resolve(res.statusCode === 200);
    });
    req.on("error", () => resolve(false));
    req.on("timeout", () => { req.destroy(); resolve(false); });
  });
}

async function startBackend() {
  port = await freePort();
  const { cmd, args, cwd, extraEnv } = backendCommand();
  if (!fs.existsSync(cmd) && !isDev) throw new Error(`The bundled Python runtime is missing: ${cmd}`);
  const env = {
    ...process.env,
    ...extraEnv,
    EI_HOST: "127.0.0.1",
    EI_PORT: String(port),
    EI_DATA_DIR: dataDir(),
    EI_STATIC_DIR: staticDir(),
    PYTHONUNBUFFERED: "1",
    PYTHONDONTWRITEBYTECODE: "1",
  };
  backend = spawn(cmd, args, { cwd, env, windowsHide: true, stdio: ["ignore", "pipe", "pipe"] });
  backend.stdout.on("data", (d) => logLine(d));
  backend.stderr.on("data", (d) => logLine(d));
  backend.on("error", (err) => logLine(`spawn error: ${err.message}`));
  backend.on("exit", (code) => {
    backend = null;
    if (!quitting) {
      dialog.showErrorBox("The analysis engine stopped", `The local engine exited with code ${code}.\n\n${logLines.slice(-8).join("\n")}`);
      app.quit();
    }
  });

  const started = Date.now();
  while (Date.now() - started < 90000) {
    if (await health()) return;
    if (!backend) throw new Error("The local engine stopped while starting.");
    await new Promise((r) => setTimeout(r, 400));
  }
  throw new Error("The local engine did not start within 90 seconds.");
}

function createWindow() {
  win = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1024,
    minHeight: 700,
    backgroundColor: "#0b0e14",
    show: false,
    title: "Excel Intelligence",
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
      allowRunningInsecureContent: false,
      spellcheck: false,
    },
  });
  win.once("ready-to-show", () => win.show());
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//i.test(url)) shell.openExternal(url);
    return { action: "deny" };
  });
  win.webContents.on("will-navigate", (event, url) => {
    if (!url.startsWith(`http://127.0.0.1:${port}`)) event.preventDefault();
  });
  win.webContents.on("will-attach-webview", (event) => event.preventDefault());
  win.loadURL(`http://127.0.0.1:${port}/`);

  if (SMOKE) {
    win.webContents.once("did-finish-load", async () => {
      await new Promise((r) => setTimeout(r, 3500));
      try {
        const img = await win.webContents.capturePage();
        fs.writeFileSync(SMOKE, img.toPNG());
        logLine(`smoke screenshot written to ${SMOKE}`);
      } catch (e) {
        logLine(`smoke screenshot failed: ${e.message}`);
      }
      quitting = true;
      app.quit();
    });
  }
}

function hardenSession() {
  session.defaultSession.webRequest.onHeadersReceived((details, cb) => {
    cb({
      responseHeaders: {
        ...details.responseHeaders,
        "Content-Security-Policy": [
          "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
        ],
      },
    });
  });
  session.defaultSession.setPermissionRequestHandler((_wc, _permission, cb) => cb(false));
  session.defaultSession.setPermissionCheckHandler(() => false);
}

function registerIpc() {
  ipcMain.handle("app:info", () => ({
    version: app.getVersion(),
    platform: process.platform,
    electron: process.versions.electron,
    dataDir: dataDir(),
    port,
    packaged: !isDev,
  }));

  ipcMain.handle("app:open-data", async () => {
    const err = await shell.openPath(dataDir());
    return { ok: !err, error: err || null };
  });

  ipcMain.handle("app:save-as", async (_event, name, bytes) => {
    if (typeof name !== "string" || !name || name.length > 200) throw new Error("Invalid file name");
    if (!(bytes instanceof Uint8Array) || bytes.byteLength === 0 || bytes.byteLength > 200 * 1024 * 1024) {
      throw new Error("Invalid file contents");
    }
    const safe = path.basename(name).replace(/[\\/:*?"<>|]/g, "_");
    const { canceled, filePath } = await dialog.showSaveDialog(win, { defaultPath: safe });
    if (canceled || !filePath) return { saved: false };
    await fs.promises.writeFile(filePath, Buffer.from(bytes));
    return { saved: true, path: filePath };
  });

  ipcMain.handle("app:quit", () => { quitting = true; app.quit(); });
}

app.whenReady().then(async () => {
  hardenSession();
  registerIpc();
  try {
    await startBackend();
  } catch (e) {
    dialog.showErrorBox("Excel Intelligence could not start", `${e.message}\n\n${logLines.slice(-8).join("\n")}`);
    app.quit();
    return;
  }
  createWindow();
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on("window-all-closed", () => { quitting = true; app.quit(); });

app.on("before-quit", () => {
  quitting = true;
  if (backend) {
    try {
      if (process.platform === "win32") spawn("taskkill", ["/pid", String(backend.pid), "/f", "/t"]);
      else backend.kill("SIGTERM");
    } catch { /* already gone */ }
    backend = null;
  }
});
