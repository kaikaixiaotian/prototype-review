#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
smoke_test.py — self-check for prototype-review skill

WHY: skill安装到新机器后，验证解析器链路（魔数/gzip/raw deflate/字符串提取）
是否正常工作，不依赖任何外部样例文件。

HOW: 现场合成一个最小 Axure 9 格式的字节流：
  - Axure 魔数 AC EF 09 00
  - 一段 JSON 索引（含版本号）
  - 一个 GZIP 块（10字节头 + raw deflate），内含长度前缀 UTF-8 中文字符串
然后跑 parse_axure_rp 的核心函数，断言关键内容被提取到。

跨平台：纯 Python 标准库。运行：
  python smoke_test.py            # 退出码 0=通过，1=失败
  python smoke_test.py -v         # 打印详情
"""

import os
import struct
import sys
import zlib

# 把 scripts 目录加入 path 以便 import 解析器
HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
sys.path.insert(0, SCRIPTS)

import parse_axure_rp  # noqa: E402


def build_minimal_axure_rp():
    """构造一个最小但结构合法的 Axure 9 .rp 字节流。"""
    # 1) Axure 9 头：魔数 AC EF 09 00 + 12 字节占位
    header = b"\xAC\xEF\x09\x00" + b"\x00" * 12

    # 2) JSON 索引片段（含版本号，供 VERSION_RE 匹配）
    json_index = (
        b'{"root":{"children":[]},'
        b'"9.0.0.3646.version":1}'
    )

    # 3) 构造解压后的内容：几条长度前缀 UTF-8 字符串
    #    [u32 LE length][utf8 bytes]
    def lp(s):
        b = s.encode("utf-8")
        return struct.pack("<I", len(b)) + b

    payload = b""
    payload += lp("冒烟测试页面")        # CJK
    payload += lp("请输入字段（最多20字）")  # CJK
    payload += lp("确认")                # CJK
    payload += lp("fill-color")          # latin/structural
    payload += lp("Axure:Page")          # latin/structural
    # 加点噪声字节模拟真实文件（字体/图片二进制），确保过滤器能跳过
    payload += b"\x00\x01\x02\xFF\xFE\x00" * 10

    # 4) gzip 头（10 字节）+ raw deflate 流
    #    gzip 头: 1F 8B 08 00 + 4字节mtime + 00 + 03
    gzip_header = b"\x1F\x8B\x08\x00" + b"\x00\x00\x00\x00" + b"\x00\x03"
    deflater = zlib.compressobj(9, zlib.DEFLATED, -15)
    deflate_stream = deflater.compress(payload) + deflater.flush()
    # gzip 尾部 CRC32 + 原始长度（Python 的 gzip 解压会校验，但我们用 raw deflate 路径，
    # parse_axure_rp 也是走 raw deflate，所以尾部可省略；为完整性仍补上）
    crc = zlib.crc32(payload) & 0xFFFFFFFF
    gzip_trailer = struct.pack("<I", crc) + struct.pack("<I", len(payload) & 0xFFFFFFFF)
    gzip_block = gzip_header + deflate_stream + gzip_trailer

    return header + json_index + gzip_block


def main():
    verbose = "-v" in sys.argv or "--verbose" in sys.argv
    data = build_minimal_axure_rp()

    # 写入临时文件，走 parse_rp 的完整路径
    import tempfile
    tmp = os.path.join(tempfile.gettempdir(), "smoke_test_sample.rp")
    with open(tmp, "wb") as f:
        f.write(data)

    result = parse_axure_rp.parse_rp(tmp)

    failures = []

    # 断言 1：识别为 Axure
    if not result["axure"]:
        failures.append("axure=False，魔数识别失败（期望 True）")

    # 断言 2：版本号提取
    if result["version"] != "9.0.0.3646":
        failures.append("version=%r，期望 '9.0.0.3646'" % result["version"])

    # 断言 3：至少扫到 1 个 gzip 块
    if result["gzip_blocks"] < 1:
        failures.append("gzip_blocks=%d，期望 >= 1" % result["gzip_blocks"])

    # 断言 4：CJK 关键内容提取到
    expected_cjk = {"冒烟测试页面", "请输入字段（最多20字）", "确认"}
    actual_cjk = set(result["cjk"])
    missing = expected_cjk - actual_cjk
    if missing:
        failures.append("CJK 缺失：%s（实际 cjk=%r）" % (missing, result["cjk"]))

    # 断言 5：结构性内容提取到
    expected_eng = {"fill-color", "Axure:Page"}
    actual_eng = set(result["eng"])
    missing_eng = expected_eng - actual_eng
    if missing_eng:
        failures.append("ENG 缺失：%s" % missing_eng)

    # 清理
    try:
        os.remove(tmp)
    except OSError:
        pass

    if verbose:
        print("FileInfo: axure=%s version=%s gzip_blocks=%d"
              % (result["axure"], result["version"], result["gzip_blocks"]))
        print("Extracted: total=%d cjk=%d eng=%d"
              % (result["total_strings"], result["cjk_count"], result["eng_count"]))
        print("CJK sample:", result["cjk"][:5])
        print("ENG sample:", result["eng"][:5])

    if failures:
        print("FAIL: 自检未通过")
        for f in failures:
            print("  -", f)
        sys.exit(1)
    else:
        print("OK: 自检通过（魔数/版本/gzip/字符串提取/中英文分离 全部正常）")
        sys.exit(0)


if __name__ == "__main__":
    main()
