import { surface } from "./samples.mjs?v=8d619073d4ea";

// Only the demo argument is editable with these buttons. The swatch always
// comes from the checked return value, including after a hand edit.
const call = /^([ \t]*fn\s+demo\s*\(\s*\)\s*->\s*Surface\s*\{\s*surface\s*\(\s*)"((?:[^"\\\n]|\\.)*)"/m;
function material(report) {
  if (!report?.ok) return;
  let value;
  try {
    value = JSON.parse(report.output);
  } catch {
    return;
  }
  if (!value || typeof value.metallic !== "boolean" ||
      !Number.isInteger(value.roughness) || value.roughness < 0 || value.roughness > 1000) return;
  const channels = [value.red, value.green, value.blue];
  if (channels.some(n => !Number.isInteger(n) || n < 0 || n > 255)) return;
  const hex = channels.map(n => n.toString(16).padStart(2, "0")).join("");
  return {
    color: "#" + hex.toUpperCase(),
    finish: (value.metallic ? "Metallic" : "Nonmetallic") + " · Roughness " +
      (value.roughness / 1000).toFixed(3),
  };
}

export function surfaceControl($, run) {
  const editor = $("source"), panel = $("surface-control");
  const buttons = panel.querySelectorAll("button");
  for (const button of buttons) {
    button.onclick = () => {
      editor.value = editor.value.replace(call, (_, prefix) => prefix + JSON.stringify(button.value));
      editor.oninput();
      run();
    };
  }
  return function syncSurface(sample, report) {
    panel.hidden = sample !== surface;
    if (panel.hidden) return;
    const arg = call.exec(editor.value);
    for (const button of buttons) {
      button.disabled = !arg;
      button.setAttribute("aria-pressed", arg?.[2] === button.value);
    }
    $("hint").textContent = arg ? surface[1] : "Reset the example to restore the material buttons.";
    const result = material(report);
    $("surface-color").style.backgroundColor = result?.color ?? "";
    $("surface-hex").textContent = result?.color ?? "—";
    $("surface-finish").textContent = result?.finish ?? "No material result";
  };
}
