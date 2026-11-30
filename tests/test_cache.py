"""进程内缓存要能看见别的进程（CLI / MCP）对库的写入，否则网页刷新永远拿旧数据。"""
import bmx


def _paths(con):
    return {f["path"] for f in bmx.list_folders(con, "", 500, False, "")}


def test_folder_tree_cache_follows_external_write(library, tmp_path):
    before = _paths(library)
    assert "收藏夹栏 / 外部新增" not in before
    # 换一条连接写库，模拟另一个进程；本进程的缓存应当自动失效
    other = bmx.connect(tmp_path / "bmx.db")
    try:
        bmx.ensure_folder(other, "收藏夹栏 / 外部新增")
        bmx.batch_update(other, [1], "copy", "收藏夹栏 / 外部新增")
    finally:
        other.close()
    assert "收藏夹栏 / 外部新增" in _paths(library)


def test_stats_cache_follows_external_write(library, tmp_path):
    before = bmx.stats(library, ttl=60)["folders"]      # 先进缓存，且 TTL 故意放长
    other = bmx.connect(tmp_path / "bmx.db")
    try:
        bmx.ensure_folder(other, "收藏夹栏 / 另一个目录")
        other.commit()                      # ensure_folder 本身不提交，这里显式落地
    finally:
        other.close()
    assert bmx.stats(library, ttl=60)["folders"] == before + 1


def test_own_write_still_shows_immediately(library):
    before = bmx.bookmarks_total(library)
    bmx.batch_update(library, [1], "delete")
    assert bmx.bookmarks_total(library) == before - 1
