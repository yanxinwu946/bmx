import json
import sqlite3
from pathlib import Path

import bmx

EDGE_JSON = {
    "roots": {
        "bookmark_bar": {
            "type": "folder", "name": "书签栏",
            "children": [
                {"type": "url", "name": "示例 A", "url": "https://example.com/a",
                 "date_added": "13300000000000000"},
                {"type": "folder", "name": "AI", "children": [
                    {"type": "url", "name": "示例 B", "url": "https://example.com/b",
                     "date_added": "13300000000000000"}]},
            ],
        },
        "other": {"type": "folder", "name": "其他收藏夹", "children": []},
    }
}


def _fake_edge(root):
    ud = root / "Microsoft" / "Edge" / "User Data"
    (ud / "Default").mkdir(parents=True)
    (ud / "Default" / "Bookmarks").write_text(json.dumps(EDGE_JSON, ensure_ascii=False), encoding="utf-8")
    return ud


ACCOUNT_JSON = {
    "roots": {
        "bookmark_bar": {"type": "folder", "name": "收藏夹栏", "children": [
            {"type": "url", "name": "账号 C", "url": "https://example.com/c",
             "date_added": "13300000000000000"}]},
        "other": {"type": "folder", "name": "其他收藏夹", "children": []},
    }
}


def _fake_chrome(root, encrypted=False):
    ud = root / "Google" / "Chrome" / "User Data"
    prof = ud / "Default"
    prof.mkdir(parents=True)
    # 真实环境常见：只有账号书签，没有本机 Bookmarks
    (prof / "AccountBookmarks").write_text(json.dumps(ACCOUNT_JSON, ensure_ascii=False), encoding="utf-8")
    if encrypted:
        (prof / "EncryptedAccountBookmarks2").write_bytes(b"binary")
    (ud / "Local State").write_text(json.dumps(
        {"profile": {"info_cache": {"Default": {"name": "个人"}}}}, ensure_ascii=False), encoding="utf-8")
    return ud


def _fake_firefox(root):
    prof = root / "Mozilla" / "Firefox" / "Profiles" / "abc.default"
    prof.mkdir(parents=True)
    _write_places(prof)
    return prof


def _write_places(prof):
    db = prof / "places.sqlite"
    con = sqlite3.connect(db)
    con.executescript("""
        CREATE TABLE moz_places(id INTEGER PRIMARY KEY, url TEXT, title TEXT, dateAdded INTEGER);
        CREATE TABLE moz_bookmarks(id INTEGER PRIMARY KEY, parent INTEGER, guid TEXT,
                                   type INTEGER, title TEXT, fk INTEGER);
        INSERT INTO moz_places VALUES (1, 'https://example.com/f', '示例 F', 1700000000000000);
        INSERT INTO moz_bookmarks VALUES (1, 0, 'root________', 2, '', NULL);
        INSERT INTO moz_bookmarks VALUES (3, 1, 'toolbar_____', 2, '书签工具栏', NULL);
        INSERT INTO moz_bookmarks VALUES (10, 3, 'folder______', 2, 'AI', NULL);
        INSERT INTO moz_bookmarks VALUES (11, 10, 'bookmark____', 1, '示例 F', 1);
    """)
    con.commit()
    con.close()
    return db


def _fake_linux_chromium(config, rel, prof_name="Default"):
    ud = config.joinpath(*rel)
    (ud / prof_name).mkdir(parents=True)
    (ud / prof_name / "Bookmarks").write_text(
        json.dumps(EDGE_JSON, ensure_ascii=False), encoding="utf-8")
    return ud


def _as_windows(monkeypatch, root):
    """固定成 Windows 的路径布局：CI 的 ubuntu 任务上也照样按 LOCALAPPDATA/APPDATA 找。"""
    monkeypatch.setattr(bmx, "_is_linux", lambda: False)
    monkeypatch.setenv("LOCALAPPDATA", str(root))
    monkeypatch.setenv("APPDATA", str(root))


def test_detect_browsers_finds_edge_and_firefox(tmp_path, monkeypatch):
    _as_windows(monkeypatch, tmp_path)
    _fake_edge(tmp_path)
    _fake_firefox(tmp_path)

    _fake_chrome(tmp_path)

    found = {b["id"]: b for b in bmx.detect_browsers()}
    edge = found["edge:Default:Bookmarks"]
    assert edge["count"] == 2 and edge["kind"] == "chromium"
    assert edge["scope"] == "本机书签"
    chrome = found["chrome:Default:AccountBookmarks"]
    assert chrome["count"] == 1 and chrome["scope"] == "账号书签"
    assert "个人" in chrome["name"]  # Local State 里的配置名
    ff = next(b for b in found.values() if b["browser"] == "firefox")
    assert ff["count"] == 1 and ff["kind"] == "firefox"


