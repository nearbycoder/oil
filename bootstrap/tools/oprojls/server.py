"""LSP projections of Oil compiler reports and ocontext03 results."""

from collections import defaultdict
from pathlib import Path
from urllib.parse import unquote, urlsplit

from completion import Completions
from positions import Positions, apply_changes
from project import ContextError, require
from rename import Renamer


class Server:
    def __init__(self, project, send):
        self.project = project
        self.send = send
        self.encoding = None
        self.shutdown = False
        self.open = {}  # relative path -> (original URI, document version)
        self.published = {}  # path -> URI last sent with errors
        self.positions = {}
        self.renamer = Renamer(project)
        self.completions = Completions()

    def initialize(self, params):
        general = params.get("capabilities", {}).get("general", {})
        encodings = general.get("positionEncodings", [])
        require(isinstance(encodings, list), "invalid_encodings")
        self.encoding = next((e for e in encodings if e in ("utf-8", "utf-16")), "utf-16")
        return dict(capabilities=dict(positionEncoding=self.encoding,
                                      textDocumentSync=dict(openClose=True, change=2, save=True),
                                      definitionProvider=True, referencesProvider=True, hoverProvider=True,
                                      renameProvider=dict(prepareProvider=True),
                                      completionProvider=dict(triggerCharacters=[".", ":", "{", ","])),
                    serverInfo=dict(name="oprojls"))

    def path(self, uri):
        require(isinstance(uri, str) and uri, "invalid_uri")
        url = urlsplit(uri)
        require(url.scheme == "file" and url.netloc in ("", "localhost")
                and not url.query and not url.fragment, "invalid_uri")
        absolute = Path(unquote(url.path, errors="strict"))
        require(self.project.root in absolute.parents, "unknown_file")
        name = absolute.relative_to(self.project.root).as_posix()
        require(name in self.project.sources, "unknown_file")
        return name

    def uri(self, path):
        return self.open[path][0] if path in self.open else (self.project.root / path).as_uri()

    def lines(self, path):
        if path not in self.positions:
            self.positions[path] = Positions(self.project.sources[path], self.encoding)
        return self.positions[path]

    def location(self, file, start, end):
        path = self.project.paths[file]
        return dict(uri=self.uri(path), range=self.lines(path).span(start, end))

    def update(self, method, params):
        doc = params["textDocument"]
        uri = doc["uri"]
        path = self.path(uri)
        if method == "textDocument/didOpen":
            require(path not in self.open, "already_open")
        else:
            require(path in self.open and self.uri(path) == uri, "not_open")
        if method == "textDocument/didClose":
            self.project.replace(path, self.project.base[path])
            del self.open[path]
        elif method != "textDocument/didSave":
            version = doc["version"]
            require(type(version) is int, "invalid_version")
            if path in self.open:
                require(version > self.open[path][1], "stale_version")
                changes = params["contentChanges"]
            else:
                changes = [dict(text=doc["text"])]
            source = apply_changes(self.project.sources[path], changes, self.encoding)
            self.project.replace(path, source)
            self.open[path] = uri, version
        self.positions.pop(path, None)
        return path

    def publish(self, grouped, changed=None, changed_uri=None):
        # Clear errors even in unopened consumers. The edited document is
        # always published last, including a versioned empty acknowledgement.
        paths = sorted((self.published.keys() | grouped.keys()) - {changed})
        if changed is not None:
            paths.append(changed)
        published = {}
        for path in paths:
            uri = changed_uri if path == changed else self.uri(path)
            previous = self.published.get(path)
            if previous and previous != uri:
                self.send("textDocument/publishDiagnostics", dict(uri=previous, diagnostics=[]))
            params = dict(uri=uri, diagnostics=grouped.get(path, []))
            if path in self.open:
                params["version"] = self.open[path][1]
            self.send("textDocument/publishDiagnostics", params)
            if params["diagnostics"]:
                published[path] = uri
        self.published = published

    def notify(self, method, params):
        if method == "workspace/didChangeWatchedFiles":
            changed = None
        elif method in ("textDocument/didOpen", "textDocument/didChange",
                        "textDocument/didClose", "textDocument/didSave"):
            changed = self.update(method, params)
        else:
            return
        report = self.project.check()
        self.project.verify()
        grouped = defaultdict(list)
        for d in report["diagnostics"]:
            # A missing import can name a file outside the locked set.
            path = d["file"] if d["file"] in self.project.sources else changed or self.project.paths[0]
            grouped[path].append(dict(range=self.lines(path).diagnostic(d["byte"]), severity=1,
                                      code=d["code"], source="oil", message=d["message"], data=d))
        self.publish(grouped, changed, params["textDocument"]["uri"] if changed else None)

    def cursor(self, params):
        doc = params["textDocument"]
        path = self.path(doc["uri"])
        if "version" in doc:
            require(type(doc["version"]) is int and path in self.open
                    and doc["version"] == self.open[path][1], "stale_version")
        if "snapshot" in params:
            require(isinstance(params["snapshot"], str), "stale_snapshot")
        return path, self.lines(path).byte(params["position"])

    def rename(self, method, params):
        path, byte = self.cursor(params)
        snapshot = params.get("snapshot")
        if method == "textDocument/prepareRename":
            try:
                (start, end), name = self.renamer.plan(path, byte, None, snapshot)
            except ContextError as exc:
                if exc.code in ("rename_not_found", "reserved_name", "model_identity", "test_identity"):
                    return None
                raise
            return dict(range=self.lines(path).span(start, end), placeholder=name)
        replacement = params["newName"]
        require(isinstance(replacement, str), "invalid_identifier")
        edits = self.renamer.plan(path, byte, replacement, snapshot)
        changes = []
        for name, spans in edits.items():
            version = self.open[name][1] if name in self.open else None
            doc = dict(uri=self.uri(name), version=version)
            rows = [dict(range=self.lines(name).span(start, end), newText=replacement)
                    for start, end in spans]
            changes.append(dict(textDocument=doc, edits=rows))
        return dict(documentChanges=changes)

    def navigate(self, method, params):
        path, byte = self.cursor(params)
        ctx = self.project.index()
        query = dict(mode="refs", file=self.project.paths.index(path), byte=byte, sampleBytes=0)
        if "snapshot" in params:
            query["snapshot"] = params["snapshot"]
        try:
            selection = ctx.query(query)
        except ContextError as exc:
            if exc.code in ("no_symbol", "unresolved_reference"):
                return [] if method == "textDocument/references" else None
            raise
        declaration, = selection["declarations"]
        name = declaration["location"]
        definition = self.location(name["file"], name["byte"], name["endByte"])
        if method == "textDocument/definition":
            return definition
        if method == "textDocument/hover":
            return dict(contents=dict(kind="plaintext", value=declaration["signature"]))
        include = params["context"]["includeDeclaration"]
        require(type(include) is bool, "invalid_context")
        result = [definition] if include else []
        for ref in selection["references"]:
            result.append(self.location(ref["file"], ref["start"], ref["end"]))
        return result

    def request(self, method, params):
        if method in ("oil/check", "oil/state"):
            require(not params, "invalid_request")
        if method == "oil/check":
            return self.project.check()
        if method == "oil/state":
            return self.project.index().before
        if method in ("oil/context", "oil/page"):
            if "id" in params or "file" in params:
                require("snapshot" in params, "missing_snapshot")
            ctx = self.project.index()
            return ctx.query(params) if method == "oil/context" else ctx.page(params)
        if method == "oil/address":
            report = self.project.address(params)
            frame, = report["frames"]
            result = dict(imageSha256=params["imageSha256"], buildSnapshot=report["snapshot"],
                          target=report["target"], frame=frame, location=None)
            if frame["mapped"]:
                site = frame["location"]
                result["location"] = self.location(site["fileIndex"], site["byte"], site["byte"])
            return result
        if method in ("textDocument/references", "textDocument/definition", "textDocument/hover"):
            return self.navigate(method, params)
        if method in ("textDocument/prepareRename", "textDocument/rename"):
            return self.rename(method, params)
        if method == "textDocument/completion":
            path, byte = self.cursor(params)
            items = self.completions.suggest(self.project, path, byte, params.get("snapshot"))
            return dict(isIncomplete=True, items=items)
        raise ContextError("method_not_found")
