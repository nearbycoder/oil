// Run inside a private copy of the generated module, after editor startup.
const proof = document.createElement("pre")
proof.id = "proof"
document.body.append(proof)
function check(ok, what) { if (!ok) throw Error(what) }
const state = () => snapshot().state
const unpack = text => Uint8Array.from(atob(text), char => char.charCodeAt(0))
const eq = (a, b) => a.length === b.length && a.every((n, i) => n === b[i])
const click = id => document.getElementById(id).click()
function type(keys) {
  for (const key of keys) {
    const target = document.activeElement
    const code = {"!":"Enter", "~":"Backspace"}[key] || key
    const e = target.id === "dwell" && code.length === 1
      ? new InputEvent("input", {data:code, inputType:"insertText", bubbles:true})
      : new KeyboardEvent("keydown", {key:code, bubbles:true, cancelable:true})
    target.dispatchEvent(e)
  }
}
async function choose(bytes) {
  const transfer = new DataTransfer()
  transfer.items.add(new File([bytes], "trip.otrp"))
  const input = document.getElementById("file")
  input.files = transfer.files
  await input.onchange({target:input})
}
async function exercise() {
  const replay = unpack(testFiles.replay)
  const map = unpack(testFiles.map)
  const editor = window.crossing
  if (location.search.includes("restore")) {
    check(eq(editor.read(), replay) && state().tick === 10, "offline restoration")
    return {restored:state().applied}
  }
  check(state().applied === 14 && fileControl("undo").disabled, "demo baseline")
  let changes = 0
  const unsubscribe = editor.subscribe(() => changes++)
  const downloads = {}
  HTMLAnchorElement.prototype.click = function() { downloads[this.download] = this.href }
  type("l0!")
  click("save-map")
  type(".l17!")
  check(state().notice === 6 && changes === 1, "rejected edit")
  type("5!.l16!.l~!.")
  check(state().lastStepHash === testFiles.hash && changes === 4, "session")
  click("save-replay")
  click("undo")
  check(state().routes[0][6] === 16, "undo speed")
  click("redo")
  check(eq(editor.read(), replay) && changes === 6, "redo bytes")
  type("zd2!")
  check(fileControl("redo").disabled && !eq(editor.read(), replay), "branch")
  const log = editor.read()
  for (const invalid of [replay.slice(0, -1), new Uint8Array(1048577), unpack(testFiles.invalid)]) {
    let rejected = false
    try { editor.apply(invalid) } catch { rejected = true }
    check(rejected && eq(editor.read(), log), "bad file changed history")
  }
  editor.apply(replay)
  check(changes === 8 && state().tick === 10, "remote echo")
  click("watch")
  send(4, 5)
  check(state().tick === 5 && eq(editor.read(), replay), "playback changed saved data")
  type("r")
  check(state().tick === 10 && !state().playing, "exit replay")
  type("r")
  send(4, 20)
  check(!state().playing && state().lastStepHash === testFiles.hash, "playback hash")
  editor.apply(unpack(testFiles.legacy))
  type(".")
  check(state().lastStepHash === "6263852880224473851", "v1 playback")
  // Maximum count and tick. Verify the final record and reject its mutation.
  const full = new Uint8Array(1048576)
  full.set(replay.subarray(0, 16))
  const dataView = new DataView(full.buffer)
  dataView.setUint32(12, 65535, true)
  for (let i = 1; i <= 65535; i++) {
    dataView.setUint32(i * 16, i, true)
    dataView.setUint32(i * 16 + 4, 65535, true)
    full[i * 16 + 8] = 1
  }
  editor.apply(full)
  check(state().tick === 65535 && eq(editor.read(), full), "maximum replay")
  full[full.length - 1] = 1
  let badSlot = false
  try { editor.apply(full) } catch (e) { badSlot = e.message.includes("65535") }
  check(badSlot && editor.read()[full.length - 1] === 0, "last slot rejection")
  editor.apply(unpack(testFiles.empty))
  check(state().applied === 0 && fileControl("watch").disabled, "empty map")
  unsubscribe()
  for (const [name, expected] of [["map", map], ["replay", replay]]) {
    const response = await fetch(downloads["crossing-" + name + ".otrp"])
    const saved = new Uint8Array(await response.arrayBuffer())
    check(eq(saved, expected), "download " + name)
    await choose(saved)
    check(eq(editor.read(), expected), "open " + name)
  }
  await choose(replay.slice(0, -1))
  check(fileStatus.hasAttribute("data-error") && eq(editor.read(), replay), "failed file import")
  check(changes === 8, "unsubscribe")
  return {hash:testFiles.hash, changes, maximumBytes:full.length}
}
try { proof.textContent = JSON.stringify(await exercise()) }
catch (error) { proof.textContent = JSON.stringify({error:String(error), stack:error.stack}) }
