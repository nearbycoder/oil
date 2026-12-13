// Inlined after the persistence adapter. Opening the file or visiting the
// public site never contacts a server. Sharing is opt-in, on loopback only.
const roomURL = new URL(location.href)
if (roomURL.protocol === "http:" && roomURL.hostname === "127.0.0.1") {
  const panel = document.getElementById("sync")
  const style = document.createElement("style")
  style.textContent = `
    #sync { margin:10px 4px 0; display:flex; flex-wrap:wrap; align-items:center;
      gap:10px; color:#a9bcca; font-size:14px }
    #sync [role=status] { margin-right:auto; font-weight:600 }
    #sync[data-state=live] { color:#79edc7 }
    #sync[data-state=conflict], #sync[data-state=retrying] { color:#ffce65 }
    #sync button { min-height:38px; padding:6px 13px; border:1px solid #41566b;
      border-radius:7px; color:#f5f8f8; background:#1f2e40; font:inherit;
      font-weight:600; cursor:pointer }
    #sync button:hover { background:#2f4154 }
    #sync button:focus-visible { outline:2px solid #ffce65; outline-offset:2px }`
  document.head.append(style)
  const link = document.createElement("a")
  const shared = roomURL.searchParams.has("sync")
  if (shared) roomURL.searchParams.delete("sync")
  else roomURL.searchParams.set("sync", "")
  link.href = roomURL.href
  link.textContent = shared ? "Open offline editor" : "Join shared room"
  panel.append(link)
  if (shared) share(window.crossing, panel)
}

function share(editor, panel) {
  const status = document.createElement("span")
  status.setAttribute("role", "status")
  const load = document.createElement("button")
  const publish = document.createElement("button")
  load.textContent = "Load shared map"
  publish.textContent = "Replace shared map"
  panel.prepend(status, load, publish)
  const field = "X-Crossing-Version"
  let revision = null, edits = 0, dirty = false
  let timer, busy = false, conflict = null, pending = null

  function show(state, message) {
    panel.dataset.state = state
    panel.dataset.revision = revision ?? ""
    load.hidden = !conflict || !conflict.bytes.length
    publish.hidden = !conflict
    if (status.textContent !== message) status.textContent = message
  }
  function schedule(delay) {
    clearTimeout(timer)
    if (!busy && !conflict) timer = setTimeout(exchange, delay)
  }
  function same(a, b) {
    return a.length === b.length && a.every((value, i) => value === b[i])
  }
  function accept(next, bytes) {
    if (!same(editor.read(), bytes)) editor.apply(bytes)
    revision = next
    dirty = false
    conflict = null
  }
  function changed() {
    if (conflict) return
    show("saving", "Saving to the shared room…")
    schedule(0)
  }
  editor.subscribe(() => {
    edits++
    dirty = true
    changed()
  })
  load.onclick = () => {
    accept(conflict.next, conflict.bytes)
    show("checking", "Checking for newer edits…")
    schedule(0)
  }
  publish.onclick = () => {
    // Bind this explicit replacement to the displayed version. A newer
    // edit on the server causes a fresh conflict instead of a blind retry.
    revision = conflict.next
    conflict = null
    dirty = true
    changed()
  }
  window.addEventListener("beforeunload", event => {
    if (dirty) {
      event.preventDefault()
      event.returnValue = true
    }
  })

  async function exchange() {
    busy = true
    const controller = new AbortController()
    const deadline = setTimeout(() => controller.abort(), 8000)
    let delay = 750
    try {
      // Freeze a PUT across disconnects, even if the user edits again
      // before it is acknowledged. A retry may find its own commit.
      if (!pending && revision !== null && (dirty || revision === 0)) {
        pending = {bytes:editor.read(), edits}
      }
      const response = await fetch("/session", {
        method:pending ? "PUT" : "GET", body:pending?.bytes, cache:"no-store",
        headers:revision === null ? {} : {[field]:String(revision)},
        signal:controller.signal
      })
      const raw = response.headers.get(field)
      if (!raw || !/^\d+$/.test(raw)) throw new Error("Missing version")
      const next = Number(raw)
      if (response.status === 204) {
        if (pending) {
          if (next !== revision + 1) throw new Error("Wrong acknowledgement")
          dirty = edits !== pending.edits
        } else if (revision !== null && next !== revision) {
          throw new Error("Room changed")
        }
        revision = next
      } else if (response.status === (pending ? 409 : 200)) {
        const bytes = new Uint8Array(await response.arrayBuffer())
        if (pending && same(bytes, pending.bytes)) {
          revision = next
          dirty = edits !== pending.edits
        } else if (bytes.length && (!dirty || same(bytes, editor.read()))) {
          accept(next, bytes)
        } else {
          conflict = {next, bytes}
          show("conflict", "Your edits are unsaved. The shared map changed to revision " + next + ".")
        }
      } else {
        throw new Error("HTTP " + response.status)
      }
      pending = null
      if (!conflict) {
        if (dirty || revision === 0) {
          show("saving", "Saving to the shared room…")
          delay = 0
        } else {
          show("live", "Shared room · revision " + revision)
        }
      }
    } catch {
      show("retrying", dirty ? "Edits unsaved · retrying…" : "Room unavailable · retrying…")
      delay = 1500
    } finally {
      busy = false
      clearTimeout(deadline)
      schedule(delay)
    }
  }
  show("joining", "Joining the shared room…")
  exchange()
}
