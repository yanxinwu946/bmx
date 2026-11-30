#!/usr/bin/env python3
"""bmx —— 十万级浏览器书签的本地检索工具

设计目标（只复用成熟轮子，不重复造）：
  * 存储 / 检索：SQLite + FTS5（内置全文索引，零外部服务）
  * 中文分词：CJK 二元切分（bigram），索引与查询同一套规则
  * 导入：直接读 Chromium 系（Chrome/Edge/Brave）的 Bookmarks JSON，
          以及 Netscape 书签 HTML（各类资源博主分享的标准格式）
  * 人看：本地网页 UI（127.0.0.1，无需部署）
  * AI 用：stdio MCP server + JSON CLI

不联网抓取页面、不调 LLM，所以十万条可以在几十秒内建完库。
"""

from __future__ import annotations

import argparse
import hmac
import json
import mimetypes
import os
import re
import secrets
import shutil
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.request
import webbrowser
import zipfile
from html import escape as html_escape
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, parse_qsl, quote, unquote, urlencode, urlsplit

APP_DIR = Path(__file__).resolve().parent
VERSION = "0.1.0"

# 性能相关的开关集中放这里，方便按库规模调
STATS_TTL = 8.0        # /api/stats 的进程内缓存秒数（有写操作会立即失效）
BIG_SUBTREE = 300      # 目录子树规模超过这个值就用 EXISTS，否则用 IN
TREE_CHILD_LIMIT = 300  # 目录树展开一层时最多取多少子目录
SAFE_CHARS = r'[\\/:*?"<>|]+'   # 文件名里不能出现的字符


# --------------------------------------------------------------------------
# 基础工具：分词、URL 归一化、分隔符识别
# --------------------------------------------------------------------------

_CJK_RANGES = (
    (0x3400, 0x4DBF),   # 扩展 A
    (0x4E00, 0x9FFF),   # 基本区
    (0xF900, 0xFAFF),   # 兼容汉字
    (0x3040, 0x30FF),   # 日文假名
    (0xAC00, 0xD7AF),   # 韩文音节
)


def _is_cjk(ch: str) -> bool:
    code = ord(ch)
    for lo, hi in _CJK_RANGES:
        if lo <= code <= hi:
            return True
    return False


def tokenize(text: str) -> list[str]:
    """把任意文本切成检索 token：CJK 取二元组，其他文字取整词。"""
    if not text:
        return []
    text = unicodedata.normalize("NFKC", text).lower()
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if _is_cjk(ch):
            j = i
            while j < n and _is_cjk(text[j]):
                j += 1
            run = text[i:j]
            if len(run) == 1:
                out.append(run)
            else:
                out.extend(run[k:k + 2] for k in range(len(run) - 1))
            i = j
        elif ch.isalnum():
            j = i
            while j < n and text[j].isalnum() and not _is_cjk(text[j]):
                j += 1
            word = text[i:j]
            if len(word) >= 2:
                out.append(word)
            i = j
        else:
            i += 1
    return out


_NOISE_TOKENS = {"http", "https", "www"}


def make_doc(title: str, url: str, folder: str, description: str = "") -> tuple[str, str]:
    """返回 (title_tok, tok)。tok 覆盖标题/网址/目录/描述，去重后存 FTS。"""
    title_tok = " ".join(dict.fromkeys(tokenize(title)))
    body = tokenize(unquote(url)) + tokenize(folder) + tokenize(description) + tokenize(title)
    body = [t for t in body if t not in _NOISE_TOKENS]
    tok = " ".join(dict.fromkeys(body))
    return title_tok, tok


_TRACKING_PREFIX = ("utm_",)
_TRACKING_KEYS = {"spm", "vd_source", "gclid", "fbclid"}


def url_key(url: str) -> str:
    """把同一个页面的不同写法收敛成一个去重键（忽略大小写/端口/尾斜杠/常见追踪参数）。"""
    u = (url or "").strip()
    if not u:
        return ""
    p = urlsplit(u)
    host = (p.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    path = p.path.rstrip("/")
    qs = [
        (k, v)
        for k, v in parse_qsl(p.query, keep_blank_values=True)
        if not k.lower().startswith(_TRACKING_PREFIX) and k.lower() not in _TRACKING_KEYS
    ]
    query = urlencode(qs)
    return f"{host}{path}" + (f"?{query}" if query else "")


_SEP_CHARS = "═━▬─—=＝◇◆■□●○"


def looks_like_separator(title: str, url: str) -> bool:
    """资源博主常用“分隔线书签”当作小标题，这类条目不入索引。"""
    if "separator.site" in (url or ""):
        return True
    t = (title or "").strip()
    if not t:
        return False
    if len(t) >= 4 and len(set(t)) <= 3 and any(c in _SEP_CHARS for c in t):
        return True
    return False


def fmt_date(ts: int) -> str:
    if not ts:
        return ""
    try:
        return time.strftime("%Y-%m-%d", time.localtime(ts))
    except (OSError, ValueError, OverflowError):
        return ""


def disp_width(s: str) -> int:
    return sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in s)


def pad(s: str, width: int) -> str:
    s = s or ""
    w = disp_width(s)
    if w > width:
        out, acc = "", 0
        for c in s:
            cw = 2 if unicodedata.east_asian_width(c) in ("W", "F") else 1
            if acc + cw > width - 1:
                break
            out += c
            acc += cw
        return out + "…" + " " * max(0, width - acc - 1)
    return s + " " * (width - w)


# --------------------------------------------------------------------------
# 数据库
# --------------------------------------------------------------------------

# 表的定义在 schema.sql（随仓库发布，cf/schema.sql 是 D1 版本）
DDL = (Path(__file__).resolve().parent / "schema.sql").read_text(encoding="utf-8")


def db_path() -> Path:
    env = os.environ.get("BMX_DB")
    if env:
        return Path(env).expanduser()
    return APP_DIR / "data" / "bmx.db"


def scalar(con: sqlite3.Connection, sql: str, params: tuple | dict = ()) -> int:
    row = con.execute(sql, params).fetchone()
    return row[0] if row and row[0] is not None else 0


_COUNT_CACHE = {"n": 0, "ts": 0.0}
_STATS_CACHE = {"ts": 0.0, "data": None}
_OVERVIEW_CACHE = {"ts": 0.0, "data": None}
_FOLDER_CACHE: dict = {}
# 库文件的写入指纹：大小 + 纳秒级 mtime（db / -wal）。
# 缓存只在进程内，CLI 或另一个 MCP 进程写库时本进程看不到，
# 所以每次读缓存前比对这个指纹，变了就当作“外部写过”，让缓存失效。
_DB_TOKEN: dict = {"token": None}


def invalidate_count() -> None:
    """任何写操作后调用：清掉总数、stats、目录树缓存。"""
    _COUNT_CACHE["ts"] = 0.0
    _STATS_CACHE["ts"] = 0.0
    _STATS_CACHE["data"] = None
    _OVERVIEW_CACHE["ts"] = 0.0
    _OVERVIEW_CACHE["data"] = None
    _FOLDER_CACHE.clear()
    _DB_TOKEN["token"] = None      # 自己的写入已经清了缓存，等下次读时重新记指纹


def db_write_token(con: sqlite3.Connection) -> tuple:
    """库文件的当前写入指纹；取不到（内存库等）时返回固定值。"""
    try:
        db = Path(con.execute("PRAGMA database_list").fetchone()[2])
    except Exception:  # noqa: BLE001
        return ()
    if not str(db):
        return ()
    out = []
    for f in (db, Path(f"{db}-wal")):
        try:
            st = f.stat()
            out.append((st.st_size, st.st_mtime_ns))
        except OSError:
            out.append(None)
    return tuple(out)


def sync_external_writes(con: sqlite3.Connection) -> None:
    """读缓存前调用：库文件被别的进程改过就让本进程的缓存跟着失效。"""
    tok = db_write_token(con)
    if not tok:
        return
    last = _DB_TOKEN["token"]
    if last is None:
        _DB_TOKEN["token"] = tok
    elif tok != last:
        invalidate_count()          # 先清缓存（它会把指纹置空）
        _DB_TOKEN["token"] = tok     # 再记下这次的指纹，避免同一状态反复失效


def bookmarks_total(con: sqlite3.Connection, ttl: float = 5.0) -> int:
    """书签总数走进程内短缓存（COUNT(*) 在大表上要 30-50ms）。"""
    sync_external_writes(con)
    now = time.time()
    if _COUNT_CACHE["ts"] and now - _COUNT_CACHE["ts"] < ttl:
        return _COUNT_CACHE["n"]
    _COUNT_CACHE["n"] = scalar(con, "SELECT COUNT(*) FROM bookmarks")
    _COUNT_CACHE["ts"] = now
    return _COUNT_CACHE["n"]


def connect(path: Path | None = None, create: bool = True) -> sqlite3.Connection:
    p = Path(path) if path else db_path()
    if create:
        p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(p), timeout=30)
    con.row_factory = sqlite3.Row
    if create:
        con.executescript(DDL)
        _ensure_schema(con)
    return con


def _ensure_schema(con: sqlite3.Connection) -> None:
    """老库升级：补上同步写回需要的列（只加列，不动数据）。"""
    cols = {r[1] for r in con.execute("PRAGMA table_info(bookmarks)")}
    if "origin" not in cols:
        # origin: file（文件导入）/ browser（浏览器同步进来）/ manual（在库内新建）
        con.execute("ALTER TABLE bookmarks ADD COLUMN origin TEXT NOT NULL DEFAULT 'file'")
    con.commit()


# --------------------------------------------------------------------------
# 导入
# --------------------------------------------------------------------------

class NetscapeParser(HTMLParser):
    """解析 Netscape 书签 HTML（Chrome / Firefox / Edge / 各类导出工具通用）。"""

    def __init__(self, on_item=None):
        super().__init__(convert_charrefs=True)
        self.on_item = on_item
        self.items: list[dict] = []
        self._stack: list[str] = []
        self._pending_folder: str | None = None
        self._in_h3 = False
        self._in_a = False
        self._in_dd = False
        self._buf: list[str] = []
        self._href = ""
        self._add_date = ""
        self._last: dict | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "dl":
            self._stack.append(self._pending_folder or "")
            self._pending_folder = None
        elif tag == "h3":
            self._in_h3 = True
            self._buf = []
        elif tag == "a":
            a = dict(attrs)
            self._href = (a.get("href") or "").strip()
            self._add_date = a.get("add_date") or ""
            self._in_a = True
            self._buf = []
        elif tag == "dd":
            self._in_dd = True
            self._buf = []

    def handle_endtag(self, tag):
        if tag == "h3" and self._in_h3:
            self._pending_folder = "".join(self._buf).strip()
            self._in_h3 = False
        elif tag == "a" and self._in_a:
            title = "".join(self._buf).strip()
            folder = " / ".join([x for x in self._stack if x])
            ts = 0
            if self._add_date.isdigit():
                ts = int(self._add_date)
            item = {
                "title": title,
                "url": self._href,
                "folder": folder,
                "added_at": ts,
                "description": "",
            }
            self._last = item
            if self.on_item:
                self.on_item(item)
            else:
                self.items.append(item)
            self._in_a = False
        elif tag == "dl":
            if self._stack:
                self._stack.pop()
        elif tag == "dd" and self._in_dd:
            desc = " ".join("".join(self._buf).split())
            if desc and self._last is not None:
                self._last["description"] = desc
            self._in_dd = False

    def handle_data(self, data):
        if self._in_h3 or self._in_a or self._in_dd:
            self._buf.append(data)


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "ignore")


def _chromium_time(value) -> int:
    try:
        n = int(str(value))
    except (TypeError, ValueError):
        return 0
    if n <= 0:
        return 0
    # Chromium 使用 1601-01-01 起的微秒
    if n > 10 ** 13:
        return int(n / 1_000_000 - 11_644_473_600)
    return n


CHROMIUM_ROOTS = {"bookmark_bar": "收藏夹栏", "other": "其他收藏夹", "synced": "移动设备书签"}


def _walk_chromium(node: dict, path: str, out: list[dict], skip_self: bool = False) -> None:
    typ = node.get("type")
    if typ == "url":
        meta = node.get("meta_info") or {}
        out.append({
            "title": (node.get("name") or "").strip(),
            "url": (node.get("url") or "").strip(),
            "folder": path.strip(" /"),
            "added_at": _chromium_time(node.get("date_added")),
            "description": (meta.get("description") or "").strip(),
            "guid": node.get("guid") or "",
        })
        return
    name = (node.get("name") or "").strip()
    child_path = path if skip_self else (f"{path} / {name}".strip(" /") if name else path)
    for child in node.get("children") or []:
        if isinstance(child, dict):
            _walk_chromium(child, child_path, out)


def load_bookmarks_file(path: Path) -> list[dict]:
    """读取一个书签文件，返回统一结构的条目列表。自动识别 Chromium JSON / Netscape HTML。"""
    text = _read_text(path)
    stripped = text.lstrip()
    if stripped.startswith("{") or stripped.startswith("["):
        data = json.loads(text)
        out: list[dict] = []
        roots = data.get("roots") if isinstance(data, dict) else None
        if isinstance(roots, dict):
            for key, root in roots.items():
                if isinstance(root, dict):
                    # 根节点自己通常也叫「书签栏 / 收藏夹栏」，统一换成库里的规范根名
                    _walk_chromium(root, CHROMIUM_ROOTS.get(key, ""), out, skip_self=True)
        else:
            _walk_chromium(data, "", out)
        return out
    parser = NetscapeParser()
    parser.feed(text)
    parser.close()
    return parser.items


SOURCE_MAX = 60


