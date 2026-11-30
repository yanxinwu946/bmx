import bmx


def test_tokenize_mixes_cjk_bigrams_and_ascii_words():
    toks = bmx.tokenize("Kali Linux 渗透测试")
    assert "kali" in toks and "linux" in toks
    assert "渗透" in toks and "测试" in toks


def test_url_key_ignores_scheme_host_case_and_trailing_slash():
    assert bmx.url_key("HTTPS://Example.COM/path/") == bmx.url_key("https://example.com/path")
    assert bmx.url_key("https://example.com") == bmx.url_key("http://example.com/")


def test_separator_rows_are_recognised():
    assert bmx.looks_like_separator("━━━━", "")
    assert bmx.looks_like_separator("小标题", "https://separator.site/x")
    assert not bmx.looks_like_separator("真实标题", "https://example.com")


def test_canon_folder_path_folds_root_alias_and_repeated_segments():
    assert bmx.canon_folder_path("书签栏 / 机场") == "收藏夹栏 / 机场"
    assert bmx.canon_folder_path("收藏夹栏 / 收藏夹栏 / 机场") == "收藏夹栏 / 机场"
    assert bmx.canon_folder_path("  ") == ""


def test_folder_key_is_case_and_width_insensitive():
    assert bmx.folder_key("ＡＩ") == bmx.folder_key("ai")


def test_fmt_date_renders_local_day():
    assert bmx.fmt_date(0) == ""
    assert bmx.fmt_date(1700000002)  # 非空字符串即可，具体时区随机器
