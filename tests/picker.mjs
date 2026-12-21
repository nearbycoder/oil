import assert from "node:assert/strict";
import { getEventListeners } from "node:events";
import { metrics } from "../site/charts.mjs";
import { picker, pickerTrigger } from "../site/picker.mjs";
import { samples, cut, surface, easing } from "../site/samples.mjs";

// Model only the DOM operations the picker uses. EventTarget provides real
// cancellation and AbortSignal handling. Rectangles are supplied by each test.
class Element extends EventTarget {
  children = [];
  style = {};
  attributes = new Map();
  classList = { toggle: (name, on) => (this[name] = on) };
  scrollTop = 0;

  append(el) {
    el.parentElement = this;
    this.children.push(el);
  }
  get firstElementChild() {
    return this.children[0];
  }
  contains(el) {
    return this === el || this.children.some((child) => child.contains(el));
  }
  setAttribute(name, value) {
    this.attributes.set(name, String(value));
  }
  getAttribute(name) {
    return this.attributes.get(name) ?? null;
  }
  removeAttribute(name) {
    this.attributes.delete(name);
  }
  set innerHTML(markup) {
    this.children = [];
    if (markup.startsWith("<button")) {
      const button = new Element();
      button.disabled = markup.includes(" disabled");
      this.append(button);
      button.innerHTML = markup.slice(markup.indexOf(">") + 1);
      return;
    }
    this.parts = { span: new Element(), path: new Element() };
    this.parts.path.setAttribute("d", markup.match(/<path d="([^"]+)"/)[1]);
  }
  querySelector(tag) {
    return this.parts[tag];
  }
  focus() {
    this.focusCalls = (this.focusCalls ?? 0) + 1;
    if (document.activeElement === this) return;
    const previous = document.activeElement;
    document.activeElement = this;
    previous?.dispatchEvent(new Event("blur"));
  }
  getBoundingClientRect() {
    return this.rect;
  }
  get offsetTop() {
    return 5 + this.parentElement.children.indexOf(this) * 44;
  }
  get offsetHeight() {
    if (this.hidden) return 0;
    if (this.getAttribute("role") === "option") return 44;
    const cap =
      parseFloat(this.style.maxHeight) ||
      Math.min(282, document.documentElement.clientHeight / 2);
    return Math.min(this.children.length * 44 + 12, cap);
  }
  get clientHeight() {
    return this.offsetHeight - 2;
  }
}
globalThis.window = new EventTarget();
globalThis.document = Object.assign(new EventTarget(), {
  createElement: () => new Element(),
  body: new Element(),
  documentElement: { clientWidth: 800, clientHeight: 600 },
});
function dispatch(target, type, origin = target) {
  const event = new Event(type, { cancelable: true });
  Object.defineProperty(event, "target", { value: origin });
  target.dispatchEvent(event);
  return event;
}
function rect(left, top, width = 180) {
  return { left, top, width, right: left + width, bottom: top + 40 };
}
function mount(id, label, choices, prerendered) {
  const root = new Element();
  root.id = id;
  root.dataset = { label };
  document.body.append(root);
  if (prerendered) root.innerHTML = pickerTrigger(choices[0]);
  const initial = root.firstElementChild;
  if (prerendered) assert.equal(initial.disabled, true);
  const changes = [];
  const selected = picker(root, choices, (i) => changes.push(i));
  const trigger = root.firstElementChild;
  if (prerendered) assert.equal(trigger, initial);
  trigger.rect = rect(30, 40);
  const layer = document.body.children.at(-1);
  const list = layer.firstElementChild;
  const options = list.children;
  assert.equal(root.contains(list), false);
  assert.equal(layer.style.position, "fixed");
  assert.equal(trigger.disabled, false);
  assert.equal(trigger.getAttribute("role"), "combobox");
  assert.equal(trigger.getAttribute("aria-controls"), list.id);
  assert.equal(list.getAttribute("role"), "listbox");
  assert.equal(list.getAttribute("aria-label"), label);
  assert.equal(trigger.getAttribute("aria-label"), label + ", " + choices[0]);
  assert.equal(selected(), 0);
  assert.deepEqual(changes, []);
  function check(active = null) {
    assert.equal(list.hidden, active === null);
    assert.equal(trigger.getAttribute("aria-expanded"), String(!list.hidden));
    assert.equal(
      trigger.getAttribute("aria-activedescendant"),
      options[active]?.id ?? null,
    );
    for (const [i, option] of options.entries()) {
      assert.equal(
        option.getAttribute("aria-selected"),
        String(selected() === i),
      );
      if (!list.hidden) assert.equal(option.active, active === i);
    }
  }
  check();
  function key(key, props = {}, time = 100) {
    const e = new Event("keydown", { cancelable: true });
    Object.defineProperty(e, "timeStamp", { value: time });
    trigger.onkeydown(Object.assign(e, { key, ...props }));
    return e.defaultPrevented;
  }
  return { trigger, list, layer, options, check, key, selected, changes };
}

assert.match(pickerTrigger("<a>&"), /&lt;a&gt;&amp;/);
const example = mount(
  "example",
  "Example",
  samples.map(([name]) => name),
  true,
);
const metric = mount("metric", "Metric", metrics, false);
const bounds = samples.findIndex(([name]) => name === "Bounds error");