def import_items(con: sqlite3.Connection, items: list[dict], source: str,
                 label: str = "", t0: float | None = None, origin: str = "file",
                 refresh_titles: bool = False, rebuild: bool = True) -> dict:
    """把统一结构的条目写入库（同 URL 合并、多目录归属）。"""
    t0 = t0 or time.time()
    before = scalar(con, "SELECT COUNT(*) FROM bookmarks")
    source = source[:SOURCE_MAX]
    stats = {"file": label, "source": source, "items": len(items),
             "skipped": 0, "updated": 0}
    folder_cache: dict[str, int] = {}

    child_cache: dict[str, dict[str, int]] = {}

    def children_of(parent: str) -> dict[str, int]:
        """parent 的直接子目录：{规范化名字: 目录 id}，同名即视为同一个目录。"""
        m = child_cache.get(parent)
        if m is not None:
            return m
        d = 0 if not parent else parent.count(" / ") + 1
        rows = con.execute(
            "SELECT id, path, name FROM folders WHERE depth=?"
            if not parent else
            "SELECT id, path, name FROM folders WHERE depth=? AND path LIKE ?",
            ((d,) if not parent else (d, parent + " / %"))).fetchall()
        m = {}
        for r in rows:
            parts = r["path"].split(" / ")
            if len(parts) != d + 1:
                continue
            m.setdefault(folder_key(r["name"]), r["id"])
        child_cache[parent] = m
        return m

    def folder_id(fpath: str) -> int:
        """按路径逐级落地：同名目录直接复用，缺父级就补齐。"""
        fpath = canon_folder_path(fpath)
        if not fpath:
            return 0
        fid = folder_cache.get(fpath)
        if fid is not None:
            return fid
        parent = ""
        for i, seg in enumerate(fpath.split(" / ")):
            kids = children_of(parent)
            fid = kids.get(folder_key(seg))
            if fid is None:
                cur = con.execute(
                    "INSERT INTO folders(path, name, depth) VALUES (?,?,?)",
                    ((parent + " / " + seg) if parent else seg, seg, i))
                fid = cur.lastrowid
                kids[folder_key(seg)] = fid
            parent = (parent + " / " + seg) if parent else seg
        folder_cache[fpath] = fid
        return fid

    con.execute("BEGIN")
    if refresh_titles:
        title_upd = "title=excluded.title, title_tok=excluded.title_tok, tok=excluded.tok,"
    else:
        # 文件重导入是幂等的：保留库里已有的标题/描述（可能是用户或浏览器改过的），
        # 只有原来的标题为空时才采用新值；token 必须跟着实际保留的文本走。
        title_upd = ("title=CASE WHEN bookmarks.title='' THEN excluded.title "
                     "ELSE bookmarks.title END, "
                     "title_tok=CASE WHEN bookmarks.title='' THEN excluded.title_tok "
                     "ELSE bookmarks.title_tok END, "
                     "tok=CASE WHEN bookmarks.title='' OR bookmarks.description='' "
                     "THEN excluded.tok ELSE bookmarks.tok END,")
    try:
        for it in items:
            url = it["url"]
            title = it["title"]
            if not url or not url.lower().startswith(("http://", "https://", "ftp://", "file://", "magnet:")):
                stats["skipped"] += 1
                continue
            if looks_like_separator(title, url):
                stats["skipped"] += 1
                continue
            key = url_key(url)
            if not key:
                stats["skipped"] += 1
                continue
            folder = settle_folder(canon_folder_path(it.get("folder") or ""))
            host = (urlsplit(url).hostname or "").lower()
            title_tok, tok = make_doc(title, url, folder, it.get("description") or "")
            added = it.get("added_at") or 0
            try:
                row = con.execute(
                    f"""INSERT INTO bookmarks(url,url_key,title,host,description,added_at,source,origin,title_tok,tok)
                       VALUES (?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(url_key) DO UPDATE SET
                           {title_upd}
                           host=bookmarks.host,
                           description=CASE WHEN bookmarks.description='' THEN excluded.description
                                            ELSE bookmarks.description END,
                           added_at=CASE WHEN bookmarks.added_at=0 THEN excluded.added_at
                                         ELSE bookmarks.added_at END,
                           seen_count=bookmarks.seen_count+1
                       RETURNING id, seen_count""",
                    (url, key, title, host, it.get("description") or "", added, source, origin,
                     title_tok, tok),
                ).fetchone()
            except sqlite3.IntegrityError:
                stats["skipped"] += 1
                continue
            bid = row[0]
            if row[1] > 1:
                stats["updated"] += 1
            if folder:
                con.execute(
                    "INSERT OR IGNORE INTO bookmark_folders(bookmark_id,folder_id) VALUES (?,?)",
                    (bid, folder_id(folder)),
                )
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise

    # 外部内容 FTS 表做一次 rebuild，确保索引与主表一致；批量导入时由调用方统一 rebuild
    if rebuild:
        con.execute("INSERT INTO bm_fts(bm_fts) VALUES('rebuild')")
        con.commit()

    after = scalar(con, "SELECT COUNT(*) FROM bookmarks")
    stats["added"] = after - before
    stats["total"] = after
    stats["seconds"] = round(time.time() - t0, 2)
    invalidate_count()
    return stats


def import_file(con: sqlite3.Connection, path: Path, source: str | None = None,
                rebuild: bool = True) -> dict:
    """导入一个书签文件（自动识别 Chromium JSON / Netscape HTML）。source 可覆盖来源名。"""
    t0 = time.time()
    return import_items(con, load_bookmarks_file(path), source or path.stem, str(path), t0,
                        rebuild=rebuild)


# --------------------------------------------------------------------------
# 本机浏览器 / 压缩包 / 其它来源导入
# --------------------------------------------------------------------------

IMPORT_LOCK = threading.RLock()


