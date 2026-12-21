import { easing } from "./samples.mjs?v=8d619073d4ea";

// The slider edits one argument. Only Oil evaluates the camera curve.
const call = /^([ \t]*fn\s+demo\s*\(\s*\)\s*->\s*u32\s*\{\s*camera_ease\s*\(\s*)(\d+)(?=\s*\)\s*})/m;
const view = new DataView(new ArrayBuffer(4));
function unpack(bits) {
  if (!/^\d+$/.test(bits) || Number(bits) > 4294967295) return;
  view.setUint32(0, Number(bits));
  const value = view.getFloat32(0);
  return Number.isFinite(value) ? value : undefined;
}

export function easingControl($, run) {
  const editor = $("source"), slider = $("ease-time");
  slider.oninput = () => {
    view.setFloat32(0, slider.value / 100);
    editor.value = editor.value.replace(call, (_, prefix) => prefix + view.getUint32(0));
    editor.oninput();
  };
  slider.onchange = () => run();
  return function syncEasing(sample, report) {
    $("ease-control").hidden = $("ease-files").hidden = sample !== easing;
    if (sample !== easing) return;
    const time = unpack(call.exec(editor.value)?.[2]);
    slider.disabled = !(time >= 0 && time <= 1);
    $("hint").textContent = slider.disabled
      ? "Reset the example to restore the time slider."
      : easing[1];
    if (slider.disabled) {
      $("ease-percent").textContent = "—";
      slider.removeAttribute("aria-valuetext");
    } else {
      slider.value = Math.round(time * 100);
      $("ease-percent").textContent = slider.value + "%";
      slider.setAttribute("aria-valuetext", slider.value + "% of the shot");
    }
    const position = !slider.disabled && report?.ok ? unpack(report.output) : undefined;
    $("ease-value").textContent = position === undefined ? "—" : Number(position.toPrecision(7));
    $("ease-travel").style.width = position >= 0 && position <= 1 ? position * 100 + "%" : "0%";
  };
}
