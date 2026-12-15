#!/usr/bin/env python3
"""verify_checksums.py - 按完整性清单逐文件校验白虎数据集本地副本。

与仓库根目录的 checksums.sha256 配套使用（由 generate_manifest.py 生成，
sha256sum 标准格式）。纯标准库实现，Python 3.8+ 可运行。

用法:
  python3 verify_checksums.py --manifest checksums.sha256 --root ./baihu-dataset
  python3 verify_checksums.py --manifest checksums.sha256 --root ./data --check-only-size
  python3 verify_checksums.py --manifest checksums.sha256 --root ./data --json report.json

退出码: 全部通过 0；存在异常 1；清单或路径错误 2。
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

CHUNK = 1 << 20  # 1 MiB


def parse_manifest(path):
    """解析清单，返回 [(sha256, path, size_or_None)]。
    支持 sha256sum 标准格式（.sha256，兼容 GNU coreutils 文本模式转义：
    前置 \\ 的路径，\\n 还原为换行）与 JSON 格式（.json，含 path/size/sha256）。"""
    if path.endswith(".json"):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return [(e["sha256"], e["path"], e.get("size")) for e in data]
    entries = []
    with open(path, encoding="utf-8") as f:
        for lineno, line in enumerate(f, 1):
            line = line.rstrip("\n")
            if not line or line.startswith("#"):
                continue
            parts = line.split(None, 1)
            if len(parts) != 2:
                raise ValueError(f"manifest line {lineno}: bad format")
            sha, p = parts[0].strip(), parts[1]
            if p.startswith("\\"):  # coreutils 转义路径
                p = p[1:].replace("\\n", "\n")
            entries.append((sha, p, None))
    return entries


def file_sha256(fp):
    h = hashlib.sha256()
    with open(fp, "rb") as f:
        while True:
            chunk = f.read(CHUNK)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def verify(entries, root, size_only=False):
    """逐条校验，返回 (results, counts)。results 每条含 path/status/detail。
    size_only 模式仅比对文件大小（需 JSON 清单提供 size），适合 22TB 级数据快速体检。"""
    results = []
    ok = mismatch = missing = 0
    for sha, rel, size in entries:
        fp = root / rel
        if not fp.is_file():
            results.append({"path": rel, "status": "MISSING"})
            missing += 1
            continue
        if size_only:
            if size is None:
                print("error: --check-only-size requires a JSON manifest with sizes",
                      file=sys.stderr)
                sys.exit(2)
            if fp.stat().st_size == size:
                results.append({"path": rel, "status": "OK", "detail": "size-only"})
                ok += 1
            else:
                results.append({"path": rel, "status": "MISMATCH",
                                "detail": f"size expected {size}, "
                                          f"got {fp.stat().st_size}"})
                mismatch += 1
            continue
        actual = file_sha256(fp)
        if actual == sha:
            results.append({"path": rel, "status": "OK"})
            ok += 1
        else:
            results.append({"path": rel, "status": "MISMATCH",
                            "detail": f"expected {sha}, got {actual}"})
            mismatch += 1
    return results, {"ok": ok, "mismatch": mismatch, "missing": missing}


def main():
    ap = argparse.ArgumentParser(description="按 sha256 清单校验本地数据完整性")
    ap.add_argument("--manifest", required=True, help="清单文件（sha256sum 格式）")
    ap.add_argument("--root", required=True, help="本地数据根目录")
    ap.add_argument("--check-only-size", action="store_true",
                    help="快速模式：仅比对文件大小，不计算哈希（适合 22TB 级数据体检）")
    ap.add_argument("--json", dest="json_out", default=None,
                    help="将机器可读报告写入指定文件")
    args = ap.parse_args()

    root = Path(args.root)
    if not root.is_dir():
        print(f"error: root not a directory: {root}", file=sys.stderr)
        sys.exit(2)
    try:
        entries = parse_manifest(args.manifest)
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(2)

    results, counts = verify(entries, root, size_only=args.check_only_size)

    for r in results:
        if r["status"] != "OK":
            print(f"{r['status']}: {r['path']}"
                  + (f" ({r.get('detail', '')})" if r.get("detail") else ""))

    total = len(results)
    print(f"\n{counts['ok']}/{total} OK, {counts['mismatch']} mismatch, "
          f"{counts['missing']} missing"
          + (" (size-only mode)" if args.check_only_size else ""))

    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump({"summary": counts, "total": total, "results": results},
                      f, ensure_ascii=False, indent=2)

    sys.exit(0 if counts["mismatch"] == 0 and counts["missing"] == 0 else 1)


if __name__ == "__main__":
    main()
