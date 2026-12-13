#!/usr/bin/env python3
"""baihu_tool - 白虎数据集下载校验工具

ModelScope 为主通道（匿名可用），AtomGit/GitCode LFS 备用通道留 token 占位。

用法:
  python3 baihu_tool.py list    [--task 人机交互_可乐] [--robot QINGLOONG] [--limit N] [--out FILE]
  python3 baihu_tool.py manifest --task 人机交互_可乐 [--robot QINGLOONG] -o manifest.json
  python3 baihu_tool.py download -m manifest.json -o ./data [--include SUBSTR ...]
  python3 baihu_tool.py verify   -m manifest.json -o ./data [--report report.json]
"""
import argparse
import hashlib
import json
import os
import sys
import time
import urllib.parse
import urllib.request

API = "https://modelscope.cn/api/v1/datasets/OpenLoong-Community/baihu-dataset/repo"
UA = "baihu-tool/0.1"
CHUNK = 1 << 20  # 1 MiB
MAX_RETRY = 5

# 备用通道 token 占位：只走本地配置，不写死凭据
ATOMGIT_TOKEN = os.environ.get("ATOMGIT_TOKEN", "")
GITCODE_TOKEN = os.environ.get("GITCODE_TOKEN", "")


def _get(url, headers=None, rng=None, stream=False):
    h = {"User-Agent": UA}
    if headers:
        h.update(headers)
    if rng:
        h["Range"] = f"bytes={rng[0]}-{rng[1]}"
    req = urllib.request.Request(url, headers=h)
    return urllib.request.urlopen(req, timeout=60)


def api_tree(root="", page_size=1000):
    """列目录：返回 [(path, type, size, sha256)]，自动翻页。"""
    out, page = [], 1
    while True:
        q = urllib.parse.urlencode({
            "Revision": "master", "Root": root,
            "PageSize": page_size, "PageNumber": page,
        })
        for attempt in range(MAX_RETRY):
            try:
                with _get(f"{API}/tree?{q}") as r:
                    data = json.load(r)
                break
            except Exception as e:
                if attempt == MAX_RETRY - 1:
                    raise
                time.sleep(2 ** attempt)
        files = data["Data"]["Files"]
        out += [(f["Path"], f["Type"], f["Size"], f["Sha256"]) for f in files]
        if page * page_size >= data["Data"]["TotalCount"] or not files:
            break
        page += 1
    return out


def walk(root=""):
    """递归遍历：返回所有 blob 的 [(path, size, sha256)]。"""
    blobs = []
    for path, typ, size, sha in api_tree(root):
        if typ == "tree":
            blobs += walk(path)
        else:
            blobs.append((path, size, sha))
    return blobs


def file_url(path):
    q = urllib.parse.urlencode({"Revision": "master", "FilePath": path})
    return f"{API}?{q}"  # 302 -> CDN LFS，支持 Range


def download_file(path, dest, size=None, sha256=None, resume=True):
    """断点续传下载单文件；已完整且哈希一致则跳过。返回 (status, bytes_downloaded)。"""
    tmp = dest + ".part"
    done = 0
    # 已有完整文件且哈希一致：增量同步直接跳过
    if size is not None and os.path.exists(dest) and os.path.getsize(dest) == size:
        if not sha256 or _sha256_file(dest) == sha256:
            return "skip", 0
    if resume and os.path.exists(tmp):
        done = os.path.getsize(tmp)
    if size and done > size:
        done = 0
        if os.path.exists(tmp):
            os.remove(tmp)
    if size is not None and done == size:
        if sha256 and _sha256_file(dest if os.path.exists(dest) else tmp) == sha256:
            if not os.path.exists(dest):
                os.replace(tmp, dest)
            return "skip", 0
        done = 0
        if os.path.exists(tmp):
            os.remove(tmp)
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    mode = "ab" if done else "wb"
    attempts = 0
    while True:
        try:
            with _get(file_url(path), rng=(done, "") if done else None, stream=True) as r, \
                 open(tmp, mode) as f:
                if r.status != 206 and done:
                    # 服务器忽略 Range 返回 200 全量：丢弃旧 .part 重下
                    f.seek(0)
                    f.truncate()
                    done = 0
                while True:
                    chunk = r.read(CHUNK)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
            break
        except Exception:
            attempts += 1
            if attempts >= MAX_RETRY:
                raise
            time.sleep(min(2 ** attempts, 60))
            done = os.path.getsize(tmp) if os.path.exists(tmp) else 0
            mode = "ab" if done else "wb"
    if size is not None and os.path.getsize(tmp) != size:
        # 服务器可能忽略 Range 返回全量：重置后按全量重下
        done_full = os.path.getsize(tmp)
        if done_full == size and (not sha256 or _sha256_file(tmp) == sha256):
            os.replace(tmp, dest)
            return "ok", done_full - done
        os.remove(tmp)
        return "size-mismatch", done
    if sha256 and _sha256_file(tmp) != sha256:
        return "sha-mismatch", done
    os.replace(tmp, dest)
    return "ok", done