def import_zip(con: sqlite3.Connection, path: Path, source: str | None = None) -> dict:
    """导入 zip 里的 HTML / JSON 书签文件（跳过 __MACOSX 等垃圾）。

    来源名只取包内文件名（--source 可统一覆盖），不拼 zip 名，避免出现很长的重复前缀。
    """
    base = (source or path.stem)[:SOURCE_MAX]
    tmpdir = Path(tempfile.mkdtemp(prefix="bmx-zip-"))
    results = []
    try:
        with zipfile.ZipFile(path) as z:
            members = [n for n in z.namelist()
                       if n.lower().endswith((".html", ".htm", ".json"))
                       and not n.startswith("__MACOSX") and not Path(n).name.startswith("._")]
            for i, member in enumerate(members[:60]):
                out = tmpdir / f"{i:02d}_{Path(member).name}"
                with z.open(member) as src, open(out, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                results.append(import_file(con, out, (source or Path(member).stem)[:SOURCE_MAX],
                                           rebuild=False))
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    if not results:
        return {"added": 0, "updated": 0, "skipped": 0, "items": 0, "seconds": 0,
                "file": str(path), "source": base, "results": []}
    # 多个 HTML 逐个 rebuild 会把 5 万条的 FTS 索引重建几十遍，这里只在最后统一重建一次
    con.execute("INSERT INTO bm_fts(bm_fts) VALUES('rebuild')")
    con.commit()
    invalidate_count()
    return _merge_stats(results, label=str(path), source=base)


def _merge_stats(results: list[dict], label: str = "", source: str = "") -> dict:
    return {
        "file": label, "source": source,
        "items": sum(r.get("items", 0) for r in results),
        "added": sum(r.get("added", 0) for r in results),
        "updated": sum(r.get("updated", 0) for r in results),
        "skipped": sum(r.get("skipped", 0) for r in results),
        "total": results[-1].get("total") if results else None,
        "seconds": round(sum(r.get("seconds", 0) for r in results), 2),
        "results": results,
    }


def import_any(con: sqlite3.Connection, path: Path, source: str | None = None) -> dict:
    """按扩展名分派：zip → 解包导入；其余走 import_file。"""
    if path.suffix.lower() == ".zip":
        return import_zip(con, path, source)
    return import_file(con, path, source)


# --------------------------------------------------------------------------
# 本机浏览器：探测 + 只读导入（不改动浏览器自己的书签文件）
# --------------------------------------------------------------------------

# (id, 显示名, Windows 环境变量, Windows user_data 相对路径, Linux user_data 相对路径)
# 路径按目录分量写，不用反斜杠字符串：这样在 Linux 上同样是多级目录，而不是一个奇怪的名字。
# Linux 的 user_data 目录在 $XDG_CONFIG_HOME（默认 ~/.config）下，Chrome 还认 $CHROME_CONFIG_HOME、
# $CHROME_USER_DATA_DIR；路径取自 Chromium 官方的 user_data_dir.md。
CHROMIUM_BROWSERS = (
    ("edge", "Microsoft Edge", "LOCALAPPDATA", ("Microsoft", "Edge", "User Data"),
     ("microsoft-edge",)),
    ("chrome", "Google Chrome", "LOCALAPPDATA", ("Google", "Chrome", "User Data"),
     ("google-chrome",)),
    ("chrome-beta", "Chrome Beta", "LOCALAPPDATA", ("Google", "Chrome Beta", "User Data"),
     ("google-chrome-beta",)),
    ("chrome-dev", "Chrome Dev", "LOCALAPPDATA", ("Google", "Chrome Dev", "User Data"),
     ("google-chrome-unstable",)),
    ("chrome-sxs", "Chrome Canary", "LOCALAPPDATA", ("Google", "Chrome SxS", "User Data"),
     ("google-chrome-canary",)),
    ("brave", "Brave", "LOCALAPPDATA", ("BraveSoftware", "Brave-Browser", "User Data"),
     ("BraveSoftware", "Brave-Browser")),
    ("vivaldi", "Vivaldi", "LOCALAPPDATA", ("Vivaldi", "User Data"),
     ("vivaldi",)),
    ("chromium", "Chromium", "LOCALAPPDATA", ("Chromium", "User Data"),
     ("chromium",)),
    ("opera", "Opera", "APPDATA", ("Opera Software", "Opera Stable"),
     ("opera",)),
)

FIREFOX_ROOTS = {
    "toolbar_____": "书签工具栏",
    "menu________": "书签菜单",
    "unfiled_____": "未分类书签",
    "mobile______": "移动设备书签",
    "tags________": "标签",
}


def _env_path(var: str, *parts: str) -> Path | None:
    base = os.environ.get(var)
    return Path(base).joinpath(*parts) if base else None


def _is_linux() -> bool:
    return sys.platform.startswith("linux")


def _linux_home() -> Path:
    home = os.environ.get("HOME")
    return Path(home) if home else Path.home()


def _config_home(chrome: bool = False) -> Path:
    """Linux 的 XDG 配置根；Chrome 系还认 CHROME_CONFIG_HOME 优先覆盖。"""
    base = os.environ.get("CHROME_CONFIG_HOME") if chrome else None
    base = base or os.environ.get("XDG_CONFIG_HOME")
    return Path(base) if base else _linux_home() / ".config"


def _chromium_user_data(bid: str, env: str, rel: tuple[str, ...],
                        linux_rel: tuple[str, ...]) -> Path | None:
    """算一个 Chromium 系浏览器的 user_data 目录：Windows 用环境变量，Linux 用 XDG。"""
    if _is_linux():
        chrome_like = bid.startswith("chrome") or bid == "chromium"
        override = os.environ.get("CHROME_USER_DATA_DIR") if chrome_like else None
        if override:
            return Path(override)
        return _config_home(chrome_like).joinpath(*linux_rel)
    base = os.environ.get(env)
    return Path(base).joinpath(*rel) if base else None


# 新版 Chromium 把书签拆成两份：本机书签在 Bookmarks，登录账号后的书签在 AccountBookmarks。
# EncryptedBookmarks2 / EncryptedAccountBookmarks2 是开启书签加密时的密文，读不了。
PROFILE_BOOKMARK_FILES = (("Bookmarks", "本机书签"), ("AccountBookmarks", "账号书签"))
ENCRYPTED_ACCOUNT = "EncryptedAccountBookmarks2"

_LOCAL_STATE_NAMES: dict[str, dict[str, str]] = {}


def _profile_display_names(user_data: Path) -> dict[str, str]:
    """从 Local State 读配置的人类可读名字（如「个人」「工作」）。"""
    key = str(user_data)
    hit = _LOCAL_STATE_NAMES.get(key)
    if hit is not None:
        return hit
    names: dict[str, str] = {}
    try:
        info = json.loads((user_data / "Local State").read_text(encoding="utf-8"))
        for folder, meta in (info.get("profile", {}).get("info_cache", {}) or {}).items():
            if isinstance(meta, dict) and meta.get("name"):
                names[folder] = str(meta["name"])
    except (OSError, ValueError):
        names = {}
    _LOCAL_STATE_NAMES[key] = names
    return names


def _chromium_profiles(user_data: Path | None) -> list[Path]:
    """user_data 下带书签文件的配置目录（Default / Profile 1 / Guest Profile …）。"""
    if not user_data or not user_data.is_dir():
        return []
    plain = [name for name, _ in PROFILE_BOOKMARK_FILES]
    out = [d for d in user_data.iterdir()
           if d.is_dir() and any((d / name).is_file() for name in (*plain, ENCRYPTED_ACCOUNT))]
    return sorted(out)


def _firefox_profile_roots() -> list[Path]:
    """各平台放 Firefox 各配置目录的父目录（macOS 暂未覆盖）。"""
    if _is_linux():
        return [_linux_home() / ".mozilla" / "firefox"]
    base = _env_path("APPDATA", "Mozilla", "Firefox")
    return [base / "Profiles"] if base else []


def _firefox_profiles() -> list[Path]:
    return sorted(p for root in _firefox_profile_roots() if root.is_dir()
                  for p in root.glob("*/places.sqlite") if p.is_file())


def _firefox_items(db: Path) -> list[dict]:
    """读 Firefox 的 places.sqlite。复制一份再读，避免正在运行的浏览器锁库。"""
    tmp = Path(tempfile.mkdtemp(prefix="bmx-ff-"))
    try:
        for suffix in ("", "-wal", "-shm"):
            src = Path(str(db) + suffix)
            if src.exists():
                shutil.copy2(src, tmp / (db.name + suffix))
        con = sqlite3.connect(str(tmp / db.name))
        con.row_factory = sqlite3.Row
        try:
            marks = con.execute(
                "SELECT id, parent, guid, type, title, fk FROM moz_bookmarks").fetchall()
            places = {r["id"]: r for r in con.execute(
                "SELECT id, url, title, dateAdded FROM moz_places")}
        finally:
            con.close()

        nodes = {m["id"]: m for m in marks}
        cache: dict[int, str] = {}

        def folder_of(nid: int) -> str:
            if nid in cache:
                return cache[nid]
            parts: list[str] = []
            cur = nodes.get(nid)
            for _ in range(64):
                if cur is None:
                    break
                if cur["guid"] in FIREFOX_ROOTS:
                    parts.insert(0, FIREFOX_ROOTS[cur["guid"]])
                    break
                if cur["type"] == 2 and (cur["title"] or "").strip():
                    parts.insert(0, cur["title"].strip())
                cur = nodes.get(cur["parent"])
            path = " / ".join(p for p in parts if p)
            cache[nid] = path
            return path

        out = []
        for m in marks:
            if m["type"] != 1:
                continue
            p = places.get(m["fk"])
            if not p or not p["url"]:
                continue
            try:
                added = int((p["dateAdded"] or 0) / 1_000_000)
            except (TypeError, ValueError, OverflowError):
                added = 0
            out.append({"title": (m["title"] or p["title"] or "").strip(),
                        "url": p["url"], "folder": folder_of(m["parent"]),
                        "added_at": added, "description": ""})
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def detect_browsers() -> list[dict]:
    """列出本机能找到的书签来源。只读文件，不会写回浏览器。"""
    found: list[dict] = []
    for bid, name, env, rel, linux_rel in CHROMIUM_BROWSERS:
        user_data = _chromium_user_data(bid, env, rel, linux_rel)
        people = _profile_display_names(user_data) if user_data and user_data.is_dir() else {}
        for prof in _chromium_profiles(user_data):
            person = people.get(prof.name) or prof.name
            for fname, label in PROFILE_BOOKMARK_FILES:
                f = prof / fname
                if not f.is_file():
                    continue
                try:
                    count = len(load_bookmarks_file(f))
                except (OSError, ValueError):
                    count = 0
                found.append({"id": f"{bid}:{prof.name}:{fname}", "browser": bid,
                              "kind": "chromium", "scope": label,
                              "name": f"{name} · {person} · {label}",
                              "path": str(f), "count": count})
            if (prof / ENCRYPTED_ACCOUNT).is_file() and not (prof / "AccountBookmarks").is_file():
                found.append({"id": f"{bid}:{prof.name}:encrypted", "browser": bid,
                              "kind": "chromium", "scope": "账号书签", "locked": True,
                              "name": f"{name} · {person} · 账号书签（已加密）",
                              "path": str(prof / ENCRYPTED_ACCOUNT), "count": 0})
    for f in _firefox_profiles():
        try:
            count = len(_firefox_items(f))
        except (OSError, sqlite3.Error):
            count = 0
        found.append({"id": f"firefox:{f.parent.name}", "browser": "firefox", "kind": "firefox",
                      "name": f"Firefox · {f.parent.name}", "path": str(f), "count": count})
    return found


def import_browser(con: sqlite3.Connection, which: str = "all") -> dict:
    """把本机浏览器的书签导入库。which 可以是 all、浏览器名或探测出的 id。"""
    which = (which or "all").strip()
    targets = [t for t in detect_browsers() if t["count"] > 0 and not t.get("locked")]
    if which not in ("", "all"):
        targets = [t for t in targets if which in (t["id"], t["browser"])]
    if not targets:
        raise RuntimeError("没有找到可导入的本机浏览器书签")

    results = []
    for t in targets:
        t0 = time.time()
        items = (_firefox_items(Path(t["path"])) if t["kind"] == "firefox"
                 else load_bookmarks_file(Path(t["path"])))
        results.append(import_items(con, items, t["name"], t["path"], t0,
                                    origin="browser", rebuild=False))
    # 多个来源合并成一次 FTS 重建
    con.execute("INSERT INTO bm_fts(bm_fts) VALUES('rebuild')")
    con.commit()
    invalidate_count()
    return _merge_stats(results, label=which, source="本机浏览器")


# --------------------------------------------------------------------------
# 导出 / 批量管理
# --------------------------------------------------------------------------

def ensure_folder(con: sqlite3.Connection, path: str) -> int:
    path = canon_folder_path(path)
    segs = [p.strip() for p in path.split(" / ") if p.strip()]
    if not segs:
        return 0
    fid = 0
    for i in range(1, len(segs) + 1):
        p = " / ".join(segs[:i])
        row = con.execute("SELECT id FROM folders WHERE path=?", (p,)).fetchone()
        if row:
            fid = row[0]
            continue
        cur = con.execute("INSERT INTO folders(path, name, depth) VALUES (?,?,?)",
                          (p, segs[i - 1], i - 1))
        fid = cur.lastrowid
    return fid


FOLDER_ROOT_ALIAS = {"书签栏": "收藏夹栏", "书签": "收藏夹栏", "bookmarks bar": "收藏夹栏",
                     "其他书签": "其他收藏夹", "other bookmarks": "其他收藏夹",
                     "移动书签": "移动收藏夹", "mobile bookmarks": "移动收藏夹",
                     "工作区": "其他收藏夹", "workspaces": "其他收藏夹"}


def canon_folder_path(path: str) -> str:
    """规范化目录路径：根名别名统一、连续重复段折叠（“收藏夹栏 / 收藏夹栏” 只留一个）。"""
    segs = [s.strip() for s in str(path or "").split(" / ") if s.strip()]
    out: list[str] = []
    for s in segs:
        if not out:
            s = FOLDER_ROOT_ALIAS.get(s, FOLDER_ROOT_ALIAS.get(s.lower(), s))
        if out and out[-1] == s:
            continue
        out.append(s)
    return " / ".join(out)


UNCATEGORIZED = "待分类"


def settle_folder(path: str) -> str:
    """收藏夹栏根上直接放的书签（没有分目录）归入「待分类」，库里不留无归属条目。

    只在入库时用，不动搜索过滤与移动语义：那里「收藏夹栏」仍指整个根。
    """
    return path + " / " + UNCATEGORIZED if path == "收藏夹栏" else path


def repair_folders(con: sqlite3.Connection, dry: bool = False) -> dict:
    """按路径本身重建目录树：合并重复/叠根的目录、补齐缺失的父级、修正 depth。

    只动 folders / bookmark_folders 的树结构，不改书签本身。
    """
    stats = {"folders_before": 0, "folders_after": 0, "renamed": 0, "merged": 0,
             "filled": 0, "links_before": 0, "links_after": 0}
    stats["folders_before"] = con.execute("SELECT COUNT(*) FROM folders").fetchone()[0]
    stats["links_before"] = con.execute("SELECT COUNT(*) FROM bookmark_folders").fetchone()[0]

    rows = con.execute("SELECT id, path FROM folders ORDER BY id").fetchall()
    groups: dict[str, list[sqlite3.Row]] = {}
    for r in rows:
        cp = canon_folder_path(r["path"])
        if not cp:
            continue
        groups.setdefault(cp, []).append(r)

    for cp, members in groups.items():
        keeper = next((m for m in members if m["path"] == cp), members[0])
        for m in members:
            if m["id"] == keeper["id"]:
                continue
            if not dry:
                con.execute(
                    """INSERT OR IGNORE INTO bookmark_folders(bookmark_id, folder_id)
                       SELECT bookmark_id, ? FROM bookmark_folders WHERE folder_id=?""",
                    (keeper["id"], m["id"]))
                con.execute("DELETE FROM bookmark_folders WHERE folder_id=?", (m["id"],))
                con.execute("DELETE FROM folders WHERE id=?", (m["id"],))
            stats["merged"] += 1
        if keeper["path"] != cp:
            if not dry:
                con.execute("UPDATE folders SET path=?, name=?, depth=? WHERE id=?",
                            (cp, cp.split(" / ")[-1], cp.count(" / "), keeper["id"]))
            stats["renamed"] += 1

    # 补齐所有祖先，并让 depth 与路径段数一致
    paths = {r[0] for r in con.execute("SELECT path FROM folders")}
    existing = {r["path"]: r["depth"] for r in
                con.execute("SELECT path, depth FROM folders")}
    for p in sorted(paths, key=lambda x: x.count(" / ")):
        segs = p.split(" / ")
        for i in range(1, len(segs) + 1):
            q = " / ".join(segs[:i])
            if q not in paths:
                if not dry:
                    con.execute("INSERT INTO folders(path, name, depth) VALUES (?,?,?)",
                                (q, segs[i - 1], i - 1))
                paths.add(q)
                stats["filled"] += 1
        want = len(segs) - 1
        if existing.get(p) != want and not dry:
            con.execute("UPDATE folders SET depth=? WHERE path=?", (want, p))

    # 清理空目录（没有链接、也没有子孙）
    prefixes = set()
    for p in paths:
        parts = p.split(" / ")
        for i in range(1, len(parts)):
            prefixes.add(" / ".join(parts[:i]))
    has_links = {r[0] for r in con.execute(
        "SELECT DISTINCT f.path FROM bookmark_folders bf JOIN folders f ON f.id=bf.folder_id")}
    empties = [p for p in paths if p not in has_links and p not in prefixes]
    if empties and not dry:
        con.executemany("DELETE FROM folders WHERE path=?", [(p,) for p in empties])
        stats["pruned"] = len(empties)
    else:
        stats["pruned"] = 0
    if not dry:
        con.commit()
    stats["folders_after"] = stats["folders_before"] if dry else \
        con.execute("SELECT COUNT(*) FROM folders").fetchone()[0]
    stats["links_after"] = stats["links_before"] if dry else \
        con.execute("SELECT COUNT(*) FROM bookmark_folders").fetchone()[0]
    if not dry:
        invalidate_count()
    return stats


def batch_update(con: sqlite3.Connection, ids: list[int], op: str, folder: str = "") -> dict:
    """批量操作：move（只保留目标目录）/ copy（追加目录）/ remove（移出目录）/ delete。"""
    ids = [int(i) for i in ids if str(i).isdigit()]
    if not ids:
        return {"ok": 0, "ids": 0}
    done = 0
    if op in ("move", "copy", "remove") and not folder:
        raise RuntimeError("缺少目标目录")
    if op in ("move", "copy", "remove"):
        folder = canon_folder_path(folder)
    if op == "delete":
        con.executemany("DELETE FROM bookmark_folders WHERE bookmark_id=?",
                        [(bid,) for bid in ids])
        con.executemany("DELETE FROM bookmarks WHERE id=?", [(bid,) for bid in ids])
    elif op == "move":
        fid = ensure_folder(con, folder)
        con.executemany("DELETE FROM bookmark_folders WHERE bookmark_id=?",
                        [(bid,) for bid in ids])
        con.executemany("INSERT OR IGNORE INTO bookmark_folders(bookmark_id,folder_id) VALUES (?,?)",
                        [(bid, fid) for bid in ids])
    elif op == "copy":
        fid = ensure_folder(con, folder)
        con.executemany("INSERT OR IGNORE INTO bookmark_folders(bookmark_id,folder_id) VALUES (?,?)",
                        [(bid, fid) for bid in ids])
    elif op == "remove":
        con.executemany(
            """DELETE FROM bookmark_folders WHERE bookmark_id=?
               AND folder_id IN (SELECT id FROM folders WHERE path=? OR path LIKE ?)""",
            [(bid, folder, folder + " / %") for bid in ids])
    else:
        raise RuntimeError(f"未知操作：{op}")
    done = len(ids)
    con.commit()
    invalidate_count()   # 目录归属变了，目录树与计数缓存都要失效
    return {"ok": done, "op": op, "folder": folder,
            "total": scalar(con, "SELECT COUNT(*) FROM bookmarks")}


EDITABLE_URL_SCHEMES = ("http://", "https://", "ftp://", "file://", "magnet:")


def update_bookmark(con: sqlite3.Connection, bid: int, patch: dict) -> dict:
    """改一条书签的标题 / 网址 / 描述 / 目录归属，只动传入的字段。

    folders 传空列表表示取消归档；传 None 或省略字段表示保持原样。
    网址变更后重建 url_key / host / 检索词，FTS 由触发器跟着同步。
    """
    bid = int(bid or 0)
    row = con.execute("SELECT * FROM bookmarks WHERE id=?", (bid,)).fetchone()
    if not row:
        raise RuntimeError(f"书签不存在：{bid}")
    if row["is_sep"]:
        raise RuntimeError("分隔线条目不能编辑")

    title, url, desc = row["title"], row["url"], row["description"]
    folders = [r[0] for r in con.execute(
        """SELECT f.path FROM bookmark_folders bf JOIN folders f ON f.id=bf.folder_id
           WHERE bf.bookmark_id=? ORDER BY f.path""", (bid,))]
    touch_folders = False

    if patch.get("title") is not None:
        title = str(patch["title"]).replace("\r", "").strip()
    if patch.get("description") is not None:
        desc = str(patch["description"]).strip()
    if patch.get("url") is not None:
        new_url = str(patch["url"]).strip()
        if not new_url:
            raise RuntimeError("网址不能为空")
        if not new_url.lower().startswith(EDITABLE_URL_SCHEMES):
            raise RuntimeError("网址需要以 http:// 或 https:// 开头")
        url = new_url
    if patch.get("folders") is not None:
        raw = patch["folders"]
        if isinstance(raw, str):
            raw = raw.splitlines()
        folders = [canon_folder_path(str(p or "")) for p in raw]
        folders = [f for f in folders if f]
        touch_folders = True

    key = url_key(url)
    if not key:
        raise RuntimeError("网址无法解析出有效主键")
    host = (urlsplit(url).hostname or "").lower()
    title_tok, tok = make_doc(title, url, folders[0] if folders else "", desc)

    con.execute("BEGIN")
    try:
        con.execute(
            """UPDATE bookmarks SET title=?, url=?, url_key=?, host=?, description=?,
               title_tok=?, tok=? WHERE id=?""",
            (title, url, key, host, desc, title_tok, tok, bid))
        if touch_folders:
            con.execute("DELETE FROM bookmark_folders WHERE bookmark_id=?", (bid,))
            for path in folders:
                fid = ensure_folder(con, path)
                con.execute(
                    "INSERT OR IGNORE INTO bookmark_folders(bookmark_id,folder_id) VALUES (?,?)",
                    (bid, fid))
            con.execute("UPDATE bookmarks SET seen_count=? WHERE id=?",
                        (max(len(folders), 1), bid))
        con.execute("COMMIT")
    except sqlite3.IntegrityError as exc:
        con.execute("ROLLBACK")
        raise RuntimeError("这个网址已在库中存在（可能是另一条书签），本次未保存") from exc
    except Exception:
        con.execute("ROLLBACK")
        raise

    invalidate_count()
    return {"ok": 1, "bookmark": get_bookmark(con, bid)}


def _norm_path(path: str) -> str:
    return " / ".join(p.strip() for p in (path or "").split(" / ") if p.strip())


def folder_op(con: sqlite3.Connection, op: str, path: str,
              target: str = "", name: str = "") -> dict:
    """目录级操作：dissolve（解散并入上级）/ merge（合并到目标）/ move（搬到目标目录下）/
    rename（重命名）。"""
    path = canon_folder_path(_norm_path(path))
    if not path:
        raise RuntimeError("目录不能为空")
    like = path + " / %"
    if not con.execute("SELECT 1 FROM folders WHERE path=? OR path LIKE ?", (path, like)).fetchone():
        raise RuntimeError(f"目录不存在：{path}")

    if op == "dissolve":
        bids = [r[0] for r in con.execute(
            """SELECT DISTINCT bf.bookmark_id FROM bookmark_folders bf
               JOIN folders f ON f.id=bf.folder_id
               WHERE f.path=? OR f.path LIKE ?""", (path, like))]
        con.execute("""DELETE FROM bookmark_folders WHERE folder_id IN
                       (SELECT id FROM folders WHERE path=? OR path LIKE ?)""", (path, like))
        parent = path.rsplit(" / ", 1)[0] if " / " in path else ""
        if parent and bids:
            pid = ensure_folder(con, parent)
            for bid in bids:
                con.execute("INSERT OR IGNORE INTO bookmark_folders(bookmark_id,folder_id) VALUES (?,?)",
                            (bid, pid))
        con.execute("DELETE FROM folders WHERE path=? OR path LIKE ?", (path, like))
        con.commit()
        invalidate_count()
        return {"ok": len(bids), "op": op, "path": parent, "moved": len(bids)}

    if op == "merge":
        target = canon_folder_path(_norm_path(target))
        if not target:
            raise RuntimeError("请选择合并的目标目录")
        if target == path or target.startswith(path + " / "):
            raise RuntimeError("目标目录不能是自身或子目录")
        bids = [r[0] for r in con.execute(
            """SELECT DISTINCT bf.bookmark_id FROM bookmark_folders bf
               JOIN folders f ON f.id=bf.folder_id
               WHERE f.path=? OR f.path LIKE ?""", (path, like))]
        con.execute("""DELETE FROM bookmark_folders WHERE folder_id IN
                       (SELECT id FROM folders WHERE path=? OR path LIKE ?)""", (path, like))
        tid = ensure_folder(con, target)
        for bid in bids:
            con.execute("INSERT OR IGNORE INTO bookmark_folders(bookmark_id,folder_id) VALUES (?,?)",
                        (bid, tid))
        con.execute("DELETE FROM folders WHERE path=? OR path LIKE ?", (path, like))
        con.commit()
        invalidate_count()
        return {"ok": len(bids), "op": op, "path": target, "moved": len(bids)}

    if op == "move":
        target = canon_folder_path(_norm_path(target))
        if target == path or target.startswith(path + " / "):
            raise RuntimeError("目标目录不能是自身或子目录")
        leaf = path.split(" / ")[-1]
        new_path = canon_folder_path((target + " / " if target else "") + leaf)
        if new_path == path:
            return {"ok": 0, "op": op, "path": path}
        clash = con.execute(
            """SELECT 1 FROM folders WHERE (path=? OR path LIKE ?)
               AND NOT (path=? OR path LIKE ?) LIMIT 1""",
            (new_path, new_path + " / %", path, like)).fetchone()
        if clash:
            raise RuntimeError(f"目标目录下已有同名目录：{new_path}")
        if target:
            ensure_folder(con, target)
        rows = con.execute("SELECT id,path FROM folders WHERE path=? OR path LIKE ?",
                           (path, like)).fetchall()
        for fid, p in rows:
            np = new_path + p[len(path):]
            con.execute("UPDATE folders SET path=?, name=?, depth=? WHERE id=?",
                        (np, np.split(" / ")[-1], np.count(" / "), fid))
        con.commit()
        invalidate_count()
        return {"ok": len(rows), "op": op, "path": new_path, "from": path}

    if op in ("delete-info", "delete"):
        where_cnt = "(path=? OR path LIKE ?)"
        only_here = """SELECT COUNT(*) FROM bookmarks b
            WHERE EXISTS (SELECT 1 FROM bookmark_folders bf JOIN folders f ON f.id=bf.folder_id
                          WHERE bf.bookmark_id=b.id AND (f.path=? OR f.path LIKE ?))
              AND NOT EXISTS (SELECT 1 FROM bookmark_folders bf2 JOIN folders f2 ON f2.id=bf2.folder_id
                          WHERE bf2.bookmark_id=b.id AND NOT (f2.path=? OR f2.path LIKE ?))"""
        here = """SELECT COUNT(*) FROM bookmarks b
            WHERE EXISTS (SELECT 1 FROM bookmark_folders bf JOIN folders f ON f.id=bf.folder_id
                          WHERE bf.bookmark_id=b.id AND (f.path=? OR f.path LIKE ?))"""
        info = {
            "folders": scalar(con, "SELECT COUNT(*) FROM folders WHERE " + where_cnt,
                              (path, like)),
            "bookmarks": scalar(con, only_here, (path, like, path, like)),
            "kept": scalar(con, here, (path, like)) - scalar(con, only_here, (path, like, path, like)),
        }
        if op == "delete-info":
            return {"ok": 1, "op": op, "path": path, **info}

        con.execute("BEGIN")
        try:
            con.execute("""DELETE FROM bookmarks WHERE EXISTS
                (SELECT 1 FROM bookmark_folders bf JOIN folders f ON f.id=bf.folder_id
                 WHERE bf.bookmark_id=bookmarks.id AND (f.path=? OR f.path LIKE ?))
                AND NOT EXISTS (SELECT 1 FROM bookmark_folders bf2 JOIN folders f2 ON f2.id=bf2.folder_id
                 WHERE bf2.bookmark_id=bookmarks.id AND NOT (f2.path=? OR f2.path LIKE ?))""",
                (path, like, path, like))
            con.execute("""DELETE FROM bookmark_folders WHERE folder_id IN
                           (SELECT id FROM folders WHERE path=? OR path LIKE ?)""", (path, like))
            con.execute("""DELETE FROM folder_group_items WHERE folder_id IN
                           (SELECT id FROM folders WHERE path=? OR path LIKE ?)""", (path, like))
            con.execute("DELETE FROM folders WHERE path=? OR path LIKE ?", (path, like))
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
        invalidate_count()
        return {"ok": 1, "op": op, "path": path, **info,
                "total": scalar(con, "SELECT COUNT(*) FROM bookmarks")}

    if op == "rename":
        name = (name or "").strip().strip("/")
        if not name:
            raise RuntimeError("新名称不能为空")
        parent = path.rsplit(" / ", 1)[0] if " / " in path else ""
        new_path = (parent + " / " if parent else "") + name
        new_path = canon_folder_path(new_path)
        if new_path == path:
            return {"ok": 0, "op": op, "path": path}
        if con.execute("SELECT 1 FROM folders WHERE path=? OR path LIKE ?",
                       (new_path, new_path + " / %")).fetchone():
            raise RuntimeError(f"目标目录已存在：{new_path}")
        rows = con.execute("SELECT id,path FROM folders WHERE path=? OR path LIKE ?",
                           (path, like)).fetchall()
        for fid, p in rows:
            np = new_path + p[len(path):]
            con.execute("UPDATE folders SET path=?, name=? WHERE id=?",
                        (np, np.split(" / ")[-1], fid))
        con.commit()
        invalidate_count()
        return {"ok": len(rows), "op": op, "path": new_path}

    raise RuntimeError(f"未知目录操作：{op}")


def _sql_lit(v) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, (int, float)):
        return str(v)
    return "'" + str(v).replace("'", "''") + "'"


