"""Factory tool: report source that another developer would struggle to maintain.

Usage: python quality_check.py <folder>
Checks Python (compound statements, indentation, function and module length), JavaScript, CSS and
HTML (minified or packed lines) and line length everywhere. Exits 1 when there are findings.
"""
import ast
import pathlib
import re
import sys

MAX_LINE = 110          # the target is 100; a little slack avoids noise
MAX_FUNCTION = 75
MAX_MODULE = 450
SKIP = {"__pycache__", "node_modules", ".git"}


def python_findings(path, text):
    found = []
    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        return [f"{path}:{error.lineno}: does not parse: {error.msg}"]
    lines = text.splitlines()
    for node in ast.walk(tree):
        for field in ("body", "orelse", "finalbody"):
            block = getattr(node, field, None)
            if not isinstance(block, list) or not block:
                continue
            starts = [stmt.lineno for stmt in block]
            for first, second in zip(starts, starts[1:]):
                if first == second:
                    found.append(f"{path}:{first}: several statements on one line")
            if field == "body" and hasattr(node, "lineno") and starts[0] == node.lineno:
                found.append(f"{path}:{node.lineno}: block on the same line as its header")
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            length = node.end_lineno - node.lineno + 1
            if length > MAX_FUNCTION:
                found.append(f"{path}:{node.lineno}: function {node.name} has {length} lines")
    if any(re.match(r" (?! )\S", line) or re.match(r"   (?! )\S", line) for line in lines
           if not line.lstrip().startswith(("#", '"', "'"))) and \
            sum(bool(re.match(r" (?! )\S", line)) for line in lines) > 5:
        found.append(f"{path}: indentation is not four spaces")
    return found


def packed_findings(path, text, suffix):
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        bare = re.sub(r"\"[^\"]*\"|'[^']*'|`[^`]*`|url\([^)]*\)", "", line)
        if suffix == ".css" and (bare.count(";") > 1 or bare.count("{") > 1):
            found.append(f"{path}:{number}: several declarations on one line")
        elif suffix == ".js" and not re.match(r"\s*for\s*\(", bare) and bare.count(";") > 1:
            found.append(f"{path}:{number}: several statements on one line")
        elif suffix == ".html" and len(re.findall(r"<[a-zA-Z]", bare)) > 4:
            found.append(f"{path}:{number}: many elements on one line")
    return found


def main():
    root = pathlib.Path(sys.argv[1])
    found = []
    files = [p for p in sorted(root.rglob("*")) if p.suffix in (".py", ".js", ".css", ".html")
             and not SKIP & set(p.parts)]
    for path in files:
        text = path.read_text(encoding="utf-8", errors="replace")
        name = path.relative_to(root).as_posix()
        lines = text.splitlines()
        if len(lines) > MAX_MODULE:
            found.append(f"{name}: {len(lines)} lines (split it by responsibility)")
        long = [i for i, line in enumerate(lines, 1) if len(line) > MAX_LINE]
        if long:
            found.append(f"{name}: {len(long)} lines over {MAX_LINE} characters, first at {long[0]}")
        found += python_findings(name, text) if path.suffix == ".py" else \
            packed_findings(name, text, path.suffix)
    found = list(dict.fromkeys(found))
    for item in found[:60]:
        print(item)
    if len(found) > 60:
        print(f"... and {len(found) - 60} more")
    print(f"RESULT: {len(found)} findings in {len(files)} files")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
