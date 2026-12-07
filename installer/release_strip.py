"""Release hygiene: the setup's own scripts ship with every comment and docstring removed.

Rule (user, 2026-11-24): every public release carries no code comments; the working source keeps them. Each stripped
file is proven to differ from its source only by comments and docstrings (same syntax tree once the docstrings are
taken out). Text inside strings is code and stays.

    python -I installer/release_strip.py check <folder or zip>     exit 1 if any shipped script still has a comment
"""
import ast
import io
import json
import re
import sys
import tokenize
import zipfile
from pathlib import Path


def docstring_nodes(tree):
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            b = node.body
            if b and isinstance(b[0], ast.Expr) and isinstance(getattr(b[0], "value", None), ast.Constant) \
                    and isinstance(b[0].value.value, str):
                yield node, b[0]


def without_docstrings(tree):
    for node, doc in list(docstring_nodes(tree)):
        node.body.remove(doc)
        if not node.body:
            node.body.append(ast.Pass())
    return ast.dump(tree, include_attributes=False)


def strip_py(text):
    """The script without comments and docstrings; raises if anything else would change."""
    tree = ast.parse(text)
    lines = text.splitlines(keepends=True)
    drop, cut, needs_pass = set(), {}, {}
    for node, doc in docstring_nodes(tree):
        before = lines[doc.lineno - 1][:doc.col_offset].strip()
        after = lines[doc.end_lineno - 1][doc.end_col_offset:].strip()
        if before or (after and not after.startswith("#")):
            raise ValueError("docstring shares a line with code (line %d)" % doc.lineno)
        for n in range(doc.lineno, doc.end_lineno + 1):
            drop.add(n)
        if len(node.body) == 1:
            needs_pass[doc.lineno] = re.match(r"\s*", lines[doc.lineno - 1]).group()
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type == tokenize.COMMENT:
            row, col = tok.start
            cut[row] = min(col, cut.get(row, col))
    out = []
    for n, line in enumerate(lines, 1):
        if n in needs_pass:
            out.append(needs_pass[n] + "pass\n")
        if n in drop:
            continue
        if n in cut:
            body = line[:cut[n]].rstrip()
            if not body:
                continue
            line = body + "\n"
        out.append(line)
    new = "".join(out)
    if without_docstrings(ast.parse(text)) != ast.dump(ast.parse(new), include_attributes=False):
        raise ValueError("stripping changed the code")
    return new


def strip_json_notes(text):
    """JSON has no comments; our notes to ourselves live in keys starting with '_' (version.json): dropped."""
    data = json.loads(text)
    if isinstance(data, dict):
        data = {k: v for k, v in data.items() if not k.startswith("_")}
    return json.dumps(data, indent=2) + "\n"


def strip_file(path):
    p = Path(path)
    if p.suffix in (".py", ".pyw"):
        p.write_text(strip_py(p.read_text(encoding="utf-8")), encoding="utf-8", newline="")
    elif p.suffix == ".json":
        p.write_text(strip_json_notes(p.read_text(encoding="utf-8")), encoding="utf-8", newline="")


def leftovers(text):
    found = [t.start[0] for t in tokenize.generate_tokens(io.StringIO(text).readline) if t.type == tokenize.COMMENT]
    found += [d.lineno for _, d in docstring_nodes(ast.parse(text))]
    return sorted(found)


def check(target):
    """Every shipped .py / .pyw of ours (not the bundled Python runtime) is free of comments."""
    t = Path(target)
    if t.suffix == ".zip":
        z = zipfile.ZipFile(t)
        files = [(n, z.read(n).decode("utf-8")) for n in z.namelist() if n.endswith((".py", ".pyw")) and "/runtime/" not in n]
    else:
        files = [(str(p), p.read_text(encoding="utf-8")) for p in t.rglob("*") if p.suffix in (".py", ".pyw") and "runtime" not in p.parts]
    bad = [(n, left[:8]) for n, text in files if (left := leftovers(text))]
    for n, left in bad:
        print("still has comments:", n, "lines", left)
    print("%d scripts checked, %d with comments" % (len(files), len(bad)))
    return not bad


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "check":
        sys.exit(0 if check(sys.argv[2]) else 1)
    sys.exit(__doc__ or "bad arguments")
