import { escapeHTML } from "./view.mjs?v=a67149ac22ca";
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
  "Bounds error": "M8 3H4v18h4M16 3h4v18h-4M12 8v5m0 3v.5",
};
function labelMarkup(label) {
  const path = glyphs[label] ?? "m7 6-6 6 6 6m10-12 6 6-6 6";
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
  root.append(list);
  let selected = 0,
    active = 0,
    prefix = "",
    timer;
  const options = choices.map((label, i) => {
    const el = document.createElement("div");
    el.id = root.id + "-" + i;
    el.setAttribute("role", "option");
    el.innerHTML =
      labelMarkup(label) +
      '<svg class="checkmark" aria-hidden="true" viewBox="0 0 20 20"><path d="M4 10l4 4 8-8"/></svg>';

    el.onclick = () => commit(i);
    el.onpointermove = (e) => {
      if (e.pointerType === "mouse") highlight(i);
    };
    el.onmousedown = (e) => e.preventDefault();
    list.append(el);
    return el;
  });
  function highlight(i) {
    active = (i + options.length) % options.length;
    trigger.setAttribute("aria-activedescendant", options[active].id);
    options.forEach((el, k) => el.classList.toggle("active", active === k));
    const item = options[active];
    if (item.offsetTop < list.scrollTop) list.scrollTop = item.offsetTop;
    if (item.offsetTop + item.offsetHeight > list.scrollTop + list.clientHeight)
      list.scrollTop = item.offsetTop + item.offsetHeight - list.clientHeight;
  }
  function close() {
    list.hidden = true;
    prefix = "";
    trigger.setAttribute("aria-expanded", "false");
    trigger.removeAttribute("aria-activedescendant");
  }
  function open() {
    trigger.focus({ preventScroll: true });
    list.hidden = false;
    trigger.setAttribute("aria-expanded", "true");
    highlight(selected);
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
  trigger.onclick = () => (list.hidden ? open() : close());
  trigger.onkeydown = (e) => {
    const k = e.key;
    if (k === "Escape" || k === "Tab") {
      close();
      return;
    }
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    if (k === "Enter" || k === " ") {
      e.preventDefault();
      if (list.hidden) open();
      else commit(active);
      return;
    }
    if (["Home", "End", "ArrowDown", "ArrowUp"].includes(k)) {
      e.preventDefault();
      if (list.hidden) open();
      highlight(
        k === "Home"
          ? 0
          : k === "End"
            ? options.length - 1
            : active + (k === "ArrowDown" ? 1 : -1),
      );
    } else if (k.length === 1) {
      e.preventDefault();
      clearTimeout(timer);
      prefix += k.toLowerCase();
      timer = setTimeout(() => (prefix = ""), 600);
      const i = choices.findIndex((s) => s.toLowerCase().startsWith(prefix));
      if (i >= 0) {
        if (list.hidden) open();
        highlight(i);
      }
    }
  };
  document.addEventListener("pointerdown", (e) => {
    if (!root.contains(e.target)) close();
  });
  trigger.addEventListener("blur", close);
  commit(0, false);
  return () => selected;
}