def test_import_browser_imports_into_library(con, tmp_path, monkeypatch):
    _as_windows(monkeypatch, tmp_path)
    _fake_edge(tmp_path)
    _fake_firefox(tmp_path)

    st = bmx.import_browser(con, "edge")
    assert st["added"] == 2
    assert bmx.stats(con, ttl=0)["bookmarks"] == 2

    # 根节点自己的名字不进路径，不会出现「收藏夹栏 / 书签栏 / AI」
    paths = {f["path"] for f in bmx.list_folders(con, "收藏夹栏", 100)}
    assert "收藏夹栏 / AI" in paths

    # 再导一次 Firefox：库内新增 1 条，不重复
    st = bmx.import_browser(con, "firefox")
    assert st["added"] == 1
    assert bmx.stats(con, ttl=0)["bookmarks"] == 3


def test_encrypted_only_profile_is_flagged(tmp_path, monkeypatch):
    _as_windows(monkeypatch, tmp_path)
    ud = _fake_chrome(tmp_path, encrypted=True)
    (ud / "Default" / "AccountBookmarks").unlink()

    items = bmx.detect_browsers()
    enc = next(b for b in items if b.get("locked"))
    assert enc["count"] == 0 and "已加密" in enc["name"]


def test_import_both_bookmark_files_of_one_profile(con, tmp_path, monkeypatch):
    _as_windows(monkeypatch, tmp_path)
    ud = _fake_chrome(tmp_path)
    # 同一个配置里两份文件，重复 URL 只入一条
    (ud / "Default" / "Bookmarks").write_text(json.dumps(EDGE_JSON, ensure_ascii=False), encoding="utf-8")

    st = bmx.import_browser(con, "chrome")
    assert st["added"] == 3
    st = bmx.import_browser(con, "chrome")  # 幂等
    assert st["added"] == 0


def test_firefox_items_build_folder_path(tmp_path):
    prof = _fake_firefox(tmp_path)
    items = bmx._firefox_items(prof / "places.sqlite")
    assert len(items) == 1
    assert items[0]["folder"] == "书签工具栏 / AI"
    assert items[0]["added_at"] == 1700000000


def test_import_browser_without_sources_raises(con, tmp_path, monkeypatch):
    _as_windows(monkeypatch, tmp_path)
    try:
        bmx.import_browser(con, "all")
    except RuntimeError as e:
        assert "没有找到" in str(e)
    else:
        raise AssertionError("没有浏览器书签时应当报错")


def _as_linux(monkeypatch, tmp_path, config, home):
    monkeypatch.setattr(bmx, "_is_linux", lambda: True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("CHROME_CONFIG_HOME", raising=False)
    monkeypatch.delenv("CHROME_USER_DATA_DIR", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.delenv("APPDATA", raising=False)


def test_detect_browsers_on_linux(tmp_path, monkeypatch):
    config, home = tmp_path / "config", tmp_path / "home"
    _as_linux(monkeypatch, tmp_path, config, home)
    _fake_linux_chromium(config, ("google-chrome",))
    _fake_linux_chromium(config, ("BraveSoftware", "Brave-Browser"), "Profile 1")
    prof = home / ".mozilla" / "firefox" / "abc.default"
    prof.mkdir(parents=True)
    _write_places(prof)

    found = {b["id"]: b for b in bmx.detect_browsers()}
    assert found["chrome:Default:Bookmarks"]["count"] == 2
    assert found["brave:Profile 1:Bookmarks"]["count"] == 2
    ff = next(b for b in found.values() if b["browser"] == "firefox")
    assert ff["count"] == 1
    # 不同平台分隔符不同，按路径分量断言
    assert Path(ff["path"]).parent.name == "abc.default"
    assert Path(ff["path"]).parent.parent.name == "firefox"


def test_linux_import_and_chrome_config_overrides(con, tmp_path, monkeypatch):
    config, home = tmp_path / "config", tmp_path / "home"
    _as_linux(monkeypatch, tmp_path, config, home)
    _fake_linux_chromium(config, ("google-chrome",))

    st = bmx.import_browser(con, "chrome")
    assert st["added"] == 2
    assert bmx.stats(con, ttl=0)["bookmarks"] == 2

    # CHROME_USER_DATA_DIR 直接指到 user_data 目录，优先级高于 ~/.config
    other = tmp_path / "custom" / "chrome-data"
    _fake_linux_chromium(tmp_path / "custom", ("chrome-data",))
    monkeypatch.setenv("CHROME_USER_DATA_DIR", str(other))
    ids = [b["id"] for b in bmx.detect_browsers() if b["browser"] == "chrome"]
    assert ids == ["chrome:Default:Bookmarks"]


def test_linux_xdg_fallback_when_env_missing(tmp_path, monkeypatch):
    home = tmp_path / "home"
    _as_linux(monkeypatch, tmp_path, tmp_path / "unused", home)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    _fake_linux_chromium(home / ".config", ("chromium",))

    found = {b["id"]: b for b in bmx.detect_browsers()}
    assert found["chromium:Default:Bookmarks"]["count"] == 2
