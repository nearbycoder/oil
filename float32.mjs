// The browser compiler accepts one source string. Resolve just this example's
// bundled module, never a path taken from the editor.
const directive = /^(\s*(?:\/\/[^\n]*\n\s*)*)use[ \t]+float32[ \t]*;/;
const size = text => new TextEncoder().encode(text).length;
export async function cameraRequest(execute, request, loadLibrary) {
  const { source, action } = request;
  if (!directive.test(source)) return execute(request);
  const library = await loadLibrary();
  // Oil requires all constants to precede all functions. Leave the editor
  // intact between these two parts, blanking only the import on its own line.
  const split = library.search(/^fn /m);
  if (split < 0) throw Error("Invalid float32.oil. Reload the page to try again.");
  const head = library.slice(0, split), tail = library.slice(split);
  const visible = source.replace(directive, (match, before) => before.padEnd(match.length));
  const report = execute({ ...request, source: head + visible + "\n" + tail });
  const start = size(head), end = start + size(visible);
  const lines = head.split("\n").length - 1;
  for (const diagnostic of report.diagnostics) {
    if (diagnostic.byte > end) {
      // An unterminated block can consume the first token in the library.
      const rows = source.split("\n");
      diagnostic.line = rows.length;
      diagnostic.column = Array.from(rows.at(-1)).length + 1;
      diagnostic.byte = end - start;
    } else if (diagnostic.byte >= start) {
      diagnostic.byte -= start;
      diagnostic.line -= lines;
    }
  }
  for (const key of ["definitions", "constants"]) {
    for (const entry of report[key] ?? []) {
      if (entry.byte >= start && entry.byte < end) entry.byte -= start;
      else {
        entry.file = "float32.oil";
        if (entry.byte > end) entry.byte -= end - start + 1;
      }
    }
  }
  if (action === "format" && report.ok) {
    // The shipped library is already formatted. Never replace the editor
    // unless both pieces round-trip exactly.
    if (!report.output.startsWith(head) || !report.output.endsWith(tail))
      throw Error("Could not separate float32.oil from the formatted program.");
    report.output = "use float32;\n" + report.output.slice(head.length, -tail.length).trim() + "\n";
  }
  return report;
}