def _sql_batches(table: str, cols: str, rows: list[tuple], per: int = 200) -> list[str]:
    out: list[str] = []
    for i in range(0, len(rows), per):
        chunk = rows[i:i + per]
        vals = ",".join("(" + ",".join(_sql_lit(v) for v in r) + ")" for r in chunk)
        out.append(f"INSERT OR REPLACE INTO {table}({cols}) VALUES {vals};")
    return out


def d1_dump(con: sqlite3.Connection, out: Path, reset: bool = False,
            limit: int = 0, public_roots=("收藏夹栏", "其他收藏夹")) -> dict:
    """导出成 Cloudflare D1 可执行的 SQL（含目录可见性、分组、用户表结构不在此列）。"""
    lines = ["-- bmx → D1 seed  (generated by `bmx.py d1-dump`)", "PRAGMA defer_foreign_keys=TRUE;"]
    if reset:
        for t in ("bookmark_folders", "bookmarks", "folders", "folder_group_items", "folder_groups"):
            lines.append(f"DELETE FROM {t};")

    # 目录：own_public 由根名指定，pub 逐级继承
    fol = con.execute("SELECT id,path,name,depth FROM folders ORDER BY depth, path").fetchall()
    pub_of: dict[str, int] = {}
    fol_rows = []
    for r in fol:
        path = r["path"]
        parent = path.rsplit(" / ", 1)[0] if " / " in path else ""
        own = 1 if path in public_roots else 0
        pub = 1 if own else pub_of.get(parent, 0)
        pub_of[path] = pub
        fol_rows.append((r["id"], path, r["name"], r["depth"], own, pub))
    lines += _sql_batches("folders", "id,path,name,depth,own_public,pub", fol_rows)

    bm = con.execute("""
        SELECT id,url,url_key,title,host,description,added_at,source,is_sep,seen_count,title_tok,tok
        FROM bookmarks ORDER BY id""")
    bm_rows = [tuple(r) for r in bm]
    if limit:
        keep = {r[0] for r in bm_rows[:limit]}
        bm_rows = [r for r in bm_rows if r[0] in keep]
    lines += _sql_batches(
        "bookmarks",
        "id,url,url_key,title,host,description,added_at,source,is_sep,seen_count,title_tok,tok",
        bm_rows)

    if limit:
        bf = con.execute(
            f"""SELECT bookmark_id,folder_id FROM bookmark_folders
                WHERE bookmark_id IN ({','.join(str(i) for i in sorted({r[0] for r in bm_rows}))})"""
        if bm_rows else "SELECT 1 WHERE 0").fetchall()
    else:
        bf = con.execute("SELECT bookmark_id,folder_id FROM bookmark_folders").fetchall()
    lines += _sql_batches("bookmark_folders", "bookmark_id,folder_id", [tuple(r) for r in bf])

    groups = con.execute("SELECT id,name,note,sort,created_at FROM folder_groups").fetchall()
    lines += _sql_batches("folder_groups", "id,name,note,sort,created_at", [tuple(r) for r in groups])
    items = con.execute("SELECT group_id,folder_id,added_at FROM folder_group_items").fetchall()
    lines += _sql_batches("folder_group_items", "group_id,folder_id,added_at", [tuple(r) for r in items])

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"folders": len(fol_rows), "bookmarks": len(bm_rows),
            "relations": len(bf), "groups": len(groups),
            "bytes": out.stat().st_size}


def _netscape(rows, root_name: str = "") -> bytes:
    """把带 folder/title/url/added_at/description 的行输出成 Netscape 书签 HTML。"""
    root: dict = {"items": [], "kids": {}}
    for r in rows:
        rel = r["folder"] or ""
        path = (root_name + " / " + rel) if (root_name and rel) else (root_name or rel)
        node = root
        for part in [p for p in path.split(" / ") if p]:
            node = node["kids"].setdefault(part, {"items": [], "kids": {}})
        node["items"].append(r)

    out = ['<!DOCTYPE NETSCAPE-Bookmark-file-1>',
           '<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=UTF-8">',
           '<TITLE>Bookmarks</TITLE>', '<H1>Bookmarks</H1>', '<DL><p>']

    def emit(node: dict, pad: int):
        ind = "    " * pad
        for r in node["items"]:
            title = html_escape(r["title"] or r["url"])
            desc = (f'\n{ind}    <DD>{html_escape(r["description"])}' if r["description"] else "")
            out.append(f'{ind}<DT><A HREF="{html_escape(r["url"], quote=True)}" '
                       f'ADD_DATE="{r["added_at"] or 0}">{title}</A>{desc}')
        for name, kid in sorted(node["kids"].items()):
            out.append(f"{ind}<DT><H3>{html_escape(name)}</H3>")
            out.append(f"{ind}<DL><p>")
            emit(kid, pad + 1)
            out.append(f"{ind}</DL><p>")

    emit(root, 1)
    out.append("</DL><p>")
    return ("\n".join(out) + "\n").encode("utf-8")


def export_bookmarks(con: sqlite3.Connection, folder: str = "",
                     ids: list[int] | None = None) -> tuple[bytes, str]:
    """导出：整库 / 某个目录（含子树）/ 指定书签。返回 (字节, 文件名)。"""
    where = ["b.is_sep = 0"]
    params: dict = {}
    if ids:
        idlist = ",".join(str(int(i)) for i in ids if str(i).isdigit())
        where.append(f"b.id IN ({idlist})")
    if folder:
        where.append("""EXISTS (SELECT 1 FROM bookmark_folders bf JOIN folders f ON f.id=bf.folder_id
                        WHERE bf.bookmark_id=b.id AND (f.path=:folder OR f.path LIKE :like))""")
        params["folder"] = folder
        params["like"] = folder + " / %"
    rows = con.execute(f"""
        SELECT b.id, b.title, b.url, b.added_at, b.description,
               (SELECT f.path FROM bookmark_folders bf JOIN folders f ON f.id=bf.folder_id
                WHERE bf.bookmark_id=b.id ORDER BY f.path LIMIT 1) AS folder
        FROM bookmarks b WHERE {' AND '.join(where)}
        ORDER BY folder, b.title""", params).fetchall()

    root_name = folder.split(" / ")[-1] if folder else ""
    sub = folder + " / " if folder else ""
    if sub:
        rows = [{"title": r["title"], "url": r["url"], "added_at": r["added_at"],
                 "description": r["description"],
                 "folder": (r["folder"] or "")[len(sub):] if (r["folder"] or "").startswith(sub) else ""}
                for r in rows]
    safe = re.sub(SAFE_CHARS, "_", root_name or "all")[:40] or "bookmarks"
    return _netscape(rows, root_name), f"bmx-{safe}-{time.strftime('%Y%m%d')}.html"


