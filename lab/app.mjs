import { gutter, highlight } from "../view.mjs?v=8d619073d4ea";
import { examples } from "./examples.mjs?v=8d619073d4ea";
import { explain, locate, prefixFor, search, stage } from "./lab.mjs?v=8d619073d4ea";

const $ = selector => document.querySelector(selector);
const editor = $("#source");
const picker = $("#example");
const status = $("#status");
const slider = $("#slider");
const frame = $("#frame");
const stdout = $("#stdout");
const message = $("#message");
const runButton = $("#run");
const repo = "https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/";
const drafts = new Map();
const maxBytes = 32768;
let example, modules, compiler, controller, delay, position, image;
let running = false;

async function fetchAsset(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error("Could not load " + url.split("?")[0] + ". Reload to try again.");
  return response;
}

function link(text, href) {
  const element = document.createElement("a");
  element.href = href;
  element.textContent = text;
  return element;
}

function showStatus(text, state = "") {
  status.textContent = text;
  status.dataset.state = state;
}

function sync() {
  $(".gutter").scrollTop = $("#color").scrollTop = editor.scrollTop;
  $("#color").scrollLeft = editor.scrollLeft;
}

function colorize() {
  const text = editor.value;
  const color = $("#color");
  // Leave very large pastes visible and editable without building an
  // unbounded syntax-highlighted DOM on the browser's UI thread.
  editor.classList.toggle("plain", text.length > maxBytes);
  if (text.length > maxBytes) {
    color.textContent = $(".gutter").textContent = "";
    return;
  }
  if (position) {
    const { start, end } = position;
    const render = part => highlight(part).slice(0, -1);
    color.innerHTML = render(text.slice(0, start)) + "<mark>"
      + (render(text.slice(start, end)) || " ") + "</mark>" + highlight(text.slice(end));
  } else {
    color.innerHTML = highlight(text);
  }
  $(".gutter").textContent = gutter(text);
  sync();
}

function clearReport() {
  if (position) {
    position = null;
    colorize();
  }
  editor.removeAttribute("aria-invalid");
  $("#problem").hidden = frame.hidden = stdout.hidden = true;
  $("#report").scrollTop = 0;
  message.textContent = "";
}

function stop() {
  clearTimeout(delay);
  controller?.abort();
  running = false;
  runButton.classList.add("gold");
  $("#run span").textContent = "Run";
}

// Every edit invalidates the old module. Repeated slider input may reuse
// the validated bytes, but each call to main still gets fresh memory.
async function build(run) {
  stop();
  clearReport();
  const prefix = prefixFor(example, modules);
  const source = editor.value;
  if (source.length > maxBytes || new TextEncoder().encode(source).length > maxBytes) {
    showStatus("Source too large", "error");
    message.textContent = "Reduce main.oil to 32 KiB of UTF-8 or less.";
    return;
  }
  controller = new AbortController();
  const { signal } = controller;
  if (run) {
    running = true;
    runButton.classList.remove("gold");
    $("#run span").textContent = "Stop";
  }
  try {
    if (!image) {
      showStatus("Compiling…");
      const result = await stage({ compiler, source: prefix + source }, signal);
      if (signal.aborted) return;
      if (result.error) {
        if (!Number.isInteger(result.offset)) throw new Error(result.error);
        position = locate(prefix, source, result.offset);
        colorize();
        showStatus("Compiler error", "error");
        $("#problem").hidden = false;
        $("#diagnostic").textContent = result.error;
        $("#hint-text").textContent = explain(result.error);
        $("#jump").hidden = !position;
        if (position) {
          editor.setAttribute("aria-invalid", "true");
          $("#jump").textContent = `Jump to line ${position.line}, byte column ${position.column} ↗`;
        } else {
          $("#hint-text").textContent += " Check the included library source at bundle byte " + result.offset + ".";
        }
        return;
      }
      image = result.bytes;
    }
    if (!run) {
      showStatus("Checked", "ok");
      message.textContent = "Compiled successfully. Run to see the new output.";
      return;
    }
    showStatus("Running…");
    const input = example.control ? Number(slider.value) : undefined;
    const result = await stage({ bytes: image, input }, signal);
    if (signal.aborted) return;
    if (result.error) throw new Error(result.error);
    if (result.frame) {
      frame.getContext("2d").putImageData(new ImageData(result.frame, 128, 96), 0, 0);
      frame.hidden = false;
    }
    if (result.stdout.length) {
      stdout.textContent = new TextDecoder().decode(result.stdout);
      stdout.hidden = false;
    } else if (!result.frame) {
      message.textContent = "Finished without writing to stdout.";
    }
    showStatus("Ran · " + image.length + " B Wasm", "ok");
  } catch (error) {
    if (!signal.aborted) {
      showStatus(image ? "Run failed" : "Check failed", "error");
      message.textContent = error.message;
    }
  } finally {
    if (!signal.aborted) stop();
  }
}

