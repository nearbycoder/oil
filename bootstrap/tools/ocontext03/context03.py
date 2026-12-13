"""Project-scoped, read-only Oil context shared by editor and headless clients."""

from bisect import bisect_right
from collections import defaultdict, deque
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import platform
import re
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent
SCHEMA = "oil.project.context.v1"
HOSTS = {("Linux", "x86_64"): "linux-x64", ("Linux", "aarch64"): "linux-arm64",
         ("Darwin", "arm64"): "macos-arm64"}
GROUPS = ("files", "declarations", "tests", "samples", "references")
MEMBERS = ("parameters", "typeParameters", "fields", "variants")


class ContextError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def require(ok, code):
    if not ok:
        raise ContextError(code)


def encode(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, sort_keys=True)


def run(code, *cmd, cwd=None):
    result = subprocess.run(cmd, cwd=cwd, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    require(result.returncode == 0, code)
    return result.stdout


def capture(project, work):
    """Use only opack's verified paths. Check the private copy again with oagent."""
    host = HOSTS.get((platform.system(), platform.machine()))
    require(host, "unsupported_host")
    pack = work / "opack"
    run("build", TOOLS / "opack/build.sh", pack, host)
    graph = json.loads(run("lock", pack, "graph-locked", project))
    files = [{k: mod[k] for k in ("path", "package", "sha256")} for mod in graph["modules"]]
    directory = work / "source"
    directory.mkdir()
    manifest = (project / "Oil.pack").read_bytes()
    lock = (project / "Oil.lock").read_bytes()
    require(sha256(manifest).hexdigest() == graph["manifestSha256"], "stale_snapshot")
    (directory / "Oil.pack").write_bytes(manifest)
    (directory / "Oil.lock").write_bytes(lock)
    sources = []
    for info in files:
        path = info["path"]
        source = (project / path).read_bytes()
        require(sha256(source).hexdigest() == info["sha256"], "stale_snapshot")
        source.decode("utf-8")
        sources.append(source)
        dest = directory / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(source)

    agent = json.loads(run("check", TOOLS / "oagent/oagent", "context", directory, "main"))
    paths = [file["path"] for file in files]
    require(paths == agent["context"]["files"], "stale_files")
    collect = work / "collect"
    run("build", HERE / "build.sh", collect)
    index = json.loads(run("index", collect, *paths, cwd=directory))
    require(agent["context"]["total"] == len(index["rows"]), "stale_symbol")
    state = dict(target=agent["target"], snapshot=agent["snapshot"], files=files,
                 sessionSnapshot=index["sessionSnapshot"], manifestSha256=graph["manifestSha256"],
                 lockSha256=sha256(lock).hexdigest(), declarations=[], tests=[])
    for row, _, test in index["rows"]:
        state["declarations"].append(row)
        if test:
            state["tests"].append(dict(file=paths[row["file"]], name=row["name"]))
    require(json.loads(run("lock", pack, "graph-locked", project)) == graph, "stale_snapshot")
    return state, tuple(sources), index


def uint(n, top, code="invalid_request"):
    require(type(n) is int and 0 <= n <= top, code)
    return n


def qualified(file, row):
    scope = file["package"] + ("::" + file["path"] if row.get("private") else "")
    return scope + "::" + row["name"]


class Context:
    """One immutable locked application. Reopen after edits, passing before to guard it."""

    def __init__(self, project, before=None, *, token_count=None):
        try:
            with tempfile.TemporaryDirectory() as tmp:
                state, self.sources, index = capture(Path(project).absolute(), Path(tmp).absolute())
        except UnicodeDecodeError as exc:
            raise ContextError("invalid_utf8") from exc
        except OSError as exc:
            raise ContextError("io") from exc
        if before is not None:
            require(encode(before) == encode(state), "stale_snapshot")
        self._state = state
        self._names = defaultdict(list)
        self._sites = [[] for _ in self.sources]
        self._declarations = []
        self._tests = {}
        self._incoming = defaultdict(list)
        self._outgoing = defaultdict(list)
        self._index(index)
        self._count = token_count or (lambda s: len(s.encode("utf-8")))
        self._cached = None

    @property
    def before(self):
        return deepcopy(self._state)

    def _index(self, index):
        for row, detail, test in index["rows"]:
            i, f = row["id"], row["file"]
            file = self._state["files"][f]
            base = index["files"][f]["start"]
            # oindex uses combined offsets for declarations and argument lists,
            # file-local offsets for identifiers. No separator enters a result.
            calls = detail.pop("calls")
            detail["bodyStart"] -= base
            decl = dict(detail, **row, package=file["package"], qualified=qualified(file, detail))
            self._declarations.append(decl)
            self._names[row["name"]].append(i)
            self._names[decl["qualified"]].append(i)
            if test:
                self._tests[i] = dict(file=file["path"], name=row["name"])

            def site(location, target):
                location.pop("combinedByte")
                self._sites[f].append((location["byte"], location["endByte"], target))

            site(detail["location"], i)
            for kind in MEMBERS:
                for member in detail.get(kind, ()):
                    loc = member["location"]
                    if kind == "parameters" or row["kind"] == "model":
                        loc.pop("combinedByte")
                    else:
                        site(loc, i)

            for call in calls:
                loc = call.pop("location")
                target = call["target"]
                site(loc, target)
                if target is None:
                    continue
                if "callEnd" in call:
                    call["callEnd"] -= base
                    call["arguments"] = [None if span is None else [b - base for b in span]
                                         for span in call["arguments"]]
                ref = dict(call, owner=i, file=f, start=loc["byte"], end=loc["endByte"],
                           line=loc["line"], column=loc["column"])
                self._outgoing[i].append(ref)
                self._incoming[target].append(ref)
        for sites in self._sites:
            sites.sort()

    def _root(self, selector):
        if selector.keys() == {"id"}:
            return uint(selector["id"], len(self._declarations) - 1, "missing_root")
        if selector.keys() == {"name"}:
            name = selector["name"]
            require(isinstance(name, str) and name, "invalid_name")
            ids = self._names.get(name)
            require(ids, "missing_root")
            require(len(ids) == 1, "ambiguous_name")
            return ids[0]
        require(selector.keys() in ({"file", "byte"}, {"file", "line", "column"}), "invalid_request")
        f = uint(selector["file"], len(self.sources) - 1, "invalid_position")
        source = self.sources[f]
        if "byte" in selector:
            at = uint(selector["byte"], len(source), "invalid_position")
        else:
            line = uint(selector["line"], len(source) + 1, "invalid_position")
            column = uint(selector["column"], len(source) + 1, "invalid_position")
            require(line and column, "invalid_position")
            start = 0
            for _ in range(line - 1):
                start = source.find(b"\n", start) + 1
                require(start, "invalid_position")
            at = start + column - 1
            require(at <= len(source) and b"\n" not in source[start:at], "invalid_position")
        sites = self._sites[f]
        pos = bisect_right(sites, (at, len(source) + 1)) - 1
        require(pos >= 0 and at < sites[pos][1], "no_symbol")
        target = sites[pos][2]
        require(target is not None, "unresolved_reference")
        return target

    def _select(self, mode, selector):
        if mode in ("tests", "all"):
            require(not selector, "invalid_request")
            ids = self._tests if mode == "tests" else range(len(self._declarations))
            return None, dict.fromkeys(ids, 0)
        if mode == "effect":
            require(selector.keys() == {"name"} and isinstance(selector["name"], str)
                    and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,255}", selector["name"]), "invalid_request")
            return None, {d["id"]: 0 for d in self._declarations if selector["name"] in d["effects"]}
        require(mode in ("impact", "deps", "refs"), "invalid_request")
        root = self._root(selector)
        distances = {root: 0}
        if mode != "refs":
            edges, other = (self._incoming, "owner") if mode == "impact" else (self._outgoing, "target")
            pending = deque([root])
            while pending:
                i = pending.popleft()
                for edge in edges.get(i, ()):
                    j = edge[other]
                    if j not in distances:
                        distances[j] = distances[i] + 1
                        pending.append(j)
        return root, distances

    def _query(self, request):
        selector = request.copy()
        mode = selector.pop("mode", None)
        guard = selector.pop("snapshot", self._state["snapshot"])
        require(guard == self._state["snapshot"], "stale_snapshot")
        size = uint(selector.pop("sampleBytes", 256), 2097152)
        root, distances = self._select(mode, selector)
        ids = sorted(distances)
        declarations = [dict(self._declarations[i], distance=distances[i]) for i in ids]
        if mode == "refs":
            refs = self._incoming.get(root, [])
        else:
            refs = [site for i in ids for site in self._outgoing.get(i, ()) if site["target"] in distances]
        touched = {row["file"] for row in declarations}
        touched.update(site["file"] for site in refs)
        files = [dict(file=i, path=file["path"], package=file["package"])
                 for i, file in enumerate(self._state["files"]) if mode == "all" or i in touched]
        members = set(ids)
        if mode == "refs":
            members.update(site["owner"] for site in refs)
        tests = [self._tests[i] for i in sorted(members) if i in self._tests]
        samples = []
        if root is not None and size:
            row = self._declarations[root]
            f, start, end = row["file"], row["start"], row["end"]
            source = self.sources[f]
            stop = min(start + size, end)
            while stop < end and source[stop] & 0xc0 == 0x80:
                stop -= 1
            samples.append(dict(id=root, file=f, start=start, end=stop,
                                source=source[start:stop].decode(), omittedBytes=end - stop))
        return dict(schema=SCHEMA, ok=True, mode=mode, root=root,
                    target=self._state["target"], snapshot=guard, sessionSnapshot=self._state["sessionSnapshot"],
                    files=files, declarations=declarations, references=refs, tests=tests, samples=samples)

    def query(self, request):
        """Return all selected facts as independent values, with no page envelope."""
        require(isinstance(request, dict), "invalid_request")
        return deepcopy(self._query(request))

    def page(self, request):
        """Return a compact, budgeted JSON line as a dict. Send 'next' back as 'cursor'."""
        require(isinstance(request, dict), "invalid_request")
        query = request.copy()
        budget = uint(query.pop("budget", 4096), 65536, "invalid_budget")
        require(budget, "invalid_budget")
        cursor = query.pop("cursor", "")
        require(isinstance(cursor, str) and (cursor or "cursor" not in request), "invalid_cursor")
        pages = self._cached
        if pages is None or pages.key != encode(query):
            pages = self._cached = _Pages(query, self._query(query))
        return deepcopy(pages.page(cursor, budget, self._count))


PAGE = "oil.project.context.page.v1"
# The wire repeats neither object keys nor fields implied by the file table.
COLUMNS = {
    "files": "file path package",
    "declarations": "id file start end bodyStart distance kind name signature effects location",
    "references": "owner target file start end line column kind name",
    "tests": "file name",
    "samples": "id file start end source omittedBytes",
}
COLUMNS = {group: fields.split() for group, fields in COLUMNS.items()}
LOCATION = ("byte", "endByte", "line", "column")


def map_locations(declaration, transform):
    declaration["location"] = transform(declaration["location"])
    for key in MEMBERS:
        if key in declaration:
            declaration[key] = [dict(m, location=transform(m["location"])) for m in declaration[key]]


def pack(group, row):
    keys = COLUMNS[group]
    if group == "declarations":
        row = row.copy()
        map_locations(row, lambda site: [site[k] for k in LOCATION])
    result = [group] + [row[k] for k in keys]
    if group == "declarations":
        result.append({k: v for k, v in row.items() if k not in keys and k not in ("qualified", "package")})
    if group == "references" and "callEnd" in row:
        result.extend([row["callEnd"], row["arguments"]])
    return result


def unpack(result, data, files):
    group = data[0]
    row = dict(zip(COLUMNS[group], data[1:]))
    if group == "files":
        files[row["file"]] = row
    if group == "declarations":
        row.update(data[-1])
        file = files[row["file"]]
        map_locations(row, lambda values: dict(zip(LOCATION, values), file=row["file"]))
        row["package"] = file["package"]
        row["qualified"] = qualified(file, row)
    if group == "references" and len(data) > 1 + len(COLUMNS[group]):
        row["callEnd"], row["arguments"] = data[-2:]
    result[group].append(row)


def fit(limit, make, budget, count):
    """Grow from one row (or scalar), then bisect. Only return measured pages."""
    lo, hi, best = 0, 1, None
    while lo < limit:
        candidate = make(hi)
        if count(encode(candidate) + "\n") <= budget:
            lo, best = hi, candidate
            hi = min(2 * hi, limit)
        else:
            break
    while hi - lo > 1:
        mid = (lo + hi) // 2
        candidate = make(mid)
        if count(encode(candidate) + "\n") <= budget:
            lo, best = mid, candidate
        else:
            hi = mid
    return best


class _Pages:
    """Cache one query. A continuation binds the request, snapshot, row and scalar."""

    def __init__(self, query, result):
        self.key = encode(query)
        self.header = dict(schema=PAGE, ok=True, snapshot=result["snapshot"])
        self.first = {k: result[k] for k in ("target", "sessionSnapshot", "mode", "root")}
        self.seed = (self.key + result["snapshot"]).encode()
        self.rows = [pack(group, row) for group in GROUPS for row in result[group]]
        self.fragment = (None, "")

    def cursor(self, row, char=0):
        if row == len(self.rows):
            return None
        position = "%x.%x." % (row, char)
        return position + sha256(self.seed + position.encode()).hexdigest()[:24]

    def page(self, cursor, budget, count):
        header = self.header.copy()
        i = char = 0
        if cursor:
            require(re.fullmatch(r"[0-9a-f]{1,8}\.[0-9a-f]{1,8}\.[0-9a-f]{24}", cursor), "invalid_cursor")
            i, char = [int(p, 16) for p in cursor.split(".")[:2]]
            require(i < len(self.rows) and cursor == self.cursor(i, char), "invalid_cursor")
        else:
            header.update(self.first)

        def whole(n):
            return dict(header, rows=self.rows[i:i+n], next=self.cursor(i + n))

        if not self.rows:
            require(count(encode(whole(0)) + "\n") <= budget, "budget_too_small")
            return whole(0)
        if not char:
            page = fit(len(self.rows) - i, whole, budget, count)
            if page:
                return page

        # An oversized signature or escaped sample must not block the rest of
        # the query. Split its encoded row on Unicode scalar boundaries only.
        fragment_row, text = self.fragment
        if fragment_row != i:
            text = encode(self.rows[i])
            self.fragment = (i, text)
        require(char < len(text), "invalid_cursor")

        def part(n):
            more = char + n < len(text)
            following = self.cursor(i, char + n) if more else self.cursor(i + 1)
            return dict(header, fragment=text[char:char+n], more=more, next=following)

        page = fit(len(text) - char, part, budget, count)
        require(page, "budget_too_small")
        return page


def read_pages(fetch, request):
    """Use a JSON-lines round trip or Context.page as fetch. Return the full query."""
    require(isinstance(request, dict) and "cursor" not in request, "invalid_request")
    query = request.copy()
    files, pieces = {}, []
    result = None
    while True:
        page = fetch(query.copy())
        if not page["ok"]:
            raise ContextError(page["error"]["code"])
        require(page["schema"] == PAGE, "invalid_page")
        if result is None:
            result = {k: page[k] for k in ("snapshot", "sessionSnapshot", "target", "mode", "root")}
            result.update(schema=SCHEMA, ok=True, **{k: [] for k in GROUPS})
        require(page["snapshot"] == result["snapshot"], "stale_snapshot")
        if "fragment" in page:
            pieces.append(page["fragment"])
            if not page["more"]:
                unpack(result, json.loads("".join(pieces)), files)
                pieces.clear()
        else:
            require(not pieces, "invalid_page")
            for row in page["rows"]:
                unpack(result, row, files)
        if page["next"] is None:
            require(not pieces, "invalid_page")
            return result
        require(page["next"] != query.get("cursor"), "invalid_page")
        query["cursor"] = page["next"]
