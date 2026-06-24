#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
parse_axure_html.py — Axure HTML export parser (cross-platform)

WHY THIS EXISTS:
  Axure can "Publish > Generate HTML Files" to a local folder. The result is
  plain HTML/JS — no binary reverse-engineering needed. This is the safest,
  most portable fallback when:
    - .rp parsing fails (non-Axure-9 magic, corrupted file)
    - the user is on a platform without the .rp parser
    - the team already delivers prototypes as HTML packages

  The export layout (Axure 9/10):
    index.html              entry page
    data/document.js        page tree + masters:  var defined_data = {...}
    files/<id>/data.js      per-page widgets:     var defined_data = {...}
    resources/css|scripts   styles, runtime

  Both data files hold JSON assigned to a JS var. We extract the JSON, then
  walk it to collect page names, widget text, and annotations. Pure standard
  library; works on Windows / macOS / Linux.

USAGE:
  python parse_axure_html.py <path-to-exported-folder> [-o OUTFILE] [--format text|json]
  python parse_axure_html.py --help
"""

import argparse
import json
import os
import re
import sys
import tempfile


# Match `var <name> = { ... };` or `<name> = { ... };` at top of file.
# Axure's data files are a single assignment of an object literal. The variable
# name is usually `defined_data` but can differ across Axure versions, so we
# accept any identifier and prefer the defined_data match first.
VAR_ASSIGN_RE = re.compile(r"\b(?:var\s+)?defined_data\s*=\s*(\{.*\})\s*;?\s*$", re.DOTALL)
ANY_VAR_RE = re.compile(r"\b(?:var\s+)?[\w$]+\s*=\s*(\{.*\})\s*;?\s*$", re.DOTALL)
# Comment patterns stripped before JSON parsing (Axure data files occasionally
# carry inline notes; standard JSON forbids them).
LINE_COMMENT_RE = re.compile(r"//[^\n]*")
BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
# Trailing commas before ] or } (forbidden in strict JSON, common in JS output).
TRAILING_COMMA_RE = re.compile(r",\s*([}\]])")

CJK_RANGES = (
    (0x4E00, 0x9FFF),
    (0x3000, 0x303F),
    (0xFF00, 0xFFEF),
)


def is_cjk_char(ch):
    cp = ord(ch)
    return any(lo <= cp <= hi for lo, hi in CJK_RANGES)


def find_export_root(path):
    """Accept either the export folder itself or a path inside it; return the folder."""
    p = os.path.abspath(path)
    if os.path.isfile(p):
        return os.path.dirname(p)
    return p


def load_data_js(filepath):
    """
    Read an Axure data.js file and return the parsed object, or None on failure.
    These files are `var defined_data = {...};` — extract the JSON-ish object.
    """
    if not os.path.exists(filepath):
        return None
    with open(filepath, "r", encoding="utf-8", errors="replace") as f:
        raw = f.read()
    m = VAR_ASSIGN_RE.search(raw) or ANY_VAR_RE.search(raw)
    if not m:
        return None
    obj_str = m.group(1)
    # Axure emits a subset of JSON; keys may be unquoted and single-quoted.
    # Try strict json.loads first, then progressively relax.
    try:
        return json.loads(obj_str)
    except json.JSONDecodeError:
        pass
    try:
        relaxed = _relax_json(obj_str)
        return json.loads(relaxed)
    except json.JSONDecodeError:
        return None


def _relax_json(s):
    """
    Relax Axure's JS-ish object literal into strict JSON.
    Handles, in order: block comments, line comments, trailing commas,
    unquoted keys, single-quoted strings. Conservative — only touches forms
    that are invalid in JSON but legal in JS object literals.
    """
    # 1) strip comments (block first so line-comment-slashes inside blocks don't confuse)
    s = BLOCK_COMMENT_RE.sub("", s)
    s = LINE_COMMENT_RE.sub("", s)
    # 2) drop trailing commas before } or ]
    s = TRAILING_COMMA_RE.sub(r"\1", s)
    # 3) quote bare keys:  {key: ...  , key2: ...  ->  {"key": ...
    s = re.sub(r"(?<=[{,])\s*([A-Za-z_$][\w$]*)\s*:", r'"\1":', s)
    # 4) single-quoted strings -> double-quoted (naive, ok for Axure output)
    s = re.sub(r"'([^'\\]*(?:\\.[^'\\]*)*)'", r'"\1"', s)
    return s


def collect_strings(obj, sink):
    """Recursively walk a parsed object, collecting non-empty string leaves."""
    if isinstance(obj, dict):
        # An Axure "type"/"name"/"text" pair is what we care about; gather all string values.
        for v in obj.values():
            collect_strings(v, sink)
    elif isinstance(obj, list):
        for v in obj:
            collect_strings(v, sink)
    elif isinstance(obj, str):
        s = obj.strip()
        if s:
            sink.append(s)


def parse_export(folder):
    """
    Parse an Axure HTML export folder.
    Returns a dict with folder info + page names + all extracted strings.
    """
    folder = find_export_root(folder)
    document_js = os.path.join(folder, "data", "document.js")
    files_dir = os.path.join(folder, "files")

    page_names = []
    all_strs = []
    page_data_count = 0

    # 1) document.js -> page tree
    doc = load_data_js(document_js)
    if doc is not None:
        # Walk looking for "type":"Axure:Page" entries and grab their "name" / "label".
        _extract_page_names(doc, page_names)
        collect_strings(doc, all_strs)

    # 2) files/<id>/data.js -> per-page widget text
    if os.path.isdir(files_dir):
        for entry in sorted(os.listdir(files_dir)):
            data_js = os.path.join(files_dir, entry, "data.js")
            if os.path.exists(data_js):
                obj = load_data_js(data_js)
                if obj is not None:
                    page_data_count += 1
                    collect_strings(obj, all_strs)

    # dedup preserve order, split CJK vs latin
    seen = set()
    cjk = []
    eng = []
    for s in all_strs:
        if s in seen:
            continue
        seen.add(s)
        if any(is_cjk_char(ch) for ch in s):
            cjk.append(s)
        else:
            eng.append(s)

    # dedup page names too
    pn_seen = set()
    uniq_pages = []
    for p in page_names:
        if p and p not in pn_seen:
            pn_seen.add(p)
            uniq_pages.append(p)

    return {
        "folder": folder,
        "has_document_js": doc is not None,
        "page_data_count": page_data_count,
        "page_names": uniq_pages,
        "total_strings": len(all_strs),
        "cjk_count": len(cjk),
        "eng_count": len(eng),
        "cjk": cjk,
        "eng": eng,
    }


def _extract_page_names(obj, sink):
    """Find page entries in document.js. Axure stores them in siteTree/rootPage/children etc."""
    if isinstance(obj, dict):
        t = obj.get("type", "")
        # Axure page nodes: "type":"Axure:Page"
        if t in ("Axure:Page", "Page"):
            name = obj.get("name") or obj.get("label") or obj.get("text")
            if name:
                sink.append(name)
        for v in obj.values():
            _extract_page_names(v, sink)
    elif isinstance(obj, list):
        for v in obj:
            _extract_page_names(v, sink)


def load_labels(script_dir):
    labels_path = os.path.join(script_dir, "labels.zh.txt")
    labels = {}
    if not os.path.exists(labels_path):
        return labels
    with open(labels_path, "r", encoding="utf-8") as f:
        for line in f:
            t = line.strip()
            if not t or t.startswith("#"):
                continue
            if "=" in t:
                k, _, v = t.partition("=")
                labels[k.strip()] = v
    return labels


def fmt_label(labels, key, **vars):
    v = labels.get(key, "[" + key + "]")
    for k, val in vars.items():
        v = v.replace("{" + k + "}", str(val))
    return v


def render_text(result, labels):
    parts = []
    parts.append("# Axure HTML \u5bfc\u51fa\u5305\u89e3\u6790\u7ed3\u679c")
    parts.append("")
    parts.append("- \u5bfc\u51fa\u76ee\u5f55: %s" % result["folder"])
    parts.append("- document.js: %s" % ("\u5df2\u8bfb\u53d6" if result["has_document_js"] else "\u672a\u627e\u5230"))
    parts.append("- \u9875\u9762\u6570\u636e\u6587\u4ef6: %d \u4e2a" % result["page_data_count"])
    parts.append("- \u8bc6\u522b\u9875\u9762\u540d: %d \u4e2a" % len(result["page_names"]))
    parts.append("- \u63d0\u53d6\u5b57\u7b26\u4e32: \u5171 %d \u6761\uff08\u4e2d\u6587 %d \u6761\uff0c\u82f1\u6587/\u7ed3\u6784 %d \u6761\uff09"
                 % (result["total_strings"], result["cjk_count"], result["eng_count"]))
    if result["page_names"]:
        parts.append("")
        parts.append("## \u9875\u9762\u540d\u79f0")
        parts.append("")
        parts.append("```")
        parts.extend(result["page_names"])
        parts.append("```")
    parts.append("")
    parts.append("## \u4e2d\u6587\u5185\u5bb9\uff08\u9875\u9762 / \u5b57\u6bb5 / \u6279\u6ce8 / \u793a\u4f8b\u6587\u6848\uff09")
    parts.append("")
    parts.append("```")
    parts.extend(result["cjk"])
    parts.append("```")
    parts.append("")
    parts.append("## \u82f1\u6587 / \u7ed3\u6784\u6027\u5185\u5bb9")
    parts.append("")
    parts.append("```")
    parts.extend(result["eng"])
    parts.append("```")
    return "\n".join(parts)


def render_json(result):
    return json.dumps(result, ensure_ascii=False, indent=2)


def main():
    p = argparse.ArgumentParser(description="Axure HTML export parser")
    p.add_argument("path", help="Path to the exported HTML folder (or any file inside it)")
    p.add_argument("-o", "--out", help="Output file path (default: <temp>/prproto_html_out.txt)")
    p.add_argument("--format", choices=("text", "json"), default="text")
    args = p.parse_args()

    if not os.path.exists(args.path):
        sys.stderr.write("Path not found: %s\n" % args.path)
        sys.exit(1)

    result = parse_export(args.path)

    print("Export: folder=%s has_document_js=%s page_data=%d page_names=%d"
          % (result["folder"], result["has_document_js"], result["page_data_count"], len(result["page_names"])))
    print("Extracted: total=%d cjk=%d eng=%d"
          % (result["total_strings"], result["cjk_count"], result["eng_count"]))

    if not result["has_document_js"] and result["page_data_count"] == 0:
        print("HINT: no Axure data files found (data/document.js or files/*/data.js). "
              "This folder does not look like an Axure HTML export.",
              file=sys.stderr)

    script_dir = os.path.dirname(os.path.abspath(__file__))
    labels = load_labels(script_dir)
    if args.format == "json":
        text = render_json(result)
    else:
        text = render_text(result, labels)

    out_path = args.out or os.path.join(tempfile.gettempdir(), "prproto_html_out.txt")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(text)
    print(fmt_label(labels, "written", file=out_path))


if __name__ == "__main__":
    main()