function select(id) {
  if (example) drafts.set(example.id, editor.value);
  example = examples.find(item => item.id === id) ?? examples[0];
  picker.value = example.id;
  editor.value = drafts.get(example.id) ?? example.source;
  editor.setSelectionRange(0, 0);
  editor.scrollTop = editor.scrollLeft = 0;
  image = position = null;
  colorize();
  $("#guide").textContent = example.guide;
  $("#input").hidden = !example.control;
  if (example.control) {
    $("#input label").textContent = example.control;
    slider.min = example.min ?? 0;
    slider.max = example.max ?? 100;
    $("output").value = slider.value = example.initial;
  }
  const files = $("#files");
  files.hidden = !example.files;
  files.replaceChildren("Included ");
  for (const path of example.files ?? [])
    files.append(link(path, repo + "lib/" + path));
  build(editor.value === example.source);
}

function openLesson(id) {
  select(id);
  const url = new URL(location.href);
  url.searchParams.set("example", example.id);
  url.hash = "workbench";
  history.replaceState(null, "", url);
}

picker.onchange = () => openLesson(picker.value);
editor.onscroll = sync;
editor.oninput = () => {
  stop();
  image = position = null;
  clearReport();
  colorize();
  showStatus("Edited");
  delay = setTimeout(() => build(false), 400);
};
editor.onkeydown = event => {
  if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
    event.preventDefault();
    build(true);
  }
};
slider.oninput = () => {
  $("output").value = slider.value;
  stop();
  delay = setTimeout(() => build(true), 90);
};
$("#jump").onclick = () => {
  const mark = $("#color mark");
  editor.focus();
  editor.setSelectionRange(position.start, position.end);
  editor.scrollTop = mark.offsetTop - editor.clientHeight / 2;
  editor.scrollLeft = mark.offsetLeft - editor.clientWidth / 2;
  sync();
};
runButton.onclick = () => {
  if (!running) build(true);
  else { stop(); showStatus("Stopped"); }
};
$("#reset").onclick = () => {
  editor.value = example.source;
  select(example.id);
};
$("#save").onclick = () => {
  const bundle = new Blob([prefixFor(example, modules), editor.value], { type: "text/plain" });
  const url = URL.createObjectURL(bundle);
  const file = link("", url);
  file.download = example.id + ".oil";
  file.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};

async function start() {
  for (const group of new Set(examples.map(item => item.group))) {
    const options = document.createElement("optgroup");
    options.label = group;
    for (const { id, title } of examples.filter(item => item.group === group))
      options.append(new Option(title, id));
    picker.append(options);
  }
  [compiler, modules] = await Promise.all([
    fetchAsset("./compiler.wasm?v=8d619073d4ea").then(response => response.arrayBuffer()).then(bytes => WebAssembly.compile(bytes)),
    fetchAsset("./modules.json?v=8d619073d4ea").then(response => response.json()),
  ]);
  for (const control of [picker, editor, runButton, $("#reset"), $("#save"), ...document.querySelectorAll("#results button")])
    control.disabled = false;
  select(new URL(location.href).searchParams.get("example"));
}

function resultRow(item) {
  const row = document.createElement("li");
  const content = document.createElement("div");
  const links = document.createElement("div");
  links.className = "links";
  if (item.path) {
    links.append(link(item.path + " · L" + item.line, repo + "lib/" + item.path + "#L" + item.line));
    const group = item.group === "helpers" ? "" : item.group + "/";
    links.append(link("Guide ↗", repo + "lib/" + group + "README.md"));
  } else {
    links.append(link("Builtin ↗", repo + "agent/builtins.json"));
  }
  const support = document.createElement(item.example || item.wasm ? "span" : "div");
  support.textContent = item.example ? "Bundled" : item.wasm ? "Wasm checked" : "Linux reference";
  links.append(support);
  const signature = document.createElement("code");
  signature.innerHTML = highlight(item.signature);
  content.append(links, signature);
  row.append(content);
  if (item.example) {
    const button = document.createElement("button");
    button.className = "link";
    const lesson = examples.find(entry => entry.id === item.example);
    button.disabled = !compiler;
    button.textContent = "Open example ↑";
    button.setAttribute("aria-label", "Open example · " + lesson.title + " · " + item.name);
    button.onclick = () => {
      openLesson(item.example);
      $("#workbench").scrollIntoView();
      picker.focus({ preventScroll: true });
    };
    row.append(button);
  }
  return row;
}

async function library() {
  const items = await (await fetchAsset("./library.json?v=8d619073d4ea")).json();
  const query = $("#search"), group = $("#group"), available = $("#available");
  for (const name of [...new Set(items.map(item => item.group))].sort())
    group.append(new Option(name, name));
  const results = $("#results");
  let matches;
  function more() {
    const start = results.childElementCount;
    for (const item of matches.slice(start, start + 12)) results.append(resultRow(item));
    $("#more").hidden = results.childElementCount >= matches.length;
    $("#count").textContent = matches.length
      ? "Showing " + results.childElementCount + " of " + matches.length + " signatures"
      : "No matches. Try a shorter search or clear a filter.";
  }
  function filter() {
    matches = search(items, query.value, group.value, available.checked);
    results.replaceChildren();
    more();
  }
  for (const control of [query, group, available]) {
    control.disabled = false;
    control.oninput = filter;
  }
  $("#more").onclick = more;
  filter();
}

start().catch(error => {
  showStatus("Compiler unavailable", "error");
  message.textContent = error.message;
});
library().catch(error => { $("#count").textContent = error.message; });
