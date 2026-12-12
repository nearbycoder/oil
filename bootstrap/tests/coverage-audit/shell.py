"""Read the literal shell invocation patterns used by Oil. Never run a shell."""

from dataclasses import dataclass
from itertools import product
import posixpath
import re
import shlex


@dataclass(frozen=True)
class Command:
    source: str
    line: int
    cwd: str
    words: tuple
    guards: tuple


def resolve(cwd, word):
    # @/ is a symbolic checkout root. No host paths or environment lookups.
    if word.startswith("@/"):
        word = word[2:]
    else:
        word = posixpath.join(cwd, word)
    return posixpath.normpath(word)


def statements(text):
    """Split at unquoted semicolons/newlines, skipping here-document data."""
    pending = ""
    docs = []
    for number, line in enumerate(text.splitlines(), 1):
        if docs:
            if line.lstrip("\t") == docs[0]:
                docs.pop(0)
            continue
        if not pending:
            start = number
        if line.endswith("\\") and not line.lstrip().startswith("#"):
            pending += line[:-1]
            continue
        line = pending + line
        # Preserve literal dollars in single quotes when expanding loop names.
        source = re.sub(r"'[^']*'", lambda m: m[0].replace("$", "\0"), line)
        source = re.sub(r"(?<=\S)#", "\x01", source)
        source = re.sub(r'\$\(dirname (?:-- )?"\$0"\)', "${_here}", source)
        lex = shlex.shlex(source, posix=True, punctuation_chars=";")
        lex.whitespace_split = True
        try:
            tokens = [word.replace("\x01", "#") for word in lex]
        except ValueError:
            pending = line + "\n"  # multi-line quote
            continue
        pending = ""
        words = []
        for i, token in enumerate(tokens + [";"]):
            if re.match(r"^[^<]*<<(?!<)", token):
                end = token.split("<<", 1)[1].lstrip("-")
                if end or i + 1 < len(tokens):
                    docs.append(end or tokens[i + 1])
            if token and not token.strip(";"):
                if words:
                    yield start, words
                    words = []
            elif token not in ("then", "do") or words:
                words.append(token)
    if pending or docs:
        raise ValueError("unterminated shell quote, continuation or here-document")


def commands(source, text, cwd="", guards=()):
    """Yield potential commands with their enclosing conditions.

    Only literal loop members can supply a suite name. Function definitions
    contribute commands only when the function itself is called.
    """
    functions = {}
    aliases = {}
    here = "@/" + posixpath.dirname(source)

    def scan(rows, cwd, env, inherited, active=()):
        conditions = []
        loops = []
        case_depth = 0
        rows = iter(rows)
        for line, words in rows:
            op, *args = words
            if op == "case":
                case_depth += 1
            if case_depth:
                if op == "esac":
                    case_depth -= 1
                continue
            if op == "function" or re.fullmatch(r"[\w-]+\(\)", op):
                name = (args.pop(0) if op == "function" else op).removesuffix("()")
                body = []
                if args and args[0] == "{":
                    args.pop(0)
                if args:
                    body.append((line, args))
                for n, part in rows:
                    if part[0] == "}":
                        break
                    body.append((n, part))
                if not conditions:
                    functions[name] = body
                continue
            if op in ("if", "elif", "else"):
                if op == "else" and conditions:
                    previous = conditions.pop()
                    # In a default run the optional guest emulator is unset.
                    conditions.append({"false": "", "": "false", "[[ -n $emulator ]]": ""}.get(
                        previous, "else " + previous))
                else:
                    if op == "elif" and conditions:
                        conditions.pop()
                    test = " ".join(args)
                    host_case = any(test == f"[[ ${key} == $host ]]" and "$host" in choices
                                    for key, choices in loops)
                    conditions.append("" if test == "true" or host_case else test)
                continue
            if op == "fi":
                if conditions:
                    conditions.pop()
                continue
            if op in ("for", "while", "until"):
                if op == "for" and len(args) >= 2 and args[1] == "in":
                    loops.append((args[0], args[2:]))
                else:
                    # A while loop or computed word list can execute zero times.
                    loops.append(("", []))
                continue
            if op == "done":
                if loops:
                    loops.pop()
                continue
            if "false" in conditions or any(not choices for _, choices in loops):
                continue

            def expand(word):
                return re.sub(r"\$\{(\w+)\}|\$(\w+)", lambda m: env.get(
                    m[1] or m[2], m[0]), word)

            context = inherited + tuple(filter(None, conditions))
            if op in ("exit", "return", "false") and not conditions and not loops:
                return
            if op == "cd" and args and not conditions:
                cwd = resolve(cwd, expand(args[-1]))
                env["PWD"] = "@/" + cwd
                continue
            if re.match(r"^\w+=", op):
                name, value = op.split("=", 1)
                if value == "$(cd" and args[-1:] in (["pwd)"], ["-P)"]):
                    value = "@/" + resolve(cwd, expand(args[1 if args[0] == "--" else 0]))
                    env[name] = value
                    continue
                if not args or value.startswith("$("):
                    if not conditions and not value.startswith("$("):
                        env[name] = expand(value)
                    continue
            if any(x in words for x in ("||", "&&", "|", "&")):
                # No credit for a masked failure or ambiguous command list.
                continue
            if op in functions and op not in active:
                yield from scan(functions[op], cwd, env.copy(), context, active + (op,))
                continue

            # oawk runs private copies. A copy alone is never a test.
            if op == "cp" and not conditions and len(args) == 2 and args[0].endswith(".py"):
                aliases[expand(args[1])] = expand(args[0])
                continue
            names = {key: choices for key, choices in loops if key and
                     re.search(r"\$\{?" + re.escape(key) + r"\b", " ".join(words))}
            for values in product(*names.values()):
                bindings = dict(zip(names, values))
                def substitute(word):
                    word = expand(word)
                    return re.sub(r"\$\{(\w+)\}|\$(\w+)", lambda m: bindings.get(
                        m[1] or m[2], m[0]), aliases.get(word, word))
                yield Command(source, line, cwd, tuple(map(substitute, words)), context)
            if op == "exec" and not conditions and not loops:
                return

    yield from scan(statements(text), cwd, {"_here": here, "PWD": "@/" + cwd}, guards)


def script(command):
    """Return path, argv and whether an executable file is needed."""
    words = list(command.words)
    while words and (words[0] in ("env", "exec", "command") or re.match(r"^\w+=", words[0])):
        words.pop(0)
    if not words:
        return None
    if words[0] == "timeout" and len(words) > 2:
        words = words[2:]
    executable = words.pop(0)
    if executable in ("python", "python3"):
        while words and re.fullmatch("-[IBEu]+", words[0]):
            words.pop(0)
        suffix = ".py"
    elif executable in ("sh", "bash"):
        while words and re.fullmatch("-[eux]+", words[0]):
            words.pop(0)
        suffix = ".sh"
    elif executable == "node":
        suffix = ".mjs"
    elif "/" in executable and executable.endswith((".sh", ".py")):
        return resolve(command.cwd, executable), tuple(words), True
    else:
        return None
    if words[:1] == ["--"]:
        words.pop(0)
    if words and words[0].endswith(suffix):
        return resolve(command.cwd, words[0]), tuple(words[1:]), False
    return None
