#!/usr/bin/env python3
"""generate_manifest.py - 为白虎数据集生成全量 sha256 完整性清单。

从 ModelScope 数据集仓库树接口递归拉取全部文件的 path/size/sha256
（LFS 对象的 sha256 即其指针元数据，无需下载文件本体），
输出 sha256sum 标准格式清单，可直接用 `sha256sum -c` 消费，
也可用同目录的 verify_checksums.py 校验。

用法:
  python3 generate_manifest.py -o checksums.sha256
  python3 generate_manifest.py --root v1.0.0/人机交互_可乐 -o partial.sha256

输出两个文件：<output>（sha256sum 标准格式）与 <output>.json（含 path/size/sha256，
供 verify_checksums.py --check-only-size 快速体检使用）。

依赖: 仅 Python 3.8+ 标准库。
"""
import argparse
import json
import sys
import time
import urllib.parse
import urllib.request

API = "https://modelscope.cn/api/v1/datasets/OpenLoong-Community/baihu-dataset/repo"
UA = "baihu-manifest-generator/1.0"
MAX_RETRY = 5


def _get_json(url):
    last = None
    for attempt in range(MAX_RETRY):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 ** attempt)
    raise RuntimeError(f"request failed after {MAX_RETRY} retries: {url} ({last})")


def api_tree(root="", page_size=1000):
    """列目录：返回 [(path, type, size, sha256)]，自动翻页。"""
    out, page = [], 1
    while True:
        q = urllib.parse.urlencode({
            "Revision": "master", "Root": root,
            "PageSize": page_size, "PageNumber": page,
        })
        data = _get_json(f"{API}/tree?{q}")
        files = data["Data"]["Files"]
        out += [(f["Path"], f["Type"], f["Size"], f.get("Sha256", "")) for f in files]
        if page * page_size >= data["Data"]["TotalCount"] or not files:
            break
        page += 1
    return out


def walk_blobs(root=""):
    """递归遍历，返回全部 blob 的 [(path, size, sha256)]。"""
    blobs = []
    for path, typ, size, sha in api_tree(root):
        if typ == "tree":
            blobs += walk_blobs(path)
        elif typ == "blob" and sha:
            blobs.append((path, size, sha))
    return blobs


def coreutils_escape(path):
    """按 GNU coreutils 文本模式转义：含反斜杠或换行的路径整体前置 \\，
    换行转义为 \\n，保证清单每行一条记录可被 sha256sum -c 正确解析。"""
    if "\\" in path or "\n" in path:
        return "\\" + path.replace("\n", "\\n")
    return path


def main():
    ap = argparse.ArgumentParser(description="生成白虎数据集 sha256 完整性清单")
    ap.add_argument("--root", default="", help="起始目录（默认全仓）")
    ap.add_argument("-o", "--output", default="checksums.sha256", help="输出文件")
    args = ap.parse_args()

    blobs = walk_blobs(args.root)
    lines = [f"{sha}  {coreutils_escape(path)}" for path, _size, sha in blobs]
    with open(args.output, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    json_path = args.output + ".json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump([{"path": p, "size": s, "sha256": sha} for p, s, sha in blobs],
                  f, ensure_ascii=False, indent=1)
    print(f"written {len(lines)} entries to {args.output} and {json_path}",
          file=sys.stderr)


if __name__ == "__main__":
    main()
