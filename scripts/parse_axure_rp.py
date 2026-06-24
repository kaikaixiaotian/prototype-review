#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
parse_axure_rp.py — Axure RP 9 prototype (.rp) parser (cross-platform)

WHY THIS EXISTS:
  .rp is Axure's proprietary binary format. Regular tools return garbage.
  This script reverses the on-disk layout:
    1. Header: 16 bytes, magic AC EF 09 00 (Axure 9)
    2. JSON index: {"root":{"children":[...]}} with page GUIDs/offsets/version
    3. Multiple GZIP blocks (magic 1F 8B 08), each decompressing to page/master data
    4. Decompressed blocks use length-prefixed UTF-8 strings: [u32 LE len][utf8 bytes]
       NOTE: CJK is stored as UTF-8, NOT UTF-16. Decode as UTF-8.
    5. Most bytes are font/image binaries; the len-prefix + printability filter
       cleanly isolates the text.

This is the cross-platform sibling of parse_axure_rp.ps1. It MUST produce
identical output so Mac/Linux users get the same results as Windows users.
Pure standard library only — no pip install needed.

USAGE:
  python parse_axure_rp.py <path-to-file.rp> [-o OUTFILE] [--format text|json]
  python parse_axure_rp.py --help
"""

import argparse
import io
import json
import os
import re
import struct
import sys
import tempfile
import zlib


# ---- Magic constants (keep in sync with parse_axure_rp.ps1) ----
AXURE_MAGIC = b"\xAC\xEF\x09"          # 3-byte Axure 9 signature (4th byte is 0x00)
GZIP_MAGIC = b"\x1F\x8B\x08"           # gzip block start
VERSION_RE = re.compile(rb"(\d+\.\d+\.\d+\.\d+)\.version")

# String length bounds (C1 hardening: raised from 500 to 2000 to catch long rich-text)
MIN_STR_LEN = 2
MAX_STR_LEN = 2000

# CJK Unicode ranges for classification
CJK_RANGES = (
    (0x4E00, 0x9FFF),    # CJK Unified Ideographs
    (0x3000, 0x303F),    # CJK Symbols and Punctuation
    (0xFF00, 0xFFEF),    # Halfwidth and Fullwidth Forms
)


def is_cjk_char(ch):
    cp = ord(ch)
    return any(lo <= cp <= hi for lo, hi in CJK_RANGES)


def find_gzip_offsets(data):
    """Return all offsets where a gzip block (magic 1F 8B 08) starts."""
    offsets = []
    idx = 0
    while True:
        i = data.find(GZIP_MAGIC, idx)
        if i < 0:
            break
        offsets.append(i)
        idx = i + 1
    return offsets


def decompress_gzip_at(data, offset):
    """
    Decompress an Axure "gzip" block starting at `offset`.

    Axure writes a 10-byte gzip header (1F 8B 08 ...) followed by a RAW deflate
    stream (no zlib/gzip trailer checksum). Python's strict `gzip` module rejects
    this, but `zlib.decompressobj(-15)` (raw deflate, wbits=-15) handles it and
    matches what .NET's GZipStream produces on Windows. Keep this in sync with
    parse_axure_rp.ps1 which leans on .NET's lenient GZipStream.
    """
    deflate_start = offset + 10  # skip the 10-byte gzip header
    candidate = data[deflate_start:]
    for wbits in (-15, 15, 31, 47):
        # Try raw deflate first (-15); fall back to zlib/gzip framing for robustness.
        try:
            d = zlib.decompressobj(wbits)
            out = d.decompress(candidate)
            out += d.flush()
            if out:
                return out
        except Exception:
            continue
    raise ValueError("decompress failed at offset %d" % offset)


def extract_length_prefixed_strings(block):
    """
    Walk a decompressed block extracting [u32 LE length][utf8 bytes] strings.
    Accept bytes that are printable ASCII, whitespace (TAB/LF/CR), or UTF-8
    continuation bytes (0x80-0xFF).

    Step strategy (unified with .ps1 in v0.3): on a successful match, advance
    past the whole string (i += 4 + length); on failure, advance one byte
    (i += 1). The earlier "always i += 1" approach produced many overlapping
    fragments because UTF-8 continuation bytes can coincidentally form valid
    length prefixes mid-string. Skipping matched spans gives cleaner, more
    consistent output across the two implementations.
    """
    out = []
    n = len(block)
    i = 0
    while i <= n - 5:
        (length,) = struct.unpack_from("<I", block, i)
        if length < MIN_STR_LEN or length > MAX_STR_LEN or i + 4 + length > n:
            i += 1
            continue
        seg = block[i + 4 : i + 4 + length]
        # printability check
        ok = True
        for x in seg:
            if x not in (9, 10, 13) and (x < 32 or x == 127):
                ok = False
                break
        if ok:
            try:
                s = seg.decode("utf-8").strip()
            except UnicodeDecodeError:
                s = ""
            if len(s) >= MIN_STR_LEN:
                out.append(s)
            i += 4 + length  # skip the matched span
        else:
            i += 1
    return out


def parse_rp(path):
    """Parse an .rp file. Returns a dict with file info + extracted strings."""
    with open(path, "rb") as f:
        data = f.read()

    file_len = len(data)
    is_axure = data[:3] == AXURE_MAGIC

    version = ""
    m = VERSION_RE.search(data[:2000])
    if m:
        version = m.group(1).decode("ascii", "ignore")

    gzip_offsets = find_gzip_offsets(data)
    decompressed_blocks = []
    for off in gzip_offsets:
        try:
            decompressed_blocks.append(decompress_gzip_at(data, off))
        except Exception:
            # a single failed block does not stop the rest
            pass

    all_strs = []
    for blk in decompressed_blocks:
        all_strs.extend(extract_length_prefixed_strings(blk))

    # dedup, preserve order, split CJK vs latin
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

    return {
        "path": os.path.abspath(path),
        "size": file_len,
        "axure": is_axure,
        "version": version,
        "gzip_blocks": len(gzip_offsets),
        "total_strings": len(all_strs),
        "cjk_count": len(cjk),
        "eng_count": len(eng),
        "cjk": cjk,
        "eng": eng,
    }


def load_labels(script_dir):
    """Read labels.zh.txt (UTF-8) into a dict. Returns {} if missing."""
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
    """Look up a label and substitute {placeholders} via literal .replace (C2 safety)."""
    v = labels.get(key, "[" + key + "]")
    for k, val in vars.items():
        v = v.replace("{" + k + "}", str(val))
    return v


def render_text(result, labels):
    parts = []
    parts.append(fmt_label(labels, "title"))
    parts.append("")
    parts.append(fmt_label(labels, "source", source=result["path"]))
    parts.append(fmt_label(labels, "size", size=result["size"]))
    parts.append(fmt_label(labels, "version", version=result["version"] or "unknown"))
    parts.append(fmt_label(labels, "gzipblocks", count=result["gzip_blocks"]))
    parts.append(fmt_label(labels, "strings",
                           total=result["total_strings"],
                           cjk=result["cjk_count"],
                           eng=result["eng_count"]))
    parts.append("")
    parts.append(fmt_label(labels, "cjk_section"))
    parts.append("")
    parts.append("```")
    parts.extend(result["cjk"])
    parts.append("```")
    parts.append("")
    parts.append(fmt_label(labels, "eng_section"))
    parts.append("")
    parts.append("```")
    parts.extend(result["eng"])
    parts.append("```")
    return "\n".join(parts)


def render_json(result):
    """Machine-readable structure for downstream tooling (D7 in M3 will formalize)."""
    return json.dumps(result, ensure_ascii=False, indent=2)


def main():
    p = argparse.ArgumentParser(description="Axure RP 9 (.rp) parser")
    p.add_argument("path", help="Path to the .rp file")
    p.add_argument("-o", "--out", help="Output file path (default: <temp>/prproto_out.txt)")
    p.add_argument("--format", choices=("text", "json"), default="text",
                   help="Output format (default: text)")
    args = p.parse_args()

    if not os.path.exists(args.path):
        sys.stderr.write("File not found: %s\n" % args.path)
        sys.exit(1)

    script_dir = os.path.dirname(os.path.abspath(__file__))
    result = parse_rp(args.path)

    # Console summary (English keys; matches .ps1 stdout shape for cross-tool parity)
    print("FileInfo: path=%s size=%d axure=%s version=%s"
          % (result["path"], result["size"], result["axure"], result["version"] or ""))
    print("GzipBlocks: count=%d" % result["gzip_blocks"])
    print("Extracted: total=%d cjk=%d eng=%d"
          % (result["total_strings"], result["cjk_count"], result["eng_count"]))

    # C1 hardening: when not Axure AND no CJK extracted, emit a clear hint
    if not result["axure"] and result["cjk_count"] == 0:
        print("HINT: magic bytes are not AC EF 09 00 and no CJK text found; "
              "this is likely not an Axure RP 9 file. Consider exporting the "
              "prototype as an Axure HTML package and using parse_axure_html.py.",
              file=sys.stderr)

    labels = load_labels(script_dir)
    if args.format == "json":
        text = render_json(result)
    else:
        text = render_text(result, labels)

    # C1: default output path is the OS temp dir, not beside the (possibly CJK)
    # source path. tempfile.gettempdir() is cross-platform (TEMP on Windows,
    # $TMPDIR or /tmp on macOS/Linux).
    out_path = args.out or os.path.join(tempfile.gettempdir(), "prproto_out.txt")

    with open(out_path, "w", encoding="utf-8") as f:
        f.write(text)
    print(fmt_label(labels, "written", file=out_path))


if __name__ == "__main__":
    main()
