// Injected into a private copy. The top-level editor stays offline while
// two iframes on the Oil origin edit the same room through public controls.
if (window === window.top) {
  const proof = document.createElement("pre")
  proof.id = "proof"
  document.body.append(proof)
  const clients = []
  function client() {
    const frame = document.createElement("iframe")
    frame.src = "/?sync&scale=1"
    document.body.append(frame)
    clients.push(frame)
    return frame.contentWindow
  }
  const panel = win => win.document.querySelector("#sync")
  const state = win => panel(win)?.dataset.state
  const revision = win => Number(panel(win)?.dataset.revision)
  const live = (win, n) => state(win) === "live" && revision(win) === n
  const same = (a, b) => a.length === b.length && a.every((x,i) => x === b[i])
  function check(value, message) {
    if (!value) throw Error(message)
  }
  async function until(test, what) {
    for (let i = 0; i < 200; i++) {
      if (test()) return
      await new Promise(resolve => setTimeout(resolve, 50))
    }
    throw Error(what + " " + clients.map(f => panel(f.contentWindow)?.textContent))
  }
  function key(win, key) {
    win.document.getElementById("stage").dispatchEvent(new win.KeyboardEvent("keydown",
      {key, bubbles:true, cancelable:true}))
  }
  function speed(win, value) {
    key(win, "l")
    key(win, "Backspace")
    win.document.getElementById("dwell").dispatchEvent(new win.InputEvent("input",
      {inputType:"insertText", data:String(value), bubbles:true}))
    key(win, "Enter")
    const bytes = win.crossing.read()
    check(bytes[bytes.length - 2] === value + 1, "Wrong speed")
    return bytes
  }
  try {
    const offlineMap = speed(window, 9)
    const offlineKey = "oil.crossing.v2:" + location.pathname
    const saved = localStorage.getItem(offlineKey)
    check(saved && !state(window), "Offline save missing")
    const a = client()
    await until(() => live(a, 1), "First participant")
    const b = client()
    await until(() => live(b, 1), "Second participant")
    const start = a.crossing.read()
    check(same(start, b.crossing.read()) && !same(start, offlineMap), "Room seed")
    const closed = speed(a, 0)
    await until(() => live(a, 2) && live(b, 2), "Close route")
    check(same(closed, b.crossing.read()), "Close missing at peer")
    a.document.getElementById("undo").click()
    await until(() => live(b, 3), "Undo")
    check(same(start, b.crossing.read()), "Undo mismatch")
    a.document.getElementById("redo").click()
    await until(() => live(b, 4), "Redo")
    check(same(closed, b.crossing.read()), "Redo mismatch")

    // Lose one real acknowledgement and queue a second edit while the
    // browser is uncertain about the first. The retry must not duplicate it.
    const network = a.fetch.bind(a)
    let drop = true
    a.fetch = async (...args) => {
      const response = await network(...args)
      if (drop && args[1].method === "PUT") {
        drop = false
        throw Error("Dropped acknowledgement")
      }
      return response
    }
    speed(a, 4)
    await until(() => state(a) === "retrying", "Dropped acknowledgement")
    const faster = speed(a, 7)
    await until(() => live(a, 6) && live(b, 6), "Recover acknowledgement")
    check(!drop && same(faster, b.crossing.read()), "Lost later edit")

    a.fetch = async () => { throw Error("Disconnected") }
    await until(() => state(a) === "retrying", "Disconnect")
    const local = speed(a, 2)
    const remote = speed(b, 5)
    await until(() => live(b, 7), "Remote edit")
    a.fetch = network
    await until(() => state(a) === "conflict", "Concurrent edits")
    check(same(local, a.crossing.read()) && same(remote, b.crossing.read()), "Silent overwrite")
    const updated = speed(b, 3)
    await until(() => live(b, 8), "Later remote edit")
    const buttons = panel(a).querySelectorAll("button")
    buttons[1].click()
    await until(() => state(a) === "conflict", "Replacement guard")
    check(same(local, a.crossing.read()) && same(updated, b.crossing.read()), "Unguarded replacement")
    buttons[0].click()
    await until(() => live(a, 8), "Load shared map")
    check(same(updated, a.crossing.read()), "Load mismatch")

    a.fetch = async () => { throw Error("Disconnected") }
    await until(() => state(a) === "retrying", "Second disconnect")
    const winner = speed(a, 6)
    speed(b, 1)
    await until(() => live(b, 9), "Other participant")
    a.fetch = network
    await until(() => state(a) === "conflict", "Explicit replacement")
    buttons[1].click()
    await until(() => live(a, 10) && live(b, 10), "Replace shared map")
    check(same(winner, b.crossing.read()), "Replacement mismatch")
    check(saved === localStorage.getItem(offlineKey) && same(offlineMap, window.crossing.read()),
      "Room changed offline save")
    proof.textContent = JSON.stringify({ok:true, revision:10, bytes:Array.from(winner)})
  } catch (error) {
    proof.textContent = JSON.stringify({error:String(error), stack:error.stack})
  } finally {
    for (const frame of clients) frame.remove()
  }
}