# --------------------------------------------------------------------------
# 目录分组：工作 / 生活 / 学习……（一个目录可以属于多个分组）
# --------------------------------------------------------------------------

def folder_key(name: str) -> str:
    """目录名比较用的键：全半角统一、去多余空格、忽略大小写。"""
    return unicodedata.normalize("NFKC", str(name or "")).strip().lower()


def _group_bases(con: sqlite3.Connection, gid: int) -> list[str]:
    """分组里选中的目录（新增时已剪掉被子目录覆盖的重复项）。"""
    return [r[0] for r in con.execute(
        """SELECT f.path FROM folder_group_items gi JOIN folders f ON f.id = gi.folder_id
           WHERE gi.group_id = ? ORDER BY f.path""", (gid,))]


def prune_folder_paths(paths) -> list[str]:
    """只保留最上层：选了父目录就不再单列它的子目录。"""
    canon = [p for p in (canon_folder_path(str(x)) for x in paths) if p]
    keep: list[str] = []
    for p in sorted(set(canon), key=len):
        if not any(p.startswith(k + " / ") for k in keep):
            keep.append(p)
    return keep


def _folder_condition(bases: list[str], params: dict, tag: str = "g") -> str:
    """目录列表 → (f.path = :p OR f.path LIKE 'p / %') 条件，参数写进 params。"""
    parts = []
    for i, b in enumerate(bases):
        params[f"{tag}{i}_p"] = b
        params[f"{tag}{i}_l"] = b + " / %"
        parts.append(f"(f.path = :{tag}{i}_p OR f.path LIKE :{tag}{i}_l)")
    return " OR ".join(parts)


def group_count(con: sqlite3.Connection, gid: int) -> int:
    """一次查询算出分组里的去重书签数（不再拼几千个目录 id）。"""
    bases = _group_bases(con, gid)
    if not bases:
        return 0
    params: dict = {}
    cond = _folder_condition(bases, params)
    return scalar(
        con,
        f"""SELECT COUNT(DISTINCT bf.bookmark_id) FROM bookmark_folders bf
            JOIN folders f ON f.id = bf.folder_id WHERE {cond}""",
        params) or 0


def groups_list(con: sqlite3.Connection) -> list[dict]:
    out = []
    for r in con.execute("SELECT * FROM folder_groups ORDER BY sort, id"):
        folders = [x[0] for x in con.execute(
            """SELECT f.path FROM folder_group_items gi JOIN folders f ON f.id=gi.folder_id
               WHERE gi.group_id=? ORDER BY f.path""", (r["id"],))]
        out.append({"id": r["id"], "name": r["name"], "note": r["note"],
                    "count": group_count(con, r["id"]), "folders": folders,
                    "folder_count": len(folders)})
    return out


def group_save(con: sqlite3.Connection, gid, name: str, note: str = "") -> dict:
    name = (name or "").strip()
    if not name:
        raise RuntimeError("分组名不能为空")
    if isinstance(gid, str) and gid.isdigit():
        gid = int(gid)
    key = folder_key(name)
    for row in con.execute("SELECT id, name FROM folder_groups"):
        if row["id"] != (gid or 0) and folder_key(row["name"]) == key:
            raise RuntimeError(f"已经有同名分组：{row['name']}")
    if gid:
        if not con.execute("SELECT 1 FROM folder_groups WHERE id=?", (gid,)).fetchone():
            raise RuntimeError("分组不存在")
        con.execute("UPDATE folder_groups SET name=?, note=? WHERE id=?", (name, note, gid))
    else:
        cur = con.execute(
            "INSERT INTO folder_groups(name, note, sort, created_at) VALUES (?,?,?,?)",
            (name, note, 0, int(time.time())))
        gid = cur.lastrowid
    con.commit()
    return next(g for g in groups_list(con) if g["id"] == gid)


def group_delete(con: sqlite3.Connection, gid: int) -> dict:
    con.execute("DELETE FROM folder_group_items WHERE group_id=?", (gid,))
    con.execute("DELETE FROM folder_groups WHERE id=?", (gid,))
    con.commit()
    return {"ok": 1, "groups": groups_list(con)}


def group_folders(con: sqlite3.Connection, gid: int, op: str, paths: list[str]) -> dict:
    """加入 / 移出 / 整体替换分组里的目录；父目录覆盖子目录，不会重复计数。"""
    if op not in ("add", "remove", "set"):
        raise RuntimeError(f"不支持的目录操作：{op}")
    if not con.execute("SELECT 1 FROM folder_groups WHERE id=?", (gid,)).fetchone():
        raise RuntimeError("分组不存在")
    old = set(_group_bases(con, gid))
    incoming = [p for p in (canon_folder_path(str(x)) for x in paths) if p]
    if op == "set":
        target = set(prune_folder_paths(incoming))
    elif op == "add":
        target = set(prune_folder_paths(list(old) + incoming))
    else:
        gone = set(incoming)
        keep = [p for p in old if p not in gone
                and not any(p.startswith(g + " / ") for g in gone)]
        target = set(prune_folder_paths(keep))

    ids: dict[str, int] = {}
    for p in old | target:
        row = con.execute("SELECT id FROM folders WHERE path=?", (p,)).fetchone()
        if row:
            ids[p] = row[0]
    add_rows = [(gid, ids[p], int(time.time())) for p in target - old if p in ids]
    drop_rows = [(gid, ids[p]) for p in old - target if p in ids]
    if drop_rows:
        con.executemany("DELETE FROM folder_group_items WHERE group_id=? AND folder_id=?", drop_rows)
    if add_rows:
        con.executemany(
            """INSERT OR IGNORE INTO folder_group_items(group_id, folder_id, added_at)
               VALUES (?,?,?)""", add_rows)
    con.commit()
    g = next(x for x in groups_list(con) if x["id"] == gid)
    return {"ok": 1, "added": len(add_rows), "removed": len(drop_rows),
            "group": g, "groups": groups_list(con)}


def group_filter(con: sqlite3.Connection, gid: int, params: dict) -> str:
    """分组过滤条件：按目录前缀展开子树，避免拼几千个目录 id。"""
    bases = _group_bases(con, gid)
    if not bases:
        return "0"
    cond = _folder_condition(bases, params)
    return ("b.id IN (SELECT bf.bookmark_id FROM bookmark_folders bf "
            "JOIN folders f ON f.id = bf.folder_id WHERE " + cond + ")")


def export_group(con: sqlite3.Connection, gid: int) -> tuple[bytes, str]:
    """导出分组：顶层目录就是分组名，路径相对分组选中的目录。"""
    g = con.execute("SELECT id, name FROM folder_groups WHERE id=?", (gid,)).fetchone()
    if not g:
        raise RuntimeError("分组不存在")
    bases = sorted(_group_bases(con, gid), key=len)
    if not bases:
        raise RuntimeError(f"分组「{g['name']}」还没有选中任何目录")
    conds = " OR ".join(["(f.path = ? OR f.path LIKE ?)"] * len(bases))
    args: list = []
    for b in bases:
        args += [b, b + " / %"]
    rows = con.execute(f"""
        SELECT b.id, b.title, b.url, b.added_at, b.description, MIN(f.path) AS path
        FROM bookmarks b
        JOIN bookmark_folders bf ON bf.bookmark_id = b.id
        JOIN folders f ON f.id = bf.folder_id
        WHERE b.is_sep = 0 AND ({conds})
        GROUP BY b.id ORDER BY path, b.title""", args).fetchall()
    if not rows:
        raise RuntimeError(f"分组「{g['name']}」里还没有书签")

    def rel(full: str) -> str:
        for b in sorted(bases, key=len, reverse=True):
            if full == b:
                return ""
            if full.startswith(b + " / "):
                return full[len(b) + 3:]
        return ""

    out_rows = [{"title": r["title"], "url": r["url"], "added_at": r["added_at"],
                 "description": r["description"], "folder": rel(r["path"] or "")} for r in rows]
    safe = re.sub(SAFE_CHARS, "_", g["name"])[:40] or "group"
    return _netscape(out_rows, g["name"]), f"bmx-{safe}-{time.strftime('%Y%m%d')}.html"
# --------------------------------------------------------------------------
# 查询
# --------------------------------------------------------------------------

def _fts_term(t: str) -> str:
    if t.isascii() and t.isalnum() and len(t) >= 3:
        return t + "*"
    return '"' + t.replace('"', '""') + '"'


FOLDER_FILTER = """EXISTS (
    SELECT 1 FROM bookmark_folders bf JOIN folders f ON f.id = bf.folder_id
    WHERE bf.bookmark_id = b.id AND (f.path = :folder OR f.path LIKE :folder_like)
)"""


def folder_clause(con: sqlite3.Connection, folder: str, params: dict,
                  big: int = BIG_SUBTREE) -> str:
    """按子树规模选策略：小目录用 IN 子查询（9ms vs 300ms），
    大目录用 EXISTS（命中率高可早停，IN 反而要物化上万个 folder id）。"""
    ids = [r[0] for r in con.execute(
        "SELECT id FROM folders WHERE path = ? OR path LIKE ?", (folder, folder + " / %"))]
    if len(ids) > big:
        params["folder"] = folder
        params["folder_like"] = folder + " / %"
        return FOLDER_FILTER
    return ("b.id IN (SELECT bf.bookmark_id FROM bookmark_folders bf WHERE bf.folder_id IN ("
            + (",".join(str(i) for i in ids) or "0") + "))")


def parse_query(q: str) -> tuple[list[list[str]], str, str, str]:
    """把查询拆成「OR 组」，每组内部是 AND。

    支持 `folder:xxx` / `site:xxx` / `source:xxx` / `#目录` 过滤；
    `OR` 或 `|` 表示任一命中，例如 `红队 OR 蓝队`、`kali|parrot`。
    """
    folder, site, source, rest = "", "", "", []
    for part in (q or "").split():
        low = part.lower()
        if low.startswith("folder:"):
            folder = part[7:]
        elif low.startswith("site:"):
            site = part[5:]
        elif low.startswith("source:"):
            source = part[7:]
        elif low.startswith("#") and len(part) > 1:
            folder = part[1:]
        else:
            rest.append(part)
    text = " ".join(rest)
    groups: list[list[str]] = []
    for chunk in re.split(r"\s+OR\s+|\|", text, flags=re.IGNORECASE):
        toks = tokenize(chunk)
        if toks:
            groups.append(toks)
    return groups, folder, site, source


def _select_sql(where: str, order: str, has_fts: bool) -> str:
    rank = "bm25(bm_fts, 6.0, 1.0)" if has_fts else "0"
    return f"""
    SELECT b.id, b.url, b.title, b.host, b.description, b.added_at, b.seen_count, b.source,
           {rank} AS score
    FROM {"bm_fts JOIN bookmarks b ON b.id = bm_fts.rowid" if has_fts else "bookmarks b"}
    WHERE {where}
    {order}
    LIMIT :limit OFFSET :offset
    """


def _folders_for(con: sqlite3.Connection, ids: list[int]) -> dict[int, list[str]]:
    """一次性取回一批书签的目录，避免逐行相关子查询。"""
    if not ids:
        return {}
    sql = ("SELECT bf.bookmark_id, f.path FROM bookmark_folders bf "
           "JOIN folders f ON f.id = bf.folder_id WHERE bf.bookmark_id IN ("
           + ",".join("?" * len(ids)) + ") ORDER BY f.path")
    out: dict[int, list[str]] = {}
    for bid, path in con.execute(sql, ids):
        out.setdefault(bid, []).append(path)
    return out


def search(con: sqlite3.Connection, q: str, limit: int = 30, offset: int = 0,
           folder: str = "", site: str = "", source: str = "", group: int = 0) -> dict:
    t0 = time.perf_counter()
    groups, q_folder, q_site, q_source = parse_query(q)
    folder = canon_folder_path(folder or q_folder)
    site = site or q_site
    source = source or q_source
    all_tokens = [t for g in groups for t in g]

    where = ["b.is_sep = 0"]
    params: dict = {"limit": limit, "offset": offset}
    if folder:
        where.append(folder_clause(con, folder, params))
    if site:
        site = site.lower().replace("https://", "").replace("http://", "").strip("/")
        where.append("(b.host = :site OR b.host LIKE :site_like)")
        params["site"] = site
        params["site_like"] = "%." + site
    if source:
        where.append("b.source = :source")
        params["source"] = source
    if group:
        where.append(group_filter(con, int(group), params))

    used_fts = False
    rows: list[sqlite3.Row] = []
    total = 0
    fetch = limit * 3 if (groups and offset == 0 and limit <= 100) else limit
    params["limit"] = fetch

    if not groups:
        order = "ORDER BY b.added_at DESC, b.id DESC"
        sql = _select_sql(" AND ".join(where), order, False)
        rows = con.execute(sql, params).fetchall()
        plain = all(w == "b.is_sep = 0" for w in where)
        total = bookmarks_total(con) if plain else scalar(
            con,
            "SELECT COUNT(*) FROM bookmarks b WHERE " + " AND ".join(where),
            {k: v for k, v in params.items() if k not in ("limit", "offset")},
        )
    elif all(len(t) >= 2 for t in all_tokens):
        used_fts = True
        where.append("bm_fts MATCH :match")
        params["match"] = " OR ".join(
            " AND ".join(_fts_term(t) for t in g) for g in groups)
        sql = _select_sql(" AND ".join(where), "ORDER BY score", True)
        rows = con.execute(sql, params).fetchall()
        total = scalar(
            con,
            "SELECT COUNT(*) FROM bm_fts JOIN bookmarks b ON b.id = bm_fts.rowid WHERE "
            + " AND ".join(where),
            {k: v for k, v in params.items() if k not in ("limit", "offset")},
        )
        # 首屏重排：整串短语命中标题 > 所有词命中标题 > 纯 bm25
        phrase = " ".join(
            p for p in (q or "").split()
            if not p.lower().startswith(("folder:", "site:", "source:", "#"))
            and p.upper() != "OR" and p != "|"
        )
        phrase = unicodedata.normalize("NFKC", phrase).lower().replace(" ", "")
        if offset == 0 and phrase and len(rows) > 1:
            def boost(r):
                title = unicodedata.normalize("NFKC", r["title"] or "").lower()
                b = 0.0
                if phrase and phrase in title.replace(" ", ""):
                    b += 6.0
                if all_tokens and all(t in set(tokenize(r["title"])) for t in all_tokens):
                    b += 3.0
                return -r["score"] + b
            rows = sorted(rows, key=boost, reverse=True)[:limit]

    if not rows:
        used_fts = False
        where = [w for w in where if "bm_fts MATCH" not in w]
        for i, t in enumerate(all_tokens):
            where.append(f"b.tok LIKE :like{i}")
            params[f"like{i}"] = f"%{t}%"
        sql = _select_sql(" AND ".join(where), "ORDER BY b.added_at DESC, b.id DESC", False)
        rows = con.execute(sql, params).fetchall()
        total = scalar(
            con,
            "SELECT COUNT(*) FROM bookmarks b WHERE " + " AND ".join(where),
            {k: v for k, v in params.items() if k not in ("limit", "offset")},
        )

    final = rows[:limit]
    fmap = _folders_for(con, [r["id"] for r in final])
    items = []
    for r in final:
        folders = fmap.get(r["id"], [])
        items.append({
            "id": r["id"],
            "title": r["title"] or r["host"] or r["url"],
            "url": r["url"],
            "host": r["host"],
            "folder": folders[0] if folders else "",
            "folders": folders,
            "date": fmt_date(r["added_at"]),
            "seen": len(folders) or r["seen_count"],
            "source": r["source"],
        })
    return {
        "q": q,
        "folder": folder,
        "site": site,
        "total": total,
        "used_fts": used_fts,
        "took_ms": round((time.perf_counter() - t0) * 1000, 1),
        "items": items,
    }


