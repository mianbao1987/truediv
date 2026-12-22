const { ipcRenderer, contextBridge } = require("electron");
contextBridge.exposeInMainWorld("client", {
  on: (callback) =>
    ipcRenderer.on("message", (_event, message) => callback(message)),
  command: (command, value) => ipcRenderer.send("command", command, value),
  box: (rect) => ipcRenderer.send("box", rect),
});
