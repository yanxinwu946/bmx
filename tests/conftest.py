import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import bmx  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "sample.html"
BOOKMARKS_HTML = FIXTURE.read_text(encoding="utf-8")


@pytest.fixture()
def con(tmp_path, monkeypatch):
    """每个用例一个全新的库，并用 BMX_DB 指向它（Web 层也走同一个路径）。"""
    db = tmp_path / "bmx.db"
    monkeypatch.setenv("BMX_DB", str(db))
    bmx.invalidate_count()
    c = bmx.connect(db)
    yield c
    c.close()
    bmx.invalidate_count()


@pytest.fixture()
def library(con, tmp_path):
    """导入 tests/fixtures/sample.html：3 条书签、4 个目录。"""
    f = tmp_path / "bookmarks.html"
    f.write_text(BOOKMARKS_HTML, encoding="utf-8")
    bmx.import_file(con, f, "sample")
    return con