def get_bookmark(con: sqlite3.Connection, bid: int | None = None, url: str = "") -> dict | None:
    if bid is not None:
        row = con.execute("SELECT * FROM bookmarks WHERE id=?", (bid,)).fetchone()
    elif url:
        row = con.execute("SELECT * FROM bookmarks WHERE url=? OR url_key=?", (url, url_key(url))).fetchone()
    else:
        return None
    if not row:
        return None
    folders = [r[0] for r in con.execute(
        """SELECT f.path FROM bookmark_folders bf JOIN folders f ON f.id=bf.folder_id
           WHERE bf.bookmark_id=? ORDER BY f.path""", (row["id"],))]
    return {
        "id": row["id"],
        "title": row["title"],
        "url": row["url"],
        "host": row["host"],
        "description": row["description"],
        "folders": folders,
        "date": fmt_date(row["added_at"]),
        "source": row["source"],
        "origin": row["origin"] if "origin" in row.keys() else "file",
        "seen": len(folders) if folders else max(row["seen_count"], 1),
    }


def list_folders(con: sqlite3.Connection, prefix: str = "", limit: int = 5000,
                 direct: bool = False, q: str = "", all: bool = False) -> list[dict]:
    sync_external_writes(con)
    key = (prefix, limit, direct, q, all)
    hit = _FOLDER_CACHE.get(key)
    if hit is not None:
        return hit
    out = _list_folders(con, prefix, limit, direct, q, all)
    _FOLDER_CACHE[key] = out
    return out


def _list_folders(con: sqlite3.Connection, prefix: str, limit: int, direct: bool,
                  q: str = "", all: bool = False) -> list[dict]:
    if q:
        # 按路径片段找目录（分组弹层搜索用），count 是该目录自己的条目数
        found = con.execute(
            """SELECT f.path, f.depth, COUNT(*) c FROM folders f
               JOIN bookmark_folders bf ON bf.folder_id = f.id
               WHERE f.path LIKE ? GROUP BY f.id ORDER BY c DESC, f.path LIMIT ?""",
            (f"%{q}%", limit)).fetchall()
        out = []
        for r in found:
            kids = con.execute("SELECT 1 FROM folders WHERE path LIKE ? LIMIT 1",
                               (r["path"] + " / %",)).fetchone()
            out.append({"path": r["path"], "name": r["path"].split(" / ")[-1],
                        "depth": r["depth"], "count": r["c"], "has_kids": bool(kids)})
        return out

    rows = con.execute(
        """SELECT f.path, f.depth, COUNT(*) c
           FROM folders f JOIN bookmark_folders bf ON bf.folder_id=f.id
           GROUP BY f.id ORDER BY f.path"""
    ).fetchall()
    if not direct:
        if all:
            # 移动目标选择器要连空目录一起列出来（刚建的目录还没有书签）
            rows = con.execute(
                """SELECT f.path, f.depth, COUNT(bf.bookmark_id) c
                   FROM folders f LEFT JOIN bookmark_folders bf ON bf.folder_id=f.id
                   GROUP BY f.id ORDER BY f.path"""
            ).fetchall()
        out = [{"path": r["path"], "depth": r["depth"], "count": r["c"]} for r in rows]
        if prefix:
            out = [x for x in out if x["path"] == prefix or x["path"].startswith(prefix + " / ")]
        return out[:limit]

    # 聚合每个目录（含所有子孙）的条目数
    agg: dict[str, int] = {}
    for r in rows:
        parts = r["path"].split(" / ")
        for i in range(1, len(parts) + 1):
            p = " / ".join(parts[:i])
            agg[p] = agg.get(p, 0) + r["c"]
    # 目录本身可能没有直接书签（内容全在子目录里），所以候选集要用整棵树，而不是只取有链接的行
    allpaths = {r[0] for r in con.execute("SELECT path FROM folders")}
    parents: set[str] = set()
    for p in allpaths:
        parts = p.split(" / ")
        for i in range(1, len(parts)):
            parents.add(" / ".join(parts[:i]))
    prefix_depth = prefix.count(" / ") + 1 if prefix else 0
    selected = []
    for p in allpaths:
        if prefix and not p.startswith(prefix + " / "):
            continue
        if p.count(" / ") != prefix_depth:
            continue
        cnt = agg.get(p, 0)
        selected.append({"path": p, "name": p.split(" / ")[-1], "depth": p.count(" / "),
                         "count": cnt, "has_kids": p in parents})
    selected.sort(key=lambda x: -x["count"])
    return selected[:limit]


def stats(con: sqlite3.Connection, ttl: float = STATS_TTL) -> dict:
    """概览页每步操作都会重取，聚合查询本身 0.5s+，这里做 8 秒进程内缓存。"""
    sync_external_writes(con)
    now = time.time()
    if _STATS_CACHE["data"] is not None and now - _STATS_CACHE["ts"] < ttl:
        return _STATS_CACHE["data"]
    data = _stats(con)
    _STATS_CACHE["data"] = data
    _STATS_CACHE["ts"] = now
    return data


def _stats(con: sqlite3.Connection) -> dict:
    db = Path(con.execute("PRAGMA database_list").fetchone()[2])
    total = bookmarks_total(con)
    hosts = scalar(con, "SELECT COUNT(DISTINCT host) FROM bookmarks WHERE is_sep=0")
    folders = scalar(con, "SELECT COUNT(*) FROM folders")
    dup = scalar(con, """SELECT COUNT(*) FROM (
                             SELECT bookmark_id FROM bookmark_folders
                             GROUP BY bookmark_id HAVING COUNT(*)>1)""")
    top = [
        {"host": r["host"], "count": r["c"]}
        for r in con.execute(
            """SELECT host, COUNT(*) c FROM bookmarks WHERE is_sep=0 AND host<>''
               GROUP BY host ORDER BY c DESC LIMIT 20""")
    ]
    src = [
        {"source": r["source"], "count": r["c"]}
        for r in con.execute(
            """SELECT source, COUNT(*) c FROM bookmarks WHERE is_sep=0
               GROUP BY source ORDER BY c DESC LIMIT 30""")
    ]
    newest = scalar(con, "SELECT MAX(added_at) FROM bookmarks")
    return {
        "bookmarks": total,
        "hosts": hosts,
        "folders": folders,
        "merged_duplicates": dup,
        "db_mb": round(db.stat().st_size / 1024 / 1024, 1) if db.exists() else 0,
        "db_path": str(db),
        "top_hosts": top,
        "sources": src,
        "newest": fmt_date(newest),
    }


OVERVIEW_TTL = 30.0


def overview(con: sqlite3.Connection, ttl: float = OVERVIEW_TTL) -> dict:
    """统计页用的一揽子聚合。查询比 stats 重，缓存更久（有写操作会失效）。"""
    sync_external_writes(con)
    now = time.time()
    if _OVERVIEW_CACHE["data"] is not None and now - _OVERVIEW_CACHE["ts"] < ttl:
        return _OVERVIEW_CACHE["data"]
    data = _overview(con)
    _OVERVIEW_CACHE["data"] = data
    _OVERVIEW_CACHE["ts"] = now
    return data


def _overview(con: sqlite3.Connection) -> dict:
    base = stats(con)
    total = base["bookmarks"]

    # 目录 Top：某个根吃掉八成以上时（收藏夹栏 43k/43k），展开到它的下一级
    roots = list_folders(con, "", 500, True)
    top = roots
    if roots and roots[0]["count"] >= total * 0.8 and roots[0].get("has_kids"):
        top = list_folders(con, roots[0]["path"], 500, True) + roots[1:]
    top_folders = [{"path": f["path"], "name": f["name"], "count": f["count"]}
                   for f in top[:12]]

    monthly = [
        {"ym": r["ym"], "count": r["c"]}
        for r in con.execute(
            """SELECT strftime('%Y-%m', added_at, 'unixepoch', 'localtime') ym, COUNT(*) c
               FROM bookmarks WHERE is_sep=0 AND added_at>0
               GROUP BY ym ORDER BY ym DESC LIMIT 24""")
    ][::-1]
    yearly = [
        {"year": r["y"], "count": r["c"]}
        for r in con.execute(
            """SELECT strftime('%Y', added_at, 'unixepoch', 'localtime') y, COUNT(*) c
               FROM bookmarks WHERE is_sep=0 AND added_at>0
               GROUP BY y ORDER BY y DESC LIMIT 12""")
    ][::-1]

    depths = [
        {"depth": r["d"], "count": r["c"]}
        for r in con.execute(
            """SELECT f.depth d, COUNT(*) c FROM bookmark_folders bf
               JOIN folders f ON f.id=bf.folder_id GROUP BY f.depth ORDER BY f.depth""")
    ]
    origins = [
        {"origin": r["o"] or "file", "count": r["c"]}
        for r in con.execute(
            """SELECT origin o, COUNT(*) c FROM bookmarks WHERE is_sep=0
               GROUP BY o ORDER BY c DESC""")
    ]

    # 域名后缀（取 host 末两段，24k 站点量级在内存里聚合足够快）
    suffixes: dict[str, int] = {}
    for r in con.execute("SELECT host, COUNT(*) c FROM bookmarks WHERE is_sep=0 AND host<>'' GROUP BY host"):
        parts = r["host"].split(".")
        key = ".".join(parts[-2:]) if len(parts) > 1 else r["host"]
        suffixes[key] = suffixes.get(key, 0) + r["c"]
    suffix_top = [{"suffix": k, "count": v}
                  for k, v in sorted(suffixes.items(), key=lambda kv: -kv[1])[:12]]

    now = time.time()
    w7 = scalar(con, "SELECT COUNT(*) FROM bookmarks WHERE is_sep=0 AND added_at >= ?", (now - 7 * 86400,))
    d30 = scalar(con, "SELECT COUNT(*) FROM bookmarks WHERE is_sep=0 AND added_at >= ?", (now - 30 * 86400,))
    first = scalar(con, "SELECT MIN(NULLIF(added_at,0)) FROM bookmarks WHERE is_sep=0")
    span_days = max(int((now - first) / 86400), 1) if first else 1
    dups = [
        {"url": r["url"], "title": r["title"], "seen": r["seen_count"]}
        for r in con.execute(
            """SELECT url, title, seen_count FROM bookmarks WHERE is_sep=0 AND seen_count>1
               ORDER BY seen_count DESC LIMIT 8""")
    ]

    return {**base,
            "top_folders": top_folders,
            "monthly": monthly,
            "yearly": yearly,
            "depths": depths,
            "origins": origins,
            "suffixes": suffix_top,
            "recent": {"week": w7, "month": d30, "first": fmt_date(first),
                       "avg_per_day": round(total / span_days, 1)},
            "dups": dups}


# --------------------------------------------------------------------------
# 相近网站（Top Similar Sites 免费接口，无 Key）
# --------------------------------------------------------------------------

SIMILAR_ENDPOINT = "https://www.topsimilarsites.com/api/v1/similar/{}?limit={}"
SIMILAR_SOURCE = "https://www.topsimilarsites.com/"
SIMILAR_TTL = 6 * 3600
SIMILAR_CACHE: dict[str, tuple[float, dict]] = {}
SIMILAR_LOCK = threading.Lock()


def normalize_host(value: str) -> str:
    """把网址/域名收敛成可查询的主机名，非法输入直接报错。"""
    host = (value or "").strip().lower()
    host = re.sub(r"^https?://", "", host)
    host = host.split("/")[0].split("?")[0].split(":")[0].strip(".")
    if host.startswith("www."):
        host = host[4:]
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?", host):
        raise RuntimeError("域名格式不正确，例如 github.com")
    return host


