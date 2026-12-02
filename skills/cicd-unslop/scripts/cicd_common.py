"""Shared helpers for cicd-unslop scripts: pipeline discovery and a small indentation-based YAML walker.

Standard library only. The walker does not parse YAML fully; it finds mapping keys, list items and
block-scalar bodies by indentation, which is enough for the line-level rules the audit applies.
"""
import re
from pathlib import Path

SHA40 = re.compile(r"^[0-9a-f]{40}$")
SEMVER = re.compile(r"^v?\d+\.\d+\.\d+([-+][\w.]+)?$")

PLATFORMS = (
    "github-actions", "forgejo-gitea", "gitlab", "bitbucket",
    "circleci", "azure", "woodpecker", "jenkins",
)

RENOVATE_FILES = ("renovate.json", "renovate.json5", ".renovaterc", ".renovaterc.json",
                  ".github/renovate.json", ".github/renovate.json5", ".gitlab/renovate.json")


def _yamls(d: Path):
    return sorted(list(d.glob("*.yml")) + list(d.glob("*.yaml"))) if d.is_dir() else []


def find_pipeline_files(root: Path):
    """Return {platform: [Path, ...]} for every CI platform with config in the repo."""
    root = Path(root)
    found = {}
    gha = _yamls(root / ".github" / "workflows")
    if gha:
        found["github-actions"] = gha
    fg = _yamls(root / ".forgejo" / "workflows") + _yamls(root / ".gitea" / "workflows")
    if fg:
        found["forgejo-gitea"] = fg
    gl = root / ".gitlab-ci.yml"
    if gl.is_file():
        files = [gl]
        for inc in gitlab_local_includes(gl.read_text(encoding="utf-8", errors="replace")):
            p = (root / inc.lstrip("/")).resolve()
            if p.is_file() and root.resolve() in p.parents and p not in files:
                files.append(p)
        found["gitlab"] = files
    if (root / "bitbucket-pipelines.yml").is_file():
        found["bitbucket"] = [root / "bitbucket-pipelines.yml"]
    if (root / ".circleci" / "config.yml").is_file():
        found["circleci"] = [root / ".circleci" / "config.yml"]
    az = [p for p in (root / "azure-pipelines.yml", root / "azure-pipelines.yaml") if p.is_file()]
    az += _yamls(root / ".azure-pipelines") + _yamls(root / ".pipelines")
    if az:
        found["azure"] = az
    wp = [p for p in (root / ".woodpecker.yml", root / ".woodpecker.yaml") if p.is_file()]
    wp += _yamls(root / ".woodpecker")
    if wp:
        found["woodpecker"] = wp
    jk = sorted(p for p in root.glob("Jenkinsfile*") if p.is_file())
    if jk:
        found["jenkins"] = jk
    return found


def gitlab_local_includes(text: str):
    out = []
    for m in re.finditer(r"^\s*(?:-\s+)?local:\s*['\"]?([^'\"\s#]+)", text, re.M):
        if "*" not in m.group(1):
            out.append(m.group(1))
    return out


def has_update_bot(root: Path):
    root = Path(root)
    if (root / ".github" / "dependabot.yml").is_file() or (root / ".github" / "dependabot.yaml").is_file():
        return True
    return any((root / f).is_file() for f in RENOVATE_FILES)


# ---------- indentation walker ----------

def indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def is_content(line: str) -> bool:
    s = line.strip()
    return bool(s) and not s.startswith("#")


KEY = re.compile(r"""^(\s*)(?:-\s+)?(['"]?)([\w.\-/$ ]+?)\2:(?:\s+(.*?))?\s*$""")


def key_of(line: str):
    """(key, value) if the line is `key:` or `key: value` (optionally after `- `), else None."""
    m = KEY.match(line)
    if not m or not is_content(line):
        return None
    val = m.group(4) or ""
    if val.startswith("#"):
        val = ""
    else:
        val = re.sub(r"\s+#.*$", "", val)
    return m.group(3), val


