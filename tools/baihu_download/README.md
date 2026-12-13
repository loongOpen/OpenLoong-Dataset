# baihu_download — 白虎数据集下载校验工具

针对白虎数据集（OpenLoong-Community/baihu-dataset，约 22.73TB）的命令行下载与校验工具。解决社区反馈的下载痛点：大文件下载中断后无法续传、缺少独立校验清单。

## 功能

| 命令 | 功能 |
| --- | --- |
| `list` | 列目录/递归列文件（path、size、sha256），可按 `--task`/`--robot` 过滤 |
| `manifest` | 从 tree API 构建 path+size+sha256 清单 |
| `download` | 按清单下载，断点续传（HTTP Range），指数退避重试，增量同步（完整且哈希一致跳过） |
| `verify` | 逐文件校验，输出校验报告（`--report`） |

## 用法

```bash
# 列出某任务某本体的数据文件
python3 baihu_tool.py list --task 人机交互_可乐 --robot QINGLOONG

# 构建清单（会递归遍历，任务级约 7 个 tar、149.7GB）
python3 baihu_tool.py manifest --task 人机交互_可乐 --robot QINGLOONG -o manifest.json

# 下载（可用 --include 子串过滤；建议先小后大）
python3 baihu_tool.py download -m manifest.json -o ./data

# 校验并出报告
python3 baihu_tool.py verify -m manifest.json -o ./data --report report.json
```

备用通道 token 只走环境变量：`ATOMGIT_TOKEN`、`GITCODE_TOKEN`（当前为占位，未实测）。

## 实测记录（2026-12-13/14）

- tree API 匿名列目录：通过（根目录 3 项；v1.0.0 下 42 个任务；任务/本体/文件三层结构）。
- 大文件 Range 续传（0-127.tar，21.3GB）：通过——302 转 CDN 后 206 Partial Content，`content-range: bytes 0-1023/21314723840`；两段分块拼接与 CDN 直读 1MB 哈希一致。
- 小文件断点续传全流程（README.md，11KB）：通过——半截 .part 续传补齐、sha256 校验一致、verify 1/1。
- 增量同步：通过——完整且哈希一致返回 skip。
- 清单构建：通过——人机交互_可乐/QINGLOONG 共 7 个 tar、149.7GB，sha256 齐全。

## 已知限制

- 未做多 GB 大文件端到端下载实测（续传逻辑经 1MB 分块与 11KB 小文件验证）。
- AtomGit/GitCode LFS 备用通道未实测（匿名被 WAF 拦，需登录态）。
- 许可标注不一致（ModelScope cc-by-nc-sa-4.0 vs AtomGit/GitCode 空）待官方确认；工具自身拟 Apache-2.0。
- 纯标准库实现（urllib/hashlib/json/argparse），无第三方依赖，Python 3.6+。