def similar_sites(value: str, limit: int | str = 20) -> dict:
    """查询与某个站点相近的网站，带 6 小时内存缓存。"""
    host = normalize_host(value)
    try:
        limit = max(1, min(int(limit), 30))
    except (TypeError, ValueError):
        limit = 20
    now = time.time()
    with SIMILAR_LOCK:
        hit = SIMILAR_CACHE.get(host)
        if hit and now - hit[0] < SIMILAR_TTL:
            data = dict(hit[1])
            data["items"] = data["items"][:limit]
            data["cached"] = True
            return data

    url = SIMILAR_ENDPOINT.format(quote(host), limit)
    req = urllib.request.Request(
        url, headers={"User-Agent": f"bmx/{VERSION} (+local bookmark index)",
                      "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise RuntimeError(f"相近网站服务暂时不可用：{exc}") from exc
        data = {"host": host, "items": [], "note": "该站点暂未收录相近数据",
                "source": "Top Similar Sites", "source_url": SIMILAR_SOURCE,
                "cached": False}
        with SIMILAR_LOCK:
            SIMILAR_CACHE[host] = (now, data)
        return data
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"相近网站服务暂时不可用：{exc}") from exc

    items = []
    for raw in payload.get("similar") or []:
        try:
            domain = normalize_host(str(raw.get("domain") or ""))
        except RuntimeError:
            continue
        items.append({
            "domain": domain,
            "title": str(raw.get("title") or domain),
            "description": str(raw.get("description") or ""),
            "why": str(raw.get("why") or ""),
            "score": raw.get("score"),
            "url": f"https://{domain}",
        })
    data = {
        "host": host,
        "items": items[:limit],
        "source": "Top Similar Sites",
        "source_url": SIMILAR_SOURCE,
        "cached": False,
    }
    with SIMILAR_LOCK:
        SIMILAR_CACHE[host] = (now, data)
    return data


# --------------------------------------------------------------------------
# 浏览器扩展对接（/api/ext/*）
# --------------------------------------------------------------------------
#
# 扩展经 http://127.0.0.1:<port>/api/ext/* 与本机库通信，令牌落在 data/ext-token：
#   GET  /api/ext/ping      握手：校验令牌 + 版本
#   GET  /api/ext/info      配对信息（网页设置里展示，复制给扩展）
#   GET  /api/ext/summary   库概况，扩展首页显示
#   POST /api/ext/import    分批导入（浏览器 getTree 摊平后的条目）
#
# 扩展只读：只把浏览器书签收进库，不在浏览器里写书签；目录/分组的导出仍走网页端 HTML。
# 导入走现有 import_items：url_key 幂等、同名目录复用，规则与文件导入完全一致。

EXT_TOKEN_NAME = "ext-token"
EXT_STATE_NAME = "ext-state.json"


def ext_token_path() -> Path:
    return db_path().parent / EXT_TOKEN_NAME


def ext_token(reset: bool = False) -> str:
    """扩展访问令牌：首次生成 32 字节随机串，落在 data/ext-token。"""
    p = ext_token_path()
    if reset:
        try:
            p.unlink()
        except FileNotFoundError:
            pass
    try:
        tok = p.read_text(encoding="utf-8").strip()
    except OSError:
        tok = ""
    if len(tok) >= 32:
        return tok
    p.parent.mkdir(parents=True, exist_ok=True)
    tok = secrets.token_urlsafe(32)
    p.write_text(tok + "\n", encoding="utf-8")
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass
    return tok


def _ext_state_read() -> dict:
    try:
        data = json.loads((db_path().parent / EXT_STATE_NAME).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _ext_state_write(**patch) -> dict:
    st = _ext_state_read()
    st.update(patch)
    try:
        p = db_path().parent / EXT_STATE_NAME
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return st


def _folder_list(path: str) -> list[str]:
    """'收藏夹栏 / 工具' → ['收藏夹栏', '工具']"""
    return [seg for seg in (path or "").split(" / ") if seg.strip()]


def ext_summary(con: sqlite3.Connection) -> dict:
    db = db_path()
    state = _ext_state_read()
    return {
        "version": VERSION,
        "total": bookmarks_total(con),
        "folders": scalar(con, "SELECT COUNT(*) FROM folders"),
        "groups": scalar(con, "SELECT COUNT(*) FROM folder_groups"),
        "db_mb": round(db.stat().st_size / 1048576, 2) if db.exists() else 0,
        "last_import_at": int(state.get("last_import_at") or 0),
        "last_import_count": int(state.get("last_import_count") or 0),
        "last_browser": str(state.get("last_browser") or ""),
    }


def ext_import(con: sqlite3.Connection, payload: dict) -> dict:
    """接收扩展摊平后的书签条目；分片导入，最后一片才重建 FTS 索引。"""
    raw_items = payload.get("items")
    if not isinstance(raw_items, list):
        raise RuntimeError("items 必须是数组")
    items = []
    for it in raw_items:
        if not isinstance(it, dict):
            continue
        folder = it.get("folder") or []
        if isinstance(folder, str):
            folder = _folder_list(folder)
        path = " / ".join(str(x).strip() for x in folder if str(x).strip())
        try:
            added_at = int(it.get("added_at") or 0)
        except (TypeError, ValueError):
            added_at = 0
        if added_at > 10**12:  # 浏览器给的是毫秒，库里统一存秒
            added_at //= 1000
        items.append({
            "url": str(it.get("url") or ""),
            "title": str(it.get("title") or ""),
            "folder": path,
            "description": str(it.get("description") or ""),
            "added_at": added_at,
        })

    source = str(payload.get("source") or "浏览器扩展")
    browser = str(payload.get("browser") or "")
    last = bool(payload.get("last", True))
    st = import_items(con, items, source, label=browser, origin="ext", rebuild=last)
    st["received"] = len(items)
    if last:
        _ext_state_write(last_import_at=int(time.time()),
                         last_import_count=int(st.get("total") or 0),
                         last_browser=browser)
    return st


# --------------------------------------------------------------------------
# 本地 Web UI
# --------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "bmx/" + VERSION

    def log_message(self, fmt, *args):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send(body, "application/json; charset=utf-8", "no-store", code)

    def _cors_origin(self) -> str:
        """只放行扩展来源与本机页面，别的站点拿不到任何响应头。"""
        origin = (self.headers.get("Origin") or "").strip()
        if origin.startswith(("chrome-extension://", "moz-extension://")):
            return origin
        if re.match(r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$", origin):
            return origin
        return ""

    def _cors_headers(self) -> None:
        origin = self._cors_origin()
        if not origin:
            return
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Access-Control-Allow-Headers", "X-BMX-Token, Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Vary", "Origin")

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _ext_auth(self) -> bool:
        tok = (self.headers.get("X-BMX-Token") or "").strip()
        want = ext_token()
        if not tok or not hmac.compare_digest(tok, want):
            self._json({"error": "扩展令牌无效",
                        "hint": "在 bmx 网页「设置 → 浏览器扩展」里复制配对信息"}, 401)
            return False
        return True

    def _base_url(self) -> str:
        host = (self.headers.get("Host") or "").strip()
        if not host:
            addr = self.server.server_address
            host = f"{addr[0]}:{addr[1]}"
        return f"http://{host}"

    def _send(self, body: bytes, ctype: str, cache: str, code: int = 200):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self._cors_headers()
        self.end_headers()
        self.wfile.write(body)

    def _file(self, rel: str, cache: str) -> bool:
        """发 web/ 下的静态文件；路径穿越或不存在的返回 False，由调用方决定 404。"""
        parts = rel.split("/")
        if not rel or any(p in ("", "..") for p in parts) or "\\" in rel:
            return False
        f = APP_DIR / "web" / rel
        if not f.is_file():
            return False
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        self._send(f.read_bytes(), ctype, cache)
        return True

    def do_GET(self):
        parsed = urlsplit(self.path)
        path = parsed.path
        qs = {k: v[0] for k, v in parse_qs(parsed.query).items()}

        if path in ("/", "/index.html"):
            if not self._file("index.html", "no-store"):
                self.send_error(404)
            return

        if path in ("/stats", "/stats/"):
            if not self._file("stats.html", "no-store"):
                self.send_error(404)
            return

        if path.startswith("/brand/"):
            if not self._file("brand/" + path[len("/brand/"):], "public, max-age=3600"):
                self.send_error(404)
            return

        if path.startswith("/static/"):
            # 本地文件，不值得缓存：改完 CSS/JS 必须立刻生效
            if not self._file(path[len("/static/"):], "no-cache"):
                self.send_error(404)
            return

        con = connect()
        try:
            # 扩展接口：ping/info 之外都要令牌
            if path == "/api/ext/info":
                self._json({"url": self._base_url(), "token": ext_token(),
                            "version": VERSION, "name": "bmx"})
                return
            if path == "/api/ext/ping":
                if self._ext_auth():
                    self._json({"ok": True, "version": VERSION, "name": "bmx",
                                "url": self._base_url()})
                return
            if path.startswith("/api/ext/"):
                if not self._ext_auth():
                    return
                if path == "/api/ext/summary":
                    self._json(ext_summary(con))
                elif path == "/api/ext/folders":
                    self._json({"folders": list_folders(con, qs.get("prefix", ""),
                                                        2000, False, qs.get("q", ""))})
                elif path == "/api/ext/groups":
                    self._json({"groups": groups_list(con)})
                else:
                    self._json({"error": "not found"}, 404)
                return

            if path == "/api/browsers":
                self._json({"browsers": detect_browsers()})
                return
            if path == "/api/search":
                try:
                    limit = min(int(qs.get("limit", 30)), 200)
                    offset = max(int(qs.get("offset", 0)), 0)
                except ValueError:
                    limit, offset = 30, 0
                self._json(search(con, qs.get("q", ""), limit, offset,
                                  qs.get("folder", ""), qs.get("site", ""),
                                  qs.get("source", ""), int(qs.get("group") or 0)))
            elif path == "/api/folders":
                self._json({"folders": list_folders(
                    con, qs.get("prefix", ""),
                    int(qs.get("limit", 1000)),
                    qs.get("direct") == "1",
                    qs.get("q", ""),
                    qs.get("all") == "1")})
            elif path == "/api/stats":
                self._json(stats(con))
            elif path == "/api/overview":
                self._json(overview(con))
            elif path == "/api/groups":
                self._json({"groups": groups_list(con)})
            elif path == "/api/similar":
                try:
                    self._json(similar_sites(qs.get("host") or qs.get("url") or "",
                                             qs.get("limit", 20)))
                except RuntimeError as exc:
                    self._json({"error": str(exc)}, 400)
            elif path == "/api/mcp-config":
                cfg = {
                    "type": "stdio",
                    "command": Path(sys.executable).as_posix() if sys.executable else "python",
                    "args": ["bmx.py", "mcp"],
                    "cwd": str(APP_DIR),
                }
                self._json({"config": cfg, "text": json.dumps(cfg, ensure_ascii=False, indent=2)})
            elif path == "/api/export":
                ids = [int(x) for x in qs.get("ids", "").split(",") if x.strip().isdigit()]
                body, fname = export_bookmarks(con, qs.get("folder", ""), ids or None)
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Disposition",
                                 f"attachment; filename*=UTF-8''{quote(fname)}")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif path == "/api/random":
                row = con.execute(
                    "SELECT id FROM bookmarks WHERE is_sep=0 ORDER BY RANDOM() LIMIT 1").fetchone()
                self._json(get_bookmark(con, row[0]) if row else {})
            elif path.startswith("/api/bookmark/"):
                bid = int(path.rsplit("/", 1)[-1])
                self._json(get_bookmark(con, bid) or {})
            else:
                self._json({"error": "not found"}, 404)
        except Exception as exc:  # noqa: BLE001
            self._json({"error": str(exc)}, 500)
        finally:
            con.close()

    def do_POST(self):
        parsed = urlsplit(self.path)
        path = parsed.path
        qs = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        try:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            payload = {}
            if path != "/api/import" and raw[:1] in (b"{", b"["):
                payload = json.loads(raw)
        except (ValueError, json.JSONDecodeError):
            self._json({"error": "请求体不是合法 JSON"}, 400)
            return

        con = connect()
        try:
            if path.startswith("/api/ext/"):
                if not self._ext_auth():
                    return
                with IMPORT_LOCK:
                    if path == "/api/ext/import":
                        self._json(ext_import(con, payload))
                    else:
                        self._json({"error": "not found"}, 404)
                return

            with IMPORT_LOCK:
                if path == "/api/import-path":
                    p = Path(str(payload.get("path") or "")).expanduser()
                    if not p.exists():
                        raise RuntimeError(f"路径不存在：{p}")
                    self._json(import_any(con, p))
                elif path == "/api/import-browser":
                    self._json(import_browser(con, str(payload.get("which") or "all")))
                elif path == "/api/folder-create":
                    pathval = " / ".join(p.strip() for p in str(payload.get("path") or "").split(" / ") if p.strip())
                    if not pathval:
                        raise RuntimeError("目录名不能为空")
                    fid = ensure_folder(con, pathval)
                    invalidate_count()
                    self._json({"id": fid, "path": pathval})
                elif path == "/api/folder-op":
                    self._json(folder_op(con, str(payload.get("op") or ""),
                                         str(payload.get("path") or ""),
                                         str(payload.get("target") or ""),
                                         str(payload.get("name") or "")))
                elif path == "/api/bookmark-update":
                    self._json(update_bookmark(con, int(payload.get("id") or 0), payload))
                elif path == "/api/batch":
                    self._json(batch_update(con, payload.get("ids") or [],
                                            str(payload.get("op") or ""),
                                            str(payload.get("folder") or "")))
                elif path == "/api/group-save":
                    self._json(group_save(con, payload.get("id"),
                                          str(payload.get("name") or ""),
                                          str(payload.get("note") or "")))
                elif path == "/api/group-delete":
                    self._json(group_delete(con, int(payload.get("id") or 0)))
                elif path == "/api/group-folders":
                    self._json(group_folders(con, int(payload.get("id") or 0),
                                             str(payload.get("op") or "add"),
                                             payload.get("paths") or []))
                elif path == "/api/group-export":
                    gid = int(payload.get("id") or payload.get("group") or 0) if isinstance(payload, dict) else 0
                    body, fname = export_group(con, gid)
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Disposition",
                                     f"attachment; filename*=UTF-8''{quote(fname)}")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                elif path == "/api/import":
                    name = Path(unquote(qs.get("name") or "upload.bin")).name or "upload.bin"
                    tmpdir = Path(tempfile.mkdtemp(prefix="bmx-up-"))
                    try:
                        f = tmpdir / name
                        f.write_bytes(raw)
                        self._json(import_any(con, f, Path(name).stem))
                    finally:
                        shutil.rmtree(tmpdir, ignore_errors=True)
                else:
                    self._json({"error": "not found"}, 404)
        except Exception as exc:  # noqa: BLE001
            self._json({"error": str(exc)}, 400)
        finally:
            con.close()


def serve(port: int = 18765, open_browser: bool = False, host: str = "127.0.0.1"):
    # 端口已被占用时直接退出：Windows 下两进程能同时 bind，会导致状态互相打架
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.4)
        if probe.connect_ex((host, port)) == 0:
            print(f"端口 {port} 上已经有一个 bmx 在运行，先关掉它再启动：{host}:{port}")
            return
    con = connect()
    try:
        bookmarks_total(con)
    finally:
        con.close()
    srv = ThreadingHTTPServer((host, port), Handler)
    url = f"http://{host}:{port}/"
    print(f"bmx 已启动：{url}    （Ctrl+C 退出）")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
        srv.server_close()


