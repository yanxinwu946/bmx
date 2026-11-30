from conftest import BOOKMARKS_HTML

import bmx


def test_import_builds_folder_hierarchy(library):
    st = bmx.stats(library)
    assert st["bookmarks"] == 3            # example.com/a 在两个目录里，仍算一条
    paths = {f["path"] for f in bmx.list_folders(library, "", 100)}
    assert "收藏夹栏 / AI" in paths
    assert "收藏夹栏 / AI / 进阶" in paths
    assert "收藏夹栏 / 工具" in paths


def test_bar_root_items_go_to_uncategorized(con):
    """收藏夹栏根上直接放的书签（没有分目录）入库时归入「收藏夹栏 / 待分类」。"""
    items = [
        {"title": "裸放在栏里的", "url": "https://bare.example.test/x", "folder": "收藏夹栏", "added_at": 0},
        {"title": "有目录的", "url": "https://sub.example.test/y", "folder": "收藏夹栏 / 工具", "added_at": 0},
        {"title": "英文栏名", "url": "https://en.example.test/z", "folder": "Bookmarks bar", "added_at": 0},
    ]
    bmx.import_items(con, items, "test", "test")
    rows = {r["title"]: r["path"] for r in con.execute(
        """SELECT b.title, f.path FROM bookmarks b
           JOIN bookmark_folders bf ON bf.bookmark_id=b.id
           JOIN folders f ON f.id=bf.folder_id""")}
    assert rows["裸放在栏里的"] == "收藏夹栏 / 待分类"
    assert rows["英文栏名"] == "收藏夹栏 / 待分类"
    assert rows["有目录的"] == "收藏夹栏 / 工具"
    # 搜索过滤里的「收藏夹栏」仍是整棵子树，不受这条规则影响
    assert bmx.search(con, "", limit=10, folder="收藏夹栏")["total"] == 3


def test_search_by_text_and_by_folder(library):
    res = bmx.search(library, "示例", limit=10)
    assert res["total"] == 2 and res["used_fts"] is True

    res = bmx.search(library, "", limit=10, folder="收藏夹栏 / 工具")
    assert res["total"] == 1
    assert res["items"][0]["host"] == "tools.example.org"

    # 子树聚合：AI 下含「进阶」里的同一条
    res = bmx.search(library, "", limit=10, folder="收藏夹栏 / AI")
    assert res["total"] == 2


def test_folder_clause_switches_to_in_for_small_subtree(library):
    params = {}
    sql = bmx.folder_clause(library, "收藏夹栏 / 工具", params)
    assert " IN (" in sql and not params


def test_ensure_folder_creates_missing_parents(con):
    fid = bmx.ensure_folder(con, "收藏夹栏 / 新建 / 深层")
    assert fid
    assert con.execute("SELECT COUNT(*) FROM folders WHERE path LIKE '收藏夹栏 / 新建%'").fetchone()[0] == 2


def test_batch_move_copy_remove_delete(library):
    # 明确挑「示例 A」，避免依赖默认排序
    items = bmx.search(library, "示例 A", limit=5)["items"]
    target = items[0]["id"]

    st = bmx.batch_update(library, [target], "copy", "收藏夹栏 / 工具")
    assert st["ok"] == 1
    assert bmx.search(library, "", limit=10, folder="收藏夹栏 / 工具")["total"] == 2

    bmx.batch_update(library, [target], "move", "收藏夹栏 / 新家")
    assert bmx.search(library, "", limit=10, folder="收藏夹栏 / 新家")["total"] == 1

    bmx.batch_update(library, [target], "remove", "收藏夹栏 / 新家")
    assert bmx.search(library, "", limit=10, folder="收藏夹栏 / 新家")["total"] == 0

    bmx.batch_update(library, [target], "delete")
    assert bmx.stats(library, ttl=0)["bookmarks"] == 2


def test_folder_delete_keeps_bookmarks_that_live_elsewhere(library):
    # 「收藏夹栏 / AI」子树里两条书签都只在这里 → 全部删除；工具目录不受影响
    info = bmx.folder_op(library, "delete-info", "收藏夹栏 / AI")
    assert info["folders"] == 2            # AI 与 AI / 进阶
    assert info["bookmarks"] == 2
    assert info["kept"] == 0

    bmx.folder_op(library, "delete", "收藏夹栏 / AI")
    assert bmx.stats(library, ttl=0)["bookmarks"] == 1
    assert bmx.search(library, "", limit=10, folder="收藏夹栏 / AI")["total"] == 0


def test_folder_rename_and_dissolve(library):
    res = bmx.folder_op(library, "rename", "收藏夹栏 / 工具", name="瑞士军刀")
    assert res["path"] == "收藏夹栏 / 瑞士军刀"
    assert bmx.search(library, "", limit=10, folder="收藏夹栏 / 瑞士军刀")["total"] == 1

    bmx.folder_op(library, "dissolve", "收藏夹栏 / 瑞士军刀")
    # 解散后书签并入上级，仍能在上级（含子树）里检索到
    assert bmx.search(library, "", limit=10, folder="收藏夹栏")["total"] == 3


