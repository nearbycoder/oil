import { escapeHTML } from "./view.mjs?v=8d619073d4ea";
const glyphs = {
  "Wall time (ms)": "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Zm-9-5v5l4 2",
  "CPU time (ms)":
    "M5 5h14v14H5zM9 9h6v6H9zM9 2v3m6-3v3m-6 14v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3",
  "Peak RSS (MiB)": "M2 13h5l3-9 5 16 3-7h4",
  "File size (KiB)": "M5 3h9l5 5v13H5zM14 3v6h5M9 13h6m-6 4h4",
  "Safe division": "M5 12h14M11 6h2v1h-2zM11 17h2v1h-2z",
  "Game tick":
    "M7 6h10c3 0 4 6 5 11 0 3-3 3-6-1H8c-3 4-6 4-6 1 1-5 2-11 5-11ZM6 11h4m-2-2v4m7-1h.3m2-2h.3",
  "Byte hash": "M10 3 6 21M18 3l-4 18M4 9h17M3 15h17",
  "Typed failures": "M12 2 3 6v6c0 5 9 10 9 10s9-5 9-10V6zM8 12l3 3 5-6",
  Records: "M4 4h16v16H4zM4 10h16M10 10v10",
  "Camera name": "M3 6h12v12H3zM15 10l6-3v10l-6-3",
  "Camera ease": "M3 4v17h18M6 17c10 0 3-12 15-12",
  Surface: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM7 12a5 5 0 0 1 5-5M4 16q8-6 16 0",
  "Shot cut": "M3 6h18v12H3zM14 3v18M6 9h1m3 0h1m6 0h1M6 15h1m3 0h1m6 0h1",
  "Bounds error": "M8 3H4v18h4M16 3h4v18h-4M12 8v5m0 3v.5",
};
function labelMarkup(label) {
  const path =
    glyphs[label] ?? "m2 7 10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5";
  return (
    '<svg class="choice-icon" aria-hidden="true" viewBox="0 0 24 24"><path d="' +
    path +
    '"/></svg><span>' +
    escapeHTML(label) +
    "</span>"
  );
}
export function pickerTrigger(label) {
  return (
    '<button type="button" disabled>' +
    labelMarkup(label) +
    '<span class="chevron"><svg aria-hidden="true" viewBox="0 0 20 20"><path d="m5 8 5 5 5-5"/></svg></span></button>'
  );
}

function mountList(trigger, list, alignRight) {
  // Keep the picker styles, but escape the studio's overflow and stacking context.
  const layer = document.createElement("div");
  layer.className = "picker";
  layer.style.position = "fixed";
  Object.assign(list.style, {
    position: "relative",
    inset: "auto",
    width: "100%",
  });
  layer.append(list);
  document.body.append(layer);

  const margin = 8;
  const gap = 7;
  let natural;
  // Visual viewport offsets account for zoom and the on-screen keyboard.
  return function position(measure = true) {
    const rect = trigger.getBoundingClientRect();
    const view = window.visualViewport;
    const x = view?.offsetLeft ?? 0;
    const y = view?.offsetTop ?? 0;
    const width = view?.width ?? document.documentElement.clientWidth;
    const height = view?.height ?? document.documentElement.clientHeight;
    if (
      width <= 2 * margin ||
      height <= 2 * margin ||
      rect.bottom <= y ||
      rect.top >= y + height ||
      rect.right <= x ||
      rect.left >= x + width
    )
      return false;

    const menuWidth = Math.min(Math.max(216, rect.width), width - 2 * margin);
    const left = alignRight ? rect.right - menuWidth : rect.left;
    layer.style.width = menuWidth + "px";
    layer.style.left =
      Math.max(x + margin, Math.min(left, x + width - margin - menuWidth)) +
      "px";

    // Measure with the stylesheet's normal height cap before choosing a side.
    if (measure) {
      list.style.maxHeight = "";
      natural = list.offsetHeight;
    }
    const below = y + height - margin - rect.bottom - gap;
    const above = rect.top - gap - y - margin;
    const up = below < natural && above > below;
    // Allow overlap on exceptionally short screens so at least one row fits.
    const menuHeight = Math.min(
      natural,
      height - 2 * margin,
      Math.max(56, up ? above : below),
    );
    const top = up ? rect.top - gap - menuHeight : rect.bottom + gap;
    list.style.maxHeight = menuHeight + "px";
    layer.style.top =
      Math.max(y + margin, Math.min(top, y + height - margin - menuHeight)) +
      "px";
    return true;
  };
}