def block_end(lines, start: int, end: int) -> int:
    """End (exclusive) of the block opened by lines[start]: next content line at indent <= its indent."""
    base = indent(lines[start])
    opener = key_of(lines[start])
    # `key:` with no value may hold a list at the same indent (`steps:\n- uses: x`), which YAML allows
    same_indent_list = bool(opener and opener[1] == "" and not lines[start].lstrip().startswith("- "))
    i = start + 1
    while i < end:
        line = lines[i]
        if is_content(line):
            ind = indent(line)
            if ind < base:
                break
            if ind == base and not (same_indent_list and line.lstrip().startswith("- ")):
                break
        i += 1
    return i


def children(lines, start: int, end: int):
    """Direct mapping children in lines[start:end] -> [(key, value, idx, block_end)]."""
    out = []
    child_indent = None
    for i in range(start, end):
        if not is_content(lines[i]):
            continue
        ind = indent(lines[i])
        if child_indent is None:
            child_indent = ind
        if ind < child_indent:
            break
        if ind == child_indent and not lines[i].lstrip().startswith("- "):
            kv = key_of(lines[i])
            if kv:
                out.append((kv[0], kv[1], i, block_end(lines, i, end)))
    return out


def child(lines, start, end, name):
    for k, v, i, e in children(lines, start, end):
        if k == name:
            return k, v, i, e
    return None


def list_items(lines, start: int, end: int):
    """List items `- ...` at the first item indent within lines[start:end] -> [(idx, item_end)]."""
    items, item_indent = [], None
    for i in range(start, end):
        if not is_content(lines[i]):
            continue
        s = lines[i].lstrip()
        ind = indent(lines[i])
        if item_indent is None:
            if not s.startswith("-"):
                continue
            item_indent = ind
        if ind < item_indent:
            break
        if ind == item_indent and s.startswith("-"):
            items.append(i)
    bounds = []
    for n, i in enumerate(items):
        nxt = items[n + 1] if n + 1 < len(items) else None
        e = nxt if nxt is not None else end
        # stop at dedent below item indent
        for j in range(i + 1, e):
            if is_content(lines[j]) and indent(lines[j]) < item_indent:
                e = j
                break
        bounds.append((i, e))
    return bounds


def item_fields(lines, start, end):
    """Keys of one list item (`- a: 1\n  b: 2`) -> {key: (value, idx)}."""
    fields = {}
    first = lines[start]
    kv = key_of(first)
    if kv:
        fields[kv[0]] = (kv[1], start)
    item_child_indent = indent(first) + 2
    for i in range(start + 1, end):
        if is_content(lines[i]) and indent(lines[i]) == item_child_indent:
            kv = key_of(lines[i])
            if kv:
                fields[kv[0]] = (kv[1], i)
    return fields


def script_regions(lines, keys=("run", "script", "commands", "before_script", "after_script")):
    """Yield line indexes that hold shell code: inline `run: x` values, block scalars and list items under these keys."""
    keyre = re.compile(r"^(\s*)(?:-\s+)?(" + "|".join(map(re.escape, keys)) + r"):\s*(.*)$")
    i = 0
    n = len(lines)
    while i < n:
        m = keyre.match(lines[i])
        if not m or not is_content(lines[i]):
            i += 1
            continue
        base = len(m.group(1)) + (2 if lines[i].lstrip().startswith("- ") else 0)
        val = m.group(3).strip()
        if val and not val.startswith(("|", ">", "#")):
            yield i
            i += 1
            continue
        j = i + 1
        while j < n and (not lines[j].strip() or indent(lines[j]) > base
                         or (lines[j].lstrip().startswith("- ") and indent(lines[j]) >= base and not val.startswith(("|", ">")))):
            if lines[j].strip():
                yield j
            j += 1
        i = j


def strip_comment(line: str) -> str:
    s = line.lstrip()
    if s.startswith("#") or s.startswith("//"):
        return ""
    return line


def image_status(ref: str):
    """Classify an image reference: 'digest', 'tag', 'latest', 'none' (no tag), or 'var' (templated)."""
    ref = ref.strip().strip("'\"")
    if ref.startswith("docker://"):
        ref = ref[len("docker://"):]
    if not ref or "$" in ref or "{{" in ref:
        return "var"
    if "@sha256:" in ref:
        return "digest"
    last = ref.rsplit("/", 1)[-1]
    if ":" not in last:
        return "none"
    tag = last.split(":", 1)[1]
    return "latest" if tag in ("latest", "") else "tag"
