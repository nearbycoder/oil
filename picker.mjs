import { escapeHTML } from "./view.mjs?v=1402eae56b14";
export function pickerTrigger(label) {
  return (
    '<button type="button" disabled><span>' +
    escapeHTML(label) +
    '</span><svg aria-hidden="true" viewBox="0 0 20 20"><path d="m5 8 5 5 5-5"/></svg></button>'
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
      '<span></span><svg aria-hidden="true" viewBox="0 0 20 20"><path d="M4 10l4 4 8-8"/></svg>';
    el.firstChild.textContent = label;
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
    trigger.firstChild.textContent = choices[i];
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