// Select-only combobox. DOM focus stays on the trigger while the active
// descendant moves independently from the committed value.
export function picker(root, choices, change) {
  const name = root.dataset.label;
  if (!root.firstElementChild) root.innerHTML = pickerTrigger(choices[0]);
  const trigger = root.firstElementChild;
  const list = document.createElement("div");
  list.className = "options";
  list.hidden = true;
  list.id = root.id + "-options";
  list.setAttribute("role", "listbox");
  list.setAttribute("aria-label", name);
  trigger.type = "button";
  trigger.setAttribute("role", "combobox");
  trigger.setAttribute("aria-controls", list.id);
  trigger.setAttribute("aria-haspopup", "listbox");
  trigger.disabled = false;
  const position = mountList(trigger, list, root.id === "metric");
  let selected = 0,
    active = 0,
    prefix = "",
    typedAt = 0,
    listeners;
  const options = choices.map((label, i) => {
    const el = document.createElement("div");
    el.id = root.id + "-" + i;
    el.setAttribute("role", "option");
    el.innerHTML =
      labelMarkup(label) +
      '<svg class="checkmark" aria-hidden="true" viewBox="0 0 20 20"><path d="M4 10l4 4 8-8"/></svg>';

    el.onclick = () => commit(i);
    el.onpointermove = (e) => {
      if (e.pointerType === "mouse" && i !== active) highlight(i);
    };
    list.append(el);
    return el;
  });
  // Prevent a blur before the click on an option or the open trigger.
  const keepFocus = (e) => e.preventDefault();
  list.onmousedown = keepFocus;
  function highlight(i) {
    active = (i + options.length) % options.length;
    trigger.setAttribute("aria-activedescendant", options[active].id);
    options.forEach((el, k) => el.classList.toggle("active", active === k));
    reveal();
  }
  function reveal() {
    const item = options[active];
    if (item.offsetTop < list.scrollTop) list.scrollTop = item.offsetTop;
    if (item.offsetTop + item.offsetHeight > list.scrollTop + list.clientHeight)
      list.scrollTop = item.offsetTop + item.offsetHeight - list.clientHeight;
  }
  function close() {
    listeners?.abort();
    list.hidden = true;
    active = selected;
    prefix = "";
    trigger.setAttribute("aria-expanded", "false");
    trigger.removeAttribute("aria-activedescendant");
  }
  function reposition(e) {
    if (e.target === list) return;
    if (position(e.type === "resize")) reveal();
    else close();
  }
  function open(i = selected) {
    if (!list.hidden) return highlight(i);
    trigger.focus({ preventScroll: true });
    list.hidden = false;
    if (!position()) return close();
    trigger.setAttribute("aria-expanded", "true");
    listeners = new AbortController();
    const { signal } = listeners;
    document.addEventListener(
      "pointerdown",
      (e) => {
        if (!trigger.contains(e.target) && !list.contains(e.target)) close();
      },
      { capture: true, signal },
    );
    trigger.addEventListener("mousedown", keepFocus, { signal });
    trigger.addEventListener("blur", close, { signal });
    window.addEventListener("blur", close, { signal });
    window.addEventListener("scroll", reposition, { capture: true, signal });
    window.addEventListener("resize", reposition, { signal });
    window.visualViewport?.addEventListener("scroll", reposition, { signal });
    window.visualViewport?.addEventListener("resize", reposition, { signal });
    highlight(i);
  }
  function commit(i, notify = true) {
    const changed = i !== selected;
    selected = i;
    trigger.querySelector("span").textContent = choices[i];
    trigger
      .querySelector("path")
      .setAttribute("d", options[i].querySelector("path").getAttribute("d"));
    trigger.setAttribute("aria-label", name + ", " + choices[i]);
    options.forEach((el, k) => el.setAttribute("aria-selected", i === k));
    close();
    if (notify) trigger.focus({ preventScroll: true });
    if (changed && notify) change(i);
  }
  function typeahead(key, time) {
    if (time - typedAt >= 600) prefix = "";
    typedAt = time;
    const letter = key.toLowerCase();
    // Cycle on a repeated initial. Try the current match first when refining it.
    prefix = prefix === letter ? letter : prefix + letter;
    const start = active + (prefix.length === 1 ? 1 : 0);
    for (let offset = 0; offset < choices.length; offset++) {
      const i = (start + offset) % choices.length;
      if (choices[i].toLowerCase().startsWith(prefix)) return open(i);
    }
    prefix = "";
  }
  trigger.onclick = () => (list.hidden ? open() : close());
  trigger.onkeydown = (e) => {
    if (e.isComposing) return;
    const k = e.key;
    if (k === "Tab") {
      close();
      return;
    }
    if (k === "Escape" && !list.hidden) {
      e.preventDefault();
      e.stopPropagation();
      close();
      trigger.focus({ preventScroll: true });
      return;
    }
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    if (k === "Enter" || k === " ") {
      e.preventDefault();
      if (e.repeat) return;
      if (list.hidden) open();
      else commit(active);
      return;
    }
    if (["Home", "End", "ArrowDown", "ArrowUp"].includes(k)) {
      e.preventDefault();
      prefix = "";
      open(
        k === "Home"
          ? 0
          : k === "End"
            ? options.length - 1
            : active + (k === "ArrowDown" ? 1 : -1),
      );
    } else if (k.length === 1) {
      e.preventDefault();
      typeahead(k, e.timeStamp);
    }
  };
  commit(0, false);
  const read = () => selected;
  read.restore = (index) => commit(index, false);
  return read;
}
