# Excel Intelligence - desktop shell

Electron wrapper that turns the web app into a Windows program. It starts the bundled Python
engine on a random local port and shows the UI in a locked-down window.

## How it fits together

```
main.js        starts Python, opens the window, exposes a few IPC calls
preload.js     the only bridge into the page (contextIsolation, sandbox, no Node)
runtime/       built by scripts/prepare-runtime.mjs - embeddable Python + backend + wheels
release/       electron-builder output (installer)
```

Security choices, all deliberate:

- `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true`.
- The page can call exactly four IPC handlers: app info, open the data folder, save-as, quit.
  Each validates its arguments; save-as rejects non-bytes, empty files and anything over 200 MB.
- CSP is injected on every response: no inline scripts, no remote origins, `connect-src 'self'`.
- Navigation away from `http://127.0.0.1:<port>` is blocked, new windows are denied, webviews
  cannot be attached, and every permission request is refused.
- The engine binds to 127.0.0.1 only and is killed when the app quits.

## Build

```bash
cd desktop
node scripts/prepare-runtime.mjs     # downloads embeddable Python 3.10 + win_amd64 wheels (~1-2 min)
npm install
npm run dist:win                     # -> release/Excel-Intelligence-Setup-1.0.0.exe
```

Building the Windows installer on Linux works because `signAndEditExecutable` is off (no
code signing certificate is used, so Windows SmartScreen will warn on first run).

## Run the shell in development

```bash
cd desktop && npm start             # uses the system python3 and ../frontend/dist
```
