import { cut } from "./samples.mjs?v=2fbdd86077aa";

// Change only the example's CUT literal. Preserve formatting and edits
// to the exported functions. Oil still decides whether the cut is valid.
const literal = /^(const\s+CUT\s*:\s*u64\s*=\s*)(\d+)(?=\s*;)/;
export function cutControl($, run) {
  const editor = $("source"), slider = $("cut-frame");
  const first = Number(slider.min), end = Number(slider.max);
  slider.oninput = () => {
    editor.value = editor.value.replace(literal, (_, prefix) => prefix + slider.value);
    editor.oninput();
  };
  // Keep dragging responsive. Check and evaluate once when the edit commits.
  slider.onchange = () => run();
  return function syncCut(sample) {
    $("cut-control").hidden = sample !== cut;
    if (sample !== cut) return;
    const frame = Number(literal.exec(editor.value)?.[2]);
    slider.disabled = !(frame >= first && frame <= end);
    if (slider.disabled) {
      $("cut-number").textContent = "—";
      $("chase-frames").textContent = $("wheel-frames").textContent = "";
      slider.removeAttribute("aria-valuetext");
      $("hint").textContent = `Set CUT to a frame from ${first} through ${end} or reset the example to use the slider.`;
      return;
    }
    $("hint").textContent = cut[1];
    slider.value = frame;
    const chase = frame - first, wheel = end - frame;
    $("cut-number").textContent = frame;
    $("chase-frames").textContent = chase + "f";
    $("wheel-frames").textContent = wheel + "f";
    slider.setAttribute("aria-valuetext", `Frame ${frame}, chase ${chase} frames, wheel ${wheel} frames`);
    slider.style.setProperty("--cut", (100 * chase) / (end - first) + "%");
  };
}
