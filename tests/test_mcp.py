import json
import os
import pathlib
import subprocess
import sys

import bmx


def _rpc(proc, mid, name, args):
    msg = {"jsonrpc": "2.0", "id": mid, "method": "tools/call",
           "params": {"name": name, "arguments": args}}
    proc.stdin.write(json.dumps(msg, ensure_ascii=False).encode("utf-8") + b"\n")
    proc.stdin.flush()
    while (line := proc.stdout.readline()):
        resp = json.loads(line.decode("utf-8"))
        if resp.get("id") == mid:
            return resp
    raise RuntimeError("mcp 子进程提前退出")


def test_mcp_update_bookmark(library):
    bid = bmx.search(library, "示例 A", limit=5)["items"][0]["id"]
    msg = {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
           "params": {"name": "update_bookmark",
                      "arguments": {"id": bid, "title": "AI 改过的标题"}}}
    resp = bmx.handle_request(msg, library)
    assert not resp["result"]["isError"], resp["result"]
    data = json.loads(resp["result"]["content"][0]["text"])
    assert data["bookmark"]["title"] == "AI 改过的标题"
    assert bmx.search(library, "AI 改过的标题", limit=5)["total"] == 1


def test_mcp_chinese_arguments_arrive_intact(library):
    """回归：stdin 按本地编码（cp936）解码时，MCP 的 UTF-8 中文参数会变成乱码或孤立代理字符，
    带中文的调用要么报 surrogates not allowed，要么什么都查不到。mcp_main 必须把 stdin 重配成 UTF-8。"""
    proc = subprocess.Popen(
        [sys.executable, str(pathlib.Path(bmx.__file__)), "mcp"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        # 强制子进程按非 UTF-8（模拟中文 Windows 的 cp936），否则本机跑在 UTF-8 模式下测不出问题
        env={**os.environ, "PYTHONUTF8": "0", "PYTHONIOENCODING": "cp936"},
    )
    try:
        proc.stdin.write(b'{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}\n')
        proc.stdin.flush()
        assert json.loads(proc.stdout.readline())["id"] == 1

        resp = _rpc(proc, 2, "list_folders", {"prefix": "收藏夹栏 / AI"})
        assert not resp["result"]["isError"], resp["result"]
        paths = [f["path"] for f in json.loads(resp["result"]["content"][0]["text"])["folders"]]
        assert paths == ["收藏夹栏 / AI", "收藏夹栏 / AI / 进阶"]
    finally:
        proc.kill()
        proc.wait()