// A preview never changes the committed value. Enter commits once and Escape
// restores the previous value, even after cycling through matching examples.
{
  const { trigger, check, key, selected, changes, options } = example;
  assert.equal(key("b", { ctrlKey: true }), false);
  assert.equal(key("Enter", { isComposing: true }), false);
  key("z");
  check();
  assert.equal(key("b"), true);
  check(2);
  key("B");
  check(bounds);
  key("b");
  check(2);
  key("o");
  check(bounds);
  assert.equal(selected(), 0);
  assert.equal(key("Enter"), true);
  check();
  assert.equal(selected(), bounds);
  assert.equal(trigger.querySelector("span").textContent, "Bounds error");
  assert.equal(
    trigger.querySelector("path").getAttribute("d"),
    options[bounds].querySelector("path").getAttribute("d"),
  );
  assert.equal(document.activeElement, trigger);
  key("Enter", { repeat: true });
  check();
  key("Enter");
  check(bounds);
  key("ArrowDown");
  check(0);
  key("ArrowUp");
  check(bounds);
  key("ArrowUp");
  check(samples.indexOf(cut));
  key("ArrowUp");
  check(samples.indexOf(surface));
  key("ArrowUp");
  check(samples.indexOf(easing));
  key("Home");
  check(0);
  assert.equal(key("Escape"), true);
  check();
  assert.equal(document.activeElement, trigger);
  assert.equal(key("Escape"), false);
  key("b");
  check(2);
  key("r", {}, 800);
  check(4);
  key("End");
  check(bounds);
  key(" ");
  check();
  assert.deepEqual(changes, [bounds]);
}

// Outside pointerdown, Tab, focus changes and window blur dismiss without
// cancelling the next interaction or refocusing the old trigger.
{
  const { trigger, check, key } = example;
  trigger.onclick();
  const calls = trigger.focusCalls;
  dispatch(document, "pointerdown", trigger);
  assert.equal(dispatch(trigger, "mousedown").defaultPrevented, true);
  check(bounds);
  assert.equal(
    dispatch(document, "pointerdown", metric.trigger).defaultPrevented,
    false,
  );
  check();
  assert.equal(trigger.focusCalls, calls);
  assert.equal(dispatch(trigger, "mousedown").defaultPrevented, false);
  metric.trigger.focus();
  metric.trigger.onclick();
  metric.check(0);
  const option = metric.options[1];
  dispatch(document, "pointerdown", option);
  const down = new Event("mousedown", { cancelable: true });
  metric.list.onmousedown(down);
  assert.equal(down.defaultPrevented, true);
  option.onpointermove({ pointerType: "mouse" });
  metric.check(1);
  option.onclick();
  metric.check();
  assert.deepEqual(metric.changes, [1]);
  assert.equal(document.activeElement, metric.trigger);

  trigger.onclick();
  const beforeTab = trigger.focusCalls;
  assert.equal(key("Tab", { shiftKey: true }), false);
  check();
  assert.equal(trigger.focusCalls, beforeTab);
  trigger.onclick();
  metric.trigger.focus();
  check();
  assert.equal(document.activeElement, metric.trigger);
  trigger.onclick();
  dispatch(window, "blur");
  check();
  assert.equal(getEventListeners(document, "pointerdown").length, 0);
  assert.equal(getEventListeners(window, "scroll").length, 0);
}

// Measure below first, flip when needed, follow the anchor, and constrain
// height without scrolling the page or snapping the list back on user scroll.
{
  const { trigger, layer, list, key, check } = example;
  trigger.onclick();
  assert.equal(layer.style.top, "87px");
  assert.equal(layer.style.left, "30px");
  assert.equal(layer.style.width, "216px");
  trigger.rect = rect(620, 520);
  dispatch(window, "scroll");
  assert.equal(layer.style.top, 520 - list.offsetHeight - 7 + "px");
  assert.equal(layer.style.left, "576px");
  document.documentElement.clientHeight = 240;
  trigger.rect = rect(300, 120, 250);
  dispatch(window, "resize");
  assert.equal(layer.style.width, "250px");
  assert.equal(layer.style.top, "8px");
  assert.equal(list.style.maxHeight, "105px");
  assert.ok(list.scrollTop > 0);
  list.scrollTop = 0;
  dispatch(window, "scroll", list);
  assert.equal(list.scrollTop, 0);
  key("End");
  assert.ok(list.scrollTop > 0);
  key("Home");
  assert.ok(list.scrollTop <= 5);
  trigger.rect = rect(30, -50);
  dispatch(window, "scroll");
  check();
  document.documentElement.clientHeight = 600;
}
{
  const { trigger, layer, list, check } = metric;
  const view = (window.visualViewport = Object.assign(new EventTarget(), {
    offsetLeft: 60,
    offsetTop: 120,
    width: 500,
    height: 400,
  }));
  trigger.rect = rect(320, 150);
  trigger.onclick();
  check(1);
  assert.equal(layer.style.left, "284px");
  assert.equal(layer.style.top, "197px");
  view.width = 200;
  view.height = 170;
  view.offsetLeft = 200;
  dispatch(view, "resize");
  assert.equal(layer.style.width, "184px");
  assert.equal(layer.style.left, "208px");
  assert.equal(list.style.maxHeight, "85px");
  view.offsetTop = 0;
  dispatch(view, "scroll");
  assert.equal(layer.style.top, "8px");
  // There is less than a full row on either side of the trigger.
  view.height = 110;
  trigger.rect = rect(220, 30);
  dispatch(view, "resize");
  assert.ok(list.offsetHeight >= list.children[0].offsetHeight);
  assert.ok(parseFloat(layer.style.top) + list.offsetHeight <= view.height);
  trigger.onclick();
  check();
  assert.equal(getEventListeners(view, "resize").length, 0);
}

// Revert a failed study load without firing a second fetch or stealing focus.
{
  const { selected, trigger, changes, check } = metric;
  const before = [...changes], calls = trigger.focusCalls;
  selected.restore(0);
  assert.equal(selected(), 0);
  assert.equal(trigger.focusCalls, calls);
  assert.deepEqual(changes, before);
  assert.equal(trigger.getAttribute("aria-label"), "Metric, " + metrics[0]);
  check();
}
