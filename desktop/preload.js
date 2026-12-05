const { contextBridge, ipcRenderer } = require("electron");

// The only surface the page gets. No Node, no fs, no shell: every call is an explicit IPC handler.
contextBridge.exposeInMainWorld("desktop", {
  isDesktop: true,
  info: () => ipcRenderer.invoke("app:info"),
  openDataFolder: () => ipcRenderer.invoke("app:open-data"),
  saveAs: (name, bytes) => ipcRenderer.invoke("app:save-as", name, bytes),
  quit: () => ipcRenderer.invoke("app:quit"),
});
