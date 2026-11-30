import bmx


def test_group_lifecycle(library):
    g = bmx.group_save(library, None, "工作")
    gid = g["id"]

    bmx.group_folders(library, gid, "add", ["收藏夹栏 / AI", "收藏夹栏 / 工具"])
    g = next(x for x in bmx.groups_list(library) if x["id"] == gid)
    assert g["folder_count"] == 2
    assert g["count"] == 3                      # AI 下 2 条 + 工具 1 条

    assert bmx.search(library, "", limit=10, group=gid)["total"] == 3

    bmx.group_folders(library, gid, "remove", ["收藏夹栏 / 工具"])
    assert bmx.search(library, "", limit=10, group=gid)["total"] == 2

    body, name = bmx.export_group(library, gid)
    assert "工作".encode() in body and b"example.com" in body
    assert name.endswith(".html")

    bmx.group_delete(library, gid)
    assert bmx.groups_list(library) == []


def test_group_names_are_unique(library):
    bmx.group_save(library, None, "学习")
    try:
        bmx.group_save(library, None, "学习")
    except RuntimeError as e:
        assert "同名" in str(e)
    else:
        raise AssertionError("重复分组名应当报错")


def test_group_can_be_renamed(library):
    gid = bmx.group_save(library, None, "旧名")["id"]
    g = bmx.group_save(library, gid, "新名")
    assert g["name"] == "新名"


def test_group_prunes_nested_folders(library):
    gid = bmx.group_save(library, None, "全部")["id"]
    # 同时选父目录和子目录：只保留父目录，计数不重复
    bmx.group_folders(library, gid, "add", ["收藏夹栏", "收藏夹栏 / AI"])
    g = next(x for x in bmx.groups_list(library) if x["id"] == gid)
    assert g["folder_count"] == 1 and g["folders"] == ["收藏夹栏"]
    assert g["count"] == 3


def test_group_set_replaces_membership(library):
    gid = bmx.group_save(library, None, "替换")["id"]
    bmx.group_folders(library, gid, "add", ["收藏夹栏 / AI", "收藏夹栏 / 工具"])
    assert bmx.search(library, "", limit=10, group=gid)["total"] == 3

    st = bmx.group_folders(library, gid, "set", ["收藏夹栏 / 工具"])
    assert st["removed"] == 1 and st["added"] == 0
    g = next(x for x in bmx.groups_list(library) if x["id"] == gid)
    assert g["folders"] == ["收藏夹栏 / 工具"]
    assert bmx.search(library, "", limit=10, group=gid)["total"] == 1


def test_remove_parent_drops_child_selection(library):
    gid = bmx.group_save(library, None, "移除")["id"]
    bmx.group_folders(library, gid, "add", ["收藏夹栏 / AI", "收藏夹栏 / AI / 进阶"])
    bmx.group_folders(library, gid, "remove", ["收藏夹栏 / AI"])
    g = next(x for x in bmx.groups_list(library) if x["id"] == gid)
    assert g["folder_count"] == 0 and g["count"] == 0


def test_group_name_unique_ignoring_case_and_space(library):
    bmx.group_save(library, None, "Work")
    try:
        bmx.group_save(library, None, "  work ")
    except RuntimeError as e:
        assert "同名" in str(e)
    else:
        raise AssertionError("大小写/空格不同但同名的分组应当报错")


def test_folders_search_by_path(library):
    hits = bmx.list_folders(library, q="工具", limit=10)
    assert [h["path"] for h in hits] == ["收藏夹栏 / 工具"]
    assert hits[0]["count"] == 1
