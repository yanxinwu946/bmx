import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

import bmx


@pytest.fixture()
def api(library, monkeypatch):
    """起一个真 HTTP 服务（随机端口），走 BMX_DB 指向的临时库。"""
    srv = ThreadingHTTPServer(("127.0.0.1", 0), bmx.Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        yield base
    finally:
        srv.shutdown()
        srv.server_close()


def _get(url):
    with urllib.request.urlopen(url, timeout=10) as r:
        return r.status, r.headers, r.read()


def _post(url, payload):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status, json.loads(r.read())


def test_index_and_static_assets(api):
    status, headers, body = _get(api + "/")
    assert status == 200 and b"/static/app.js" in body

    status, headers, css = _get(api + "/static/app.css")
    assert status == 200 and headers["Content-Type"].startswith("text/css")

    status, headers, js = _get(api + "/static/app.js")
    assert status == 200 and b"refreshAll" in js


def test_static_route_blocks_path_traversal(api):
    with pytest.raises(urllib.error.HTTPError):
        _get(api + "/static/../bmx.py")


def test_stats_page_and_overview_api(api):
    status, headers, body = _get(api + "/stats")
    assert status == 200 and b"/static/stats.js" in body

    data = json.loads(_get(api + "/api/overview")[2])
    assert data["bookmarks"] == 3
    assert data["monthly"] and data["depths"] and data["top_folders"]
    assert set(data["recent"]) >= {"week", "month", "avg_per_day"}


def test_stats_and_search_api(api):
    status, _, body = _get(api + "/api/stats")
    data = json.loads(body)
    assert data["bookmarks"] == 3 and data["folders"] == 4

    qs = urllib.parse.urlencode({"folder": "收藏夹栏 / AI"})
    status, _, body = _get(api + "/api/search?" + qs)
    res = json.loads(body)
    assert res["total"] == 2


def test_mcp_config_endpoint(api):
    cfg = json.loads(_get(api + "/api/mcp-config")[2])
    assert cfg["config"]["type"] == "stdio"
    assert cfg["config"]["args"] == ["bmx.py", "mcp"]
    assert cfg["config"]["cwd"] == str(bmx.APP_DIR)
    assert cfg["text"].startswith("{") and '"type": "stdio"' in cfg["text"]


def test_bookmark_update_api(api):
    qs = urllib.parse.urlencode({"q": "示例 A"})
    item = json.loads(_get(api + "/api/search?" + qs)[2])["items"][0]
    status, res = _post(api + "/api/bookmark-update", {
        "id": item["id"], "title": "网页里改的标题", "url": item["url"],
        "description": "网页备注", "folders": ["收藏夹栏 / 工具"]})
    assert status == 200 and res["bookmark"]["title"] == "网页里改的标题"

    detail = json.loads(_get(api + "/api/bookmark/" + str(item["id"]))[2])
    assert detail["description"] == "网页备注"
    assert detail["folders"] == ["收藏夹栏 / 工具"]

    qs = urllib.parse.urlencode({"q": "网页备注"})
    assert json.loads(_get(api + "/api/search?" + qs)[2])["total"] == 1


def test_write_operations_refresh_counts(api):
    _, stats0 = _post(api + "/api/group-save", {"name": "工作"})
    ids = json.loads(_get(api + "/api/search?limit=2")[2])["items"]
    status, res = _post(api + "/api/batch", {"op": "delete", "ids": [ids[0]["id"]]})
    assert res["ok"] == 1

    _, _, body = _get(api + "/api/stats")
    assert json.loads(body)["bookmarks"] == 2      # 缓存必须被写操作打掉
