// Appended to a private copy of the generated module by verify.py.
// Replay through the DOM while wall time is frozen within this task.
function dispatch([key, x, y]) {
  const target = document.activeElement
  if (key === "tap") {
    const box = canvas.getBoundingClientRect()
    const clientX = box.left + x * box.width / 784
    const clientY = box.top + y * box.height / 552
    const hit = document.elementFromPoint(clientX, clientY)
    hit.dispatchEvent(new PointerEvent("pointerdown", {clientX, clientY, isPrimary:true, bubbles:true, cancelable:true}))
  } else if (key === "text") {
    if (target.id !== "dwell") throw Error("Text control has no DOM focus")
    target.dispatchEvent(new InputEvent("input", {inputType:"insertText", data:x, bubbles:true}))
  } else {
    const shiftKey = key === "Shift+Tab"
    target.dispatchEvent(new KeyboardEvent("keydown", {key:shiftKey ? "Tab" : key, shiftKey, bubbles:true, cancelable:true}))
  }
}

function checkControls(tree) {
  for (const node of tree.children) {
    const el = document.getElementById(node.key)
    if (node.role === "label") {
      if (!el || !el.textContent.startsWith(node.name)) throw Error("Stale status")
      continue
    }
    const has = s => node.states?.includes(s) || false
    const role = node.role === "list-box-option" ? "option" : node.role === "slider" ? "spinbutton" : node.role
    if (!el || el.getAttribute("role") !== role || !el.getAttribute("aria-label").startsWith(node.name) ||
        has("focused") !== (el === document.activeElement) || has("disabled") !== el.disabled ||
        (node.range && el.getAttribute("aria-valuenow") !== String(node.range[0])) ||
        (role === "switch" && el.getAttribute("aria-checked") !== String(has("checked"))) ||
        (role === "option" && el.getAttribute("aria-selected") !== String(has("selected"))))
      throw Error("Invalid DOM control " + node.key)
  }
}

async function checkpoint() {
  const {state, tree} = snapshot()
  checkControls(tree)
  const rgba = graphics.getImageData(0, 0, canvas.width, canvas.height).data
  const rgb = new Uint8Array(canvas.width * canvas.height * 3)
  for (let i = 0, j = 0; i < rgba.length; i += 4) {
    rgb[j++] = rgba[i]
    rgb[j++] = rgba[i+1]
    rgb[j++] = rgba[i+2]
  }
  const hash = await crypto.subtle.digest("SHA-256", rgb)
  const frame = Array.from(new Uint8Array(hash), v => v.toString(16).padStart(2, "0")).join("")
  return {state, tree, frame}
}

const evidence = document.createElement("pre")
evidence.id = "proof"
document.body.append(evidence)
try {
  const results = [checkpoint()]
  for (const event of recording) {
    dispatch(event)
    results.push(checkpoint())
  }
  // Check the real animation callback's 50 ms boundary independently.
  const before = snapshot().state.tick
  dispatch([" "])
  const start = last
  advance(start + 49)
  if (snapshot().state.tick !== before) throw Error("Early step")
  advance(start + 150)
  if (snapshot().state.tick !== before + 3) throw Error("Missing 20 Hz steps")
  dispatch([" "])
  advance(start + 300)
  if (snapshot().state.tick !== before + 3) throw Error("Paused simulation advanced")
  evidence.textContent = JSON.stringify(await Promise.all(results))
} catch (error) {
  evidence.textContent = JSON.stringify({error:String(error)})
}
