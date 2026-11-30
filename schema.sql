PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;

CREATE TABLE IF NOT EXISTS bookmarks (
    id          INTEGER PRIMARY KEY,
    url         TEXT NOT NULL,
    url_key     TEXT NOT NULL UNIQUE,
    title       TEXT NOT NULL DEFAULT '',
    host        TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    added_at    INTEGER NOT NULL DEFAULT 0,
    source      TEXT NOT NULL DEFAULT '',
    is_sep      INTEGER NOT NULL DEFAULT 0,
    seen_count  INTEGER NOT NULL DEFAULT 1,
    title_tok   TEXT NOT NULL DEFAULT '',
    tok         TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_bookmarks_host  ON bookmarks(host);
CREATE INDEX IF NOT EXISTS idx_bookmarks_added ON bookmarks(added_at);
CREATE INDEX IF NOT EXISTS idx_bookmarks_recent ON bookmarks(added_at DESC, id DESC);
-- stats 的 COUNT(DISTINCT host) / GROUP BY host 走覆盖索引，避免全表扫
CREATE INDEX IF NOT EXISTS idx_bookmarks_host_nosep ON bookmarks(is_sep, host);
CREATE INDEX IF NOT EXISTS idx_bookmarks_source_nosep ON bookmarks(is_sep, source);

CREATE TABLE IF NOT EXISTS folders (
    id     INTEGER PRIMARY KEY,
    path   TEXT NOT NULL UNIQUE,
    name   TEXT NOT NULL DEFAULT '',
    depth  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS bookmark_folders (
    bookmark_id INTEGER NOT NULL,
    folder_id   INTEGER NOT NULL,
    PRIMARY KEY (bookmark_id, folder_id)
);
CREATE INDEX IF NOT EXISTS idx_bf_folder ON bookmark_folders(folder_id);

-- 目录分组：工作 / 生活 / 学习……（一个目录可以属于多个分组）
CREATE TABLE IF NOT EXISTS folder_groups (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL UNIQUE,
    note       TEXT NOT NULL DEFAULT '',
    sort       INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS folder_group_items (
    group_id  INTEGER NOT NULL,
    folder_id INTEGER NOT NULL,
    added_at  INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (group_id, folder_id)
);
CREATE INDEX IF NOT EXISTS idx_fgi_folder ON folder_group_items(folder_id);

CREATE VIRTUAL TABLE IF NOT EXISTS bm_fts USING fts5(
    title_tok, tok,
    content='bookmarks', content_rowid='id',
    tokenize='unicode61'
);

CREATE TRIGGER IF NOT EXISTS bm_ai AFTER INSERT ON bookmarks BEGIN
    INSERT INTO bm_fts(rowid, title_tok, tok) VALUES (new.id, new.title_tok, new.tok);
END;

CREATE TRIGGER IF NOT EXISTS bm_ad AFTER DELETE ON bookmarks BEGIN
    INSERT INTO bm_fts(bm_fts, rowid, title_tok, tok)
    VALUES ('delete', old.id, old.title_tok, old.tok);
END;

CREATE TRIGGER IF NOT EXISTS bm_au AFTER UPDATE OF title_tok, tok ON bookmarks BEGIN
    INSERT INTO bm_fts(bm_fts, rowid, title_tok, tok)
    VALUES ('delete', old.id, old.title_tok, old.tok);
    INSERT INTO bm_fts(rowid, title_tok, tok) VALUES (new.id, new.title_tok, new.tok);
END;
