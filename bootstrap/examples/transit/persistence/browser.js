
// Wasm owns validation, history, replay and map compaction. The host only
// moves files between Oil and storage. Return copies, never live Wasm views.
const fileArea = new Uint8Array(api.memory.buffer, 131072 + 1700000 * 8, 1048576)
const fileControl = id => document.getElementById(id)
const fileStatus = fileControl("file-status")
const localKey = "oil.crossing.v2:" + location.pathname
const offline = location.protocol !== "http:" || location.hostname !== "127.0.0.1" ||
  !new URLSearchParams(location.search).has("sync")
const listeners = new Set()
function fileMessage(message, error = false) {
  fileStatus.textContent = message
  fileStatus.toggleAttribute("data-error", error)
}
function updateFiles() {
  const watching = cells[217] === 1n
  fileControl("undo").disabled = watching || cells[214] <= cells[216]
  fileControl("redo").disabled = watching || cells[214] >= cells[215]
  fileControl("watch").disabled = cells[214] === 0n
  const title = watching ? "Exit replay" : "Watch replay"
  if (fileControl("watch").textContent !== title) fileControl("watch").textContent = title
  for (const id of ["save-map", "open", "reset"]) fileControl(id).disabled = watching
}
function readFile(map = false) {
  call(map ? 10 : 9)
  return fileArea.slice(0, Number(cells[63]))
}
function openFile(bytes) {
  if (!(bytes instanceof Uint8Array) || bytes.length > fileArea.length)
    throw Error("Expected an OTRP file up to 1 MiB.")
  fileArea.set(bytes)
  call(8, bytes.length)
  if (cells[63]) {
    const code = Number(cells[63])
    throw Error("Invalid OTRP at slot " + Math.floor(code / 256) + " (reason " + code % 256 + ").")
  }
  refresh(stage.contains(document.activeElement))
  updateFiles()
}
window.crossing = Object.freeze({
  read: () => readFile(),
  apply: openFile,
  subscribe(callback) {
    listeners.add(callback)
    return () => listeners.delete(callback)
  }
})
function changed() {
  if (offline) {
    try {
      const bytes = readFile()
      let raw = ""
      for (let i = 0; i < bytes.length; i += 8192)
        raw += String.fromCharCode(...bytes.subarray(i, i + 8192))
      localStorage.setItem(localKey, btoa(raw))
      fileMessage("Edits saved in this browser. Save a replay to share the full history.")
    } catch {
      fileMessage("Browser storage unavailable. Save a replay to keep your edits.", true)
    }
  } else fileMessage("")
  for (const listener of listeners) listener()
}
function download(map) {
  const a = document.createElement("a")
  a.href = URL.createObjectURL(new Blob([readFile(map)], {type:"application/octet-stream"}))
  a.download = map ? "crossing-map.otrp" : "crossing-replay.otrp"
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 30000)
}
fileControl("save-map").onclick = () => download(true)
fileControl("save-replay").onclick = () => download(false)
fileControl("open").onclick = () => fileControl("file").click()
fileControl("file").onchange = async event => {
  const file = event.target.files[0]
  if (!file) return
  event.target.value = ""
  try {
    if (file.size > fileArea.length) throw Error("File exceeds 1 MiB.")
    openFile(new Uint8Array(await file.arrayBuffer()))
    changed()
  } catch (error) { fileMessage(error.message + " Current map unchanged.", true) }
}
fileControl("undo").onclick = () => send(11)
fileControl("redo").onclick = () => send(12)
fileControl("watch").onclick = () => send(13)
fileControl("reset").onclick = () => {
  if (!confirm("Replace this map and its history with the starting network?")) return
  call(0, scale)
  refresh()
  updateFiles()
  changed()
}
stage.addEventListener("keydown", event => {
  if ((!event.ctrlKey && !event.metaKey) || event.altKey || event.isComposing || focused === 12) return
  const key = event.key.toLowerCase()
  if (key !== "z" && key !== "y") return
  event.preventDefault()
  send(key === "y" || event.shiftKey ? 12 : 11)
})
for (const a of document.querySelectorAll("nav a")) {
  const url = new URL(location.href)
  url.searchParams.set("scale", new URL(a.href).searchParams.get("scale"))
  a.href = url.href
}
if (offline) {
  try {
    const stored = localStorage.getItem(localKey)
    if (stored) {
      openFile(Uint8Array.from(atob(stored), char => char.charCodeAt(0)))
      fileMessage("Opened your last edit. Save a replay to share the full history.")
    } else fileMessage("Save a map for a fresh start or a replay to share the full history.")
  } catch {
    fileMessage("Could not restore a local save. Save a replay before leaving.", true)
  }
}
updateFiles()