def _sha256_file(fp):
    h = hashlib.sha256()
    with open(fp, "rb") as f:
        while True:
            b = f.read(CHUNK)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def build_manifest(task=None, robot=None, out=None):
    """构建 path+size+sha256 manifest（可按任务/本体过滤）。"""
    root = "v1.0.0"
    if task:
        root += "/" + task
    if robot:
        root += "/" + robot
    entries = [{"path": p, "size": s, "sha256": h}
               for p, s, h in walk(root) if p.endswith((".tar", ".h5"))]
    m = {"source": "modelscope:OpenLoong-Community/baihu-dataset",
         "root": root, "count": len(entries), "total_bytes": sum(e["size"] for e in entries),
         "files": entries}
    if out:
        with open(out, "w") as f:
            json.dump(m, f, ensure_ascii=False, indent=1)
    return m


def verify(manifest_path, data_dir, report_path=None):
    with open(manifest_path) as f:
        m = json.load(f)
    results = []
    for e in m["files"]:
        fp = os.path.join(data_dir, e["path"])
        if not os.path.exists(fp):
            results.append({"path": e["path"], "status": "missing"})
        elif os.path.getsize(fp) != e["size"]:
            results.append({"path": e["path"], "status": "size-mismatch"})
        else:
            results.append({"path": e["path"],
                            "status": "ok" if _sha256_file(fp) == e["sha256"] else "sha-mismatch"})
    rep = {"verified": sum(1 for r in results if r["status"] == "ok"),
           "total": len(results), "results": results}
    if report_path:
        with open(report_path, "w") as f:
            json.dump(rep, f, ensure_ascii=False, indent=1)
    return rep


def main():
    ap = argparse.ArgumentParser(description="白虎数据集下载校验工具 v0")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("list")
    p.add_argument("--task"); p.add_argument("--robot"); p.add_argument("--limit", type=int)
    p.add_argument("--out")
    p = sub.add_parser("manifest")
    p.add_argument("--task"); p.add_argument("--robot"); p.add_argument("-o", required=True)
    p = sub.add_parser("download")
    p.add_argument("-m", required=True); p.add_argument("-o", required=True)
    p.add_argument("--include", nargs="*", default=[])
    p = sub.add_parser("verify")
    p.add_argument("-m", required=True); p.add_argument("-o", required=True)
    p.add_argument("--report")
    a = ap.parse_args()

    if a.cmd == "list":
        root = "v1.0.0" + ("/" + a.task if a.task else "") + ("/" + a.robot if a.robot else "")
        rows = walk(root) if a.task else api_tree(root)
        if a.limit:
            rows = rows[:a.limit]
        for row in rows:
            path, size, sha = (row[0], row[-2], row[-1]) if len(row) == 3 else (row[0], row[2], row[3])
            print(f"{path}\t{size}\t{sha[:16]}")
        if a.out:
            with open(a.out, "w") as f:
                for row in rows:
                    f.write("\t".join(map(str, row)) + "\n")
    elif a.cmd == "manifest":
        m = build_manifest(a.task, a.robot, a.o)
        print(f"manifest: {m['count']} files, {m['total_bytes']/1e9:.2f} GB -> {a.o}")
    elif a.cmd == "download":
        with open(a.m) as f:
            m = json.load(f)
        for e in m["files"]:
            if a.include and not any(s in e["path"] for s in a.include):
                continue
            dest = os.path.join(a.o, e["path"])
            if os.path.exists(dest) and os.path.getsize(dest) == e["size"] and \
               _sha256_file(dest) == e["sha256"]:
                print(f"skip  {e['path']}")
                continue
            st, n = download_file(e["path"], dest, e["size"], e["sha256"])
            print(f"{st:14s} {e['path']} (+{n}B)")
    elif a.cmd == "verify":
        rep = verify(a.m, a.o, a.report)
        print(f"verify: {rep['verified']}/{rep['total']} ok")


if __name__ == "__main__":
    main()