# --------------------------------------------------------------------------
# MCP server（stdio，JSON-RPC 2.0，按行分隔）
# --------------------------------------------------------------------------

TOOLS = [
    {
        "name": "search_bookmarks",
        "description": "搜索本地书签库（中英文均可）。多个关键词默认 AND；写 OR 表示任一命中（如「红队 OR 蓝队」）。返回 id/标题/网址/目录/日期。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "关键词，例如「红队 工具」「kali linux」；可带 folder:xxx 或 site:github.com"},
                "limit": {"type": "integer", "description": "返回条数，默认 20，最大 100"},
                "folder": {"type": "string", "description": "限定目录前缀，例如「收藏夹栏 / 无知资源书签」"},
                "site": {"type": "string", "description": "限定域名，例如 github.com"},
                "source": {"type": "string", "description": "限定来源文件，例如「20261101无知资源书签」"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_bookmark",
        "description": "按 id 或完整 URL 取一条书签的详情（含所属目录、描述、添加日期）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "integer"},
                "url": {"type": "string"},
            },
        },
    },
    {
        "name": "update_bookmark",
        "description": "修改一条书签：标题 / 网址 / 描述 / 目录归属，只传需要改的字段即可。改目录会覆盖原有归属（传空数组即取消归档）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "integer", "description": "书签 id，来自 search_bookmarks"},
                "title": {"type": "string", "description": "新标题"},
                "url": {"type": "string", "description": "新网址，需 http:// 或 https:// 开头"},
                "description": {"type": "string", "description": "新描述 / 备注，传空字符串即清空"},
                "folders": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "新的目录路径列表，如 [\"收藏夹栏 / 工具\"]；不传则保持原目录",
                },
            },
            "required": ["id"],
        },
    },
    {
        "name": "list_folders",
        "description": "列出书签目录及每层条目数，用于了解整套书签的分类结构。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prefix": {"type": "string", "description": "只看某个目录前缀下的子目录"},
                "limit": {"type": "integer", "description": "默认 200"},
            },
        },
    },
    {
        "name": "bookmark_stats",
        "description": "书签库概览：总量、域名数、目录数、来源文件、热门站点。",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def _mcp_text(obj) -> dict:
    return {"content": [{"type": "text", "text": json.dumps(obj, ensure_ascii=False, indent=1)}],
            "isError": False}


def handle_request(msg: dict, con: sqlite3.Connection) -> dict | None:
    mid = msg.get("id")
    method = msg.get("method", "")
    params = msg.get("params") or {}

    if method == "initialize":
        return {
            "jsonrpc": "2.0", "id": mid,
            "result": {
                "protocolVersion": params.get("protocolVersion") or "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "bmx", "version": VERSION},
            },
        }
    if method.startswith("notifications/"):
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        try:
            if name == "search_bookmarks":
                limit = min(int(args.get("limit", 20)), 100)
                res = search(con, args.get("query", ""), limit, 0,
                             args.get("folder", ""), args.get("site", ""),
                             args.get("source", ""))
                res["items"] = res["items"][:limit]
                return {"jsonrpc": "2.0", "id": mid, "result": _mcp_text(res)}
            if name == "get_bookmark":
                res = get_bookmark(con, args.get("id"), args.get("url", ""))
                return {"jsonrpc": "2.0", "id": mid, "result": _mcp_text(res or {"error": "not found"})}
            if name == "update_bookmark":
                if args.get("id") is None:
                    raise RuntimeError("缺少书签 id")
                res = update_bookmark(con, int(args["id"]), args)
                return {"jsonrpc": "2.0", "id": mid, "result": _mcp_text(res)}
            if name == "list_folders":
                res = list_folders(con, args.get("prefix", ""), int(args.get("limit", 200)))
                return {"jsonrpc": "2.0", "id": mid, "result": _mcp_text({"folders": res})}
            if name == "bookmark_stats":
                return {"jsonrpc": "2.0", "id": mid, "result": _mcp_text(stats(con))}
            return {"jsonrpc": "2.0", "id": mid,
                    "error": {"code": -32601, "message": f"unknown tool: {name}"}}
        except Exception as exc:  # noqa: BLE001
            return {"jsonrpc": "2.0", "id": mid,
                    "result": {"content": [{"type": "text", "text": f"error: {exc}"}], "isError": True}}
    if method == "resources/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"resources": []}}
    if method == "prompts/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"prompts": []}}
    return {"jsonrpc": "2.0", "id": mid,
            "error": {"code": -32601, "message": f"method not found: {method}"}}


def mcp_main():
    # MCP 客户端走 UTF-8 管道；中文 Windows 上 stdin 默认按本地编码（cp936）解码，
    # 会产生孤立代理字符，导致带中文参数的调用报 surrogates not allowed。
    try:
        sys.stdin.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    con = connect()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        resp = handle_request(msg, con)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    con.close()


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def print_rows(res: dict, show_folder: bool = True):
    items = res["items"]
    head = f"共 {res['total']} 条，显示 {len(items)} 条（{res['took_ms']} ms，{'FTS' if res['used_fts'] else 'LIKE'}）"
    print(head)
    print()
    for it in items:
        folder = it["folder"]
        if show_folder and folder and disp_width(folder) > 40:
            parts = folder.split(" / ")
            folder = " / ".join(parts[-2:])
        print(f"{it['id']:>7}  {pad(it['title'], 46)} {pad(it['host'], 24)} {folder}")
        print(f"{'':>9}  {it['url'][:120]}")


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except AttributeError:
        pass

    ap = argparse.ArgumentParser(
        prog="bmx", description="十万级书签的本地检索工具（SQLite FTS5 + Web UI + MCP）")
    ap.add_argument("--db", type=Path, default=None, help="数据库路径（默认 ./data/bmx.db）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_imp = sub.add_parser("import", help="批量导入书签文件（HTML / JSON / ZIP）")
    p_imp.add_argument("files", nargs="*", type=Path, help="书签文件路径，可多个")
    p_imp.add_argument("--source", default="", help="覆盖来源名（默认用文件名）")
    p_imp.add_argument("--browser", default="",
                       help="从本机浏览器只读导入：all / edge / chrome / brave / vivaldi / firefox")


    p_s = sub.add_parser("search", help="搜索书签")
    p_s.add_argument("query", nargs="*", default=[])
    p_s.add_argument("-n", "--limit", type=int, default=20)
    p_s.add_argument("--folder", default="")
    p_s.add_argument("--site", default="")
    p_s.add_argument("--source", default="")
    p_s.add_argument("--json", action="store_true")

    p_f = sub.add_parser("folders", help="查看目录结构")
    p_f.add_argument("prefix", nargs="?", default="")
    p_f.add_argument("-n", "--limit", type=int, default=60)

    sub.add_parser("stats", help="书签库概览")

    p_fix = sub.add_parser("folders-fix", help="重建目录树：合并重复目录、补齐父级、修正层级")
    p_fix.add_argument("--dry-run", action="store_true", help="只看统计，不落库")

    p_exp = sub.add_parser("export", help="把整个库或某个目录导出为书签 HTML")
    p_exp.add_argument("folder", nargs="?", default="", help="目录路径前缀，留空导出全部")
    p_exp.add_argument("-g", "--group", default="", help="按分组名导出（优先于 folder）")
    p_exp.add_argument("-o", "--out", type=Path, default=None)

    sub.add_parser("groups", help="查看目录分组")

    p_d1 = sub.add_parser("d1-dump", help="导出为 Cloudflare D1 的 SQL（部署用）")
    p_d1.add_argument("-o", "--out", type=Path,
                      default=APP_DIR / "cf" / "seed.sql")
    p_d1.add_argument("--reset", action="store_true", help="先清空远端表")
    p_d1.add_argument("--limit", type=int, default=0, help="只导出前 N 条（联调用）")
    p_d1.add_argument("--public-roots", default="收藏夹栏,其他收藏夹",
                      help="设为公共的根目录名，逗号分隔；留空则全部私有")
    p_serve = sub.add_parser("serve", help="启动本地网页 UI")
    p_serve.add_argument("-p", "--port", type=int, default=18765)
    p_serve.add_argument("--open", action="store_true", help="启动后自动打开浏览器")
    p_serve.add_argument("--host", default="127.0.0.1")

    sub.add_parser("mcp", help="以 MCP server 方式运行（stdio）")

    p_tok = sub.add_parser("token", help="查看浏览器扩展的配对令牌")
    p_tok.add_argument("--reset", action="store_true", help="重置令牌（已配对的扩展需重新填写）")

    p_open = sub.add_parser("open", help="在浏览器打开某条书签")
    p_open.add_argument("id", type=int)

    args = ap.parse_args()
    if args.db:
        os.environ["BMX_DB"] = str(args.db)

    if args.cmd == "import":
        total_t0 = time.time()
        if args.browser:
            con = connect()
            try:
                st = import_browser(con, args.browser)
            finally:
                con.close()
            print(f"从本机浏览器导入：新增 {st['added']} 条，重复合并 {st['updated']}，"
                  f"跳过 {st['skipped']}，耗时 {st['seconds']}s，库内共 {st['total']} 条")
        for f in args.files:
            if not f.exists():
                print(f"跳过（不存在）：{f}")
                continue
            print(f"导入 {f.name} …")
            con = connect()
            try:
                st = import_any(con, f, args.source or None)
            finally:
                con.close()
            print(f"  +{st['added']} 条，重复合并 {st['updated']}，跳过 {st['skipped']}，"
                  f"耗时 {st['seconds']}s，库内共 {st['total']} 条")
        print(f"\n总计 {time.time() - total_t0:.1f}s -> {db_path()}")

    elif args.cmd == "search":
        con = connect()
        res = search(con, " ".join(args.query), args.limit, 0, args.folder, args.site, args.source)
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=1))
        else:
            print_rows(res)
        con.close()

    elif args.cmd == "folders":
        con = connect()
        rows = list_folders(con, args.prefix, 100000)
        shown = 0
        base_depth = args.prefix.count(" / ") + 1 if args.prefix else 0
        for r in rows:
            if args.prefix and r["path"] == args.prefix:
                continue
            if args.prefix and not r["path"].startswith(args.prefix + " / "):
                continue
            rel_depth = r["depth"] - base_depth
            if rel_depth < 0:
                continue
            print(f"{r['count']:>6}  {'  ' * rel_depth}{r['path'].split(' / ')[-1]}")
            shown += 1
            if shown >= args.limit:
                break
        print(f"\n目录 {len(rows)} 个（已显示 {shown}）")
        con.close()

    elif args.cmd == "folders-fix":
        con = connect()
        st = repair_folders(con, args.dry_run)
        con.close()
        print(("【预览】" if args.dry_run else "【已修复】") +
              f"目录 {st['folders_before']:,} → {st['folders_after']:,}，"
              f"合并 {st['merged']:,}，改名 {st['renamed']:,}，补父级 {st['filled']:,}，"
              f"清理空目录 {st['pruned']:,}，链接 {st['links_before']:,} → {st['links_after']:,}")

    elif args.cmd == "stats":
        con = connect()
        st = stats(con)
        print(f"书签：{st['bookmarks']:,}    域名：{st['hosts']:,}    目录：{st['folders']:,}    "
              f"重复合并：{st['merged_duplicates']:,}")
        print(f"数据库：{st['db_mb']} MB  {st['db_path']}")
        print("\n热门站点：")
        for h in st["top_hosts"][:12]:
            print(f"  {h['count']:>6}  {h['host']}")
        print("\n来源文件：")
        for s in st["sources"][:10]:
            print(f"  {s['count']:>6}  {s['source'] or '(未知)'}")
        con.close()

    elif args.cmd == "export":
        con = connect()
        try:
            if args.group:
                gid = next((g["id"] for g in groups_list(con)
                            if g["name"] == args.group), 0)
                if not gid:
                    raise SystemExit(f"没有这个分组：{args.group}")
                body, fname = export_group(con, gid)
            else:
                body, fname = export_bookmarks(con, args.folder)
        finally:
            con.close()
        out = args.out or (Path.cwd() / fname)
        out.write_bytes(body)
        print(f"已导出 {out}  ({len(body)/1048576:.1f} MB)")

    elif args.cmd == "d1-dump":
        con = connect()
        try:
            roots = tuple(x.strip() for x in args.public_roots.split(",") if x.strip())
            st = d1_dump(con, args.out, args.reset, args.limit, roots)
        finally:
            con.close()
        print(f"已导出 {args.out}  ({st['bytes']/1048576:.1f} MB)"
              f" · 目录 {st['folders']:,} · 书签 {st['bookmarks']:,}"
              f" · 归属 {st['relations']:,} · 分组 {st['groups']}")

    elif args.cmd == "groups":
        con = connect()
        try:
            for g in groups_list(con):
                print(f"{g['id']:>3}  {g['name']:<12} {g['count']:>6} 条  "
                      f"{g['folder_count']} 个目录  {g['note']}")
        finally:
            con.close()

    elif args.cmd == "token":
        print(f"扩展令牌  {ext_token(args.reset)}")
        print(f"令牌文件  {ext_token_path()}")
        print("在扩展的选项页里填写 http://127.0.0.1:18765 和上面这个令牌。")

    elif args.cmd == "serve":
        serve(args.port, args.open, args.host)

    elif args.cmd == "mcp":
        mcp_main()

    elif args.cmd == "open":
        con = connect()
        b = get_bookmark(con, args.id)
        if b:
            webbrowser.open(b["url"])
            print(b["url"])
        else:
            print("没有这条书签")
        con.close()


if __name__ == "__main__":
    main()