def test_folder_move_keeps_subtree_and_guards_cycles(library):
    """拖动改层级：整棵子树跟着走，子目录与计数都不丢；不能搬到自己或子目录下。"""
    res = bmx.folder_op(library, "move", "收藏夹栏 / AI", target="收藏夹栏 / 工具")
    assert res["path"] == "收藏夹栏 / 工具 / AI"
    paths = {f["path"] for f in bmx.list_folders(library, "", 100)}
    assert "收藏夹栏 / 工具 / AI / 进阶" in paths
    assert bmx.search(library, "", limit=10, folder="收藏夹栏 / 工具 / AI")["total"] == 2

    # 搬回顶层：给空 target 表示不属于任何上级
    res = bmx.folder_op(library, "move", "收藏夹栏 / 工具 / AI", target="")
    assert res["path"] == "AI"
    assert bmx.search(library, "", limit=10, folder="AI")["total"] == 2

    for bad in ("AI", "AI / 进阶"):
        try:
            bmx.folder_op(library, "move", "AI", target=bad)
        except RuntimeError as exc:
            assert "自身或子目录" in str(exc)
        else:  # pragma: no cover - 循环搬动必须被拦住
            raise AssertionError("应当拒绝把目录搬进自身子树")


def test_folder_list_all_includes_parents_without_own_bookmarks(library):
    """移动目标选择器要能选到「自己没书签、内容全在子目录」的父目录。"""
    plain = {f["path"] for f in bmx.list_folders(library, "", 100)}
    full = {f["path"] for f in bmx.list_folders(library, "", 100, all=True)}
    assert "收藏夹栏" not in plain
    assert {"收藏夹栏", "收藏夹栏 / AI / 进阶", "收藏夹栏 / 工具"} <= full


def test_import_is_idempotent(library, tmp_path):
    f = tmp_path / "again.html"
    f.write_text(BOOKMARKS_HTML, encoding="utf-8")
    st = bmx.import_file(library, f, "sample")
    assert st["added"] == 0 and st["updated"] >= 3
    assert bmx.stats(library, ttl=0)["bookmarks"] == 3


def test_update_bookmark_fields_and_folders(library):
    bid = bmx.search(library, "示例 A", limit=5)["items"][0]["id"]

    res = bmx.update_bookmark(library, bid, {
        "title": "示例 A 改", "description": "手动备注",
        "folders": ["收藏夹栏 / 工具"]})
    d = res["bookmark"]
    assert d["title"] == "示例 A 改"
    assert d["description"] == "手动备注"
    assert d["folders"] == ["收藏夹栏 / 工具"]

    # FTS 跟着标题 / 描述更新，旧标题不再命中
    assert bmx.search(library, "示例 A 改", limit=5)["total"] == 1
    assert bmx.search(library, "手动备注", limit=5)["total"] == 1
    titles = [x["title"] for x in bmx.search(library, "示例", limit=10)["items"]]
    assert "示例 A 改" in titles and "示例 A" not in titles
    assert bmx.search(library, "", limit=5, folder="收藏夹栏 / 工具")["total"] == 2


def test_update_bookmark_url_and_conflict(library):
    bid = bmx.search(library, "示例 A", limit=5)["items"][0]["id"]

    res = bmx.update_bookmark(library, bid, {"url": "https://example.com/a2"})
    assert res["bookmark"]["url"] == "https://example.com/a2"
    assert res["bookmark"]["host"] == "example.com"

    # 换成库里已有的网址必须被拦下，原数据不动
    other = bmx.search(library, "示例 B", limit=5)["items"][0]
    try:
        bmx.update_bookmark(library, bid, {"url": other["url"]})
    except RuntimeError as e:
        assert "已在库中存在" in str(e)
    else:
        raise AssertionError("重复网址应当报错")
    assert bmx.get_bookmark(library, bid)["url"] == "https://example.com/a2"

    try:
        bmx.update_bookmark(library, bid, {"url": "javascript:alert(1)"})
    except RuntimeError as e:
        assert "http" in str(e)
    else:
        raise AssertionError("非法协议应当报错")


def test_update_bookmark_can_clear_folders(library):
    bid = bmx.search(library, "示例 A", limit=5)["items"][0]["id"]
    d = bmx.update_bookmark(library, bid, {"folders": []})["bookmark"]
    assert d["folders"] == [] and d["seen"] == 1


def test_export_roundtrip(library, tmp_path):
    body, name = bmx.export_bookmarks(library, "收藏夹栏 / AI")
    assert name.endswith(".html") and b"example.com/a" in body

    out = tmp_path / name
    out.write_bytes(body)
    bmx.import_file(library, out, "roundtrip")
    assert bmx.stats(library, ttl=0)["bookmarks"] == 3


def test_zip_source_uses_member_name(con, tmp_path):
    """压缩包导入时来源只取包内文件名，不拼 zip 名。"""
    import zipfile

    pack = tmp_path / "20261101资源包.zip"
    other = BOOKMARKS_HTML.replace("example.com", "example.org")
    with zipfile.ZipFile(pack, "w") as z:
        z.writestr("甲书签.html", BOOKMARKS_HTML)
        z.writestr("sub/乙书签.html", other)

    bmx.import_zip(con, pack)
    sources = {r[0] for r in con.execute("SELECT DISTINCT source FROM bookmarks")}
    assert sources == {"甲书签", "乙书签"}
