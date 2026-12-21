export const escapeHTML = (s) =>
  s.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
export function gutter(text) {
  return text
    .split("\n")
    .map((_, i) => i + 1)
    .join("\n");
}
export function highlight(text) {
  const re = /\/\/[^\n]*|"(?:\\.|[^"\\])*"|[a-zA-Z_]\w*|\d+/g;
  const records = new Set();
  let declaring = false;
  let html = "",
    start = 0;
  for (const m of text.matchAll(re)) {
    html += escapeHTML(text.slice(start, m.index));
    const word = m[0];
    start = m.index + word.length;
    const cls = word.startsWith("//")
      ? "comment"
      : word.startsWith('"')
        ? "str"
        : /^(use|const|record|try|match|fn|if|else|let|in|with|fold|for|export|native|needs)$/.test(
              word,
            )
          ? "kw"
          : declaring || records.has(word) || /^(result|u8|u16|u32|u64|bytes|bool|unit)$/.test(word)
            ? "ty"
            : /^\d|^(true|false)$/.test(word)
              ? "num"
              : text[start] === "("
                ? "fn"
                : "";
    if (cls !== "comment") {
      if (declaring) records.add(word);
      declaring = word === "record";
    }
    html += '<span class="' + cls + '">' + escapeHTML(word) + "</span>";
  }
  return html + escapeHTML(text.slice(start)) + "\n";
}
export function checked(result) {
  return (
    "✓ Checked  ·  " +
    result.reused +
    " / " +
    result.definitions.length +
    " definitions reused"
  );
}
export function measurement(environment, spread = false) {
  const description = {
    freestanding: "Oil programs use the self-hosted compiler and Linux system calls.",
    streams: "Self-hosted Oil and GNU coreutils read identical bytes through a pipe.",
    commands: "Oil frontends use C engines, including PCRE2 and libjq.",
  }[environment.suite] ?? "JSON projection uses yyjson.";
  return (
    "Median of " +
    environment.runs +
    " runs on one Linux CPU. " +
    (spread
      ? "Dots mark individual measurements. Each range shows the minimum and maximum. "
      : "") +
    description
  );
}
