"""Read Oil-style GitHub Actions run steps without requiring a YAML package."""

from dataclasses import dataclass
import re
from textwrap import dedent


@dataclass
class Field:
    value: str
    body: str


def fields(block):
    """Read one level of a block mapping. Keep nested scalars opaque."""
    entries = {}
    lines = dedent(block).splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        index += 1
        match = re.fullmatch(r"""['"]?([\w.-]+)['"]?:\s*(.*)""", line)
        if not match:
            continue
        start = index
        while index < len(lines) and (not lines[index].strip() or lines[index].startswith(" ")):
            index += 1
        name, value = match.groups()
        value = re.sub(r"\s+#.*$", "", value).strip()
        if value.startswith("#"):
            value = ""
        if value[:1] in ("'", '"') and value.endswith(value[0]):
            value = value[1:-1]
        if name in entries:
            raise ValueError(f"duplicate workflow key {name}")
        entries[name] = Field(value, dedent("\n".join(lines[start:index])))
    return entries


def value(mapping, name, default=""):
    return mapping[name].value if name in mapping else default


def enabled(mapping):
    return (value(mapping, "if", "true") in ("true", "${{ true }}")
            and value(mapping, "continue-on-error", "false") == "false")


def run_defaults(mapping):
    if "defaults" in mapping:
        defaults = fields(mapping["defaults"].body)
        if "run" in defaults:
            return fields(defaults["run"].body)
    return {}


def steps(text):
    """Yield (working directory, shell body) for automatic Linux steps only."""
    workflow = fields(text)
    if "on" not in workflow or "jobs" not in workflow:
        return
    trigger = workflow["on"]
    events = {e.strip(" '\"") for e in trigger.value.strip("[]").split(",")}
    for name, event in fields(trigger.body).items():
        if not event.body.strip() and event.value in ("", "{}"):
            events.add(name)
    events.update(re.findall(r"^-\s+([\w_]+)\s*$", trigger.body, re.M))
    if not events.intersection({"push", "pull_request"}):
        return
    for job_block in fields(workflow["jobs"].body).values():
        job = fields(job_block.body)
        if not enabled(job) or "steps" not in job or not value(job, "runs-on").startswith("ubuntu-"):
            continue
        defaults = run_defaults(workflow) | run_defaults(job)
        for step in re.split(r"(?m)^- ", job["steps"].body)[1:]:
            config = fields("  " + step)
            if not enabled(config) or "run" not in config or "uses" in config:
                continue
            settings = defaults | config
            if value(settings, "shell", "bash") not in ("bash", "sh"):
                continue
            run = config["run"]
            body = run.body if run.value in ("|", "|-", "|+") else run.value
            if body:
                yield value(settings, "working-directory"), body
