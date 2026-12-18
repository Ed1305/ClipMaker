const { contextBridge, ipcRenderer, webUtils } = require("electron");

contextBridge.exposeInMainWorld("cm", {
  engineInfo: () => ipcRenderer.invoke("engine:info"),
  onEngine: (cb) => {
    ipcRenderer.on("engine:ready", (_e, info) => cb({ type: "ready", info }));
    ipcRenderer.on("engine:restarted", (_e, info) => cb({ type: "ready", info }));
    ipcRenderer.on("engine:error", (_e, message) => cb({ type: "error", message }));
  },
  pickVideo: () => ipcRenderer.invoke("dialog:video"),
  pickFile: (filters) => ipcRenderer.invoke("dialog:file", filters),
  pickFolder: () => ipcRenderer.invoke("dialog:folder"),
  openPath: (p) => ipcRenderer.invoke("shell:open", p),
  showItem: (p) => ipcRenderer.invoke("shell:show", p),
  openExternal: (u) => ipcRenderer.invoke("shell:external", u),
  loginItem: (on) => ipcRenderer.invoke("app:loginItem", on),
  version: () => ipcRenderer.invoke("app:version"),
  metaLogin: (appId, version) => ipcRenderer.invoke("meta:login", { appId, version }),
  pathForFile: (file) => (webUtils && webUtils.getPathForFile ? webUtils.getPathForFile(file) : file.path),
});
