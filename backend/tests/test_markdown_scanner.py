from app.markdown.scanner import iter_markdown_files, read_text


def test_iter_markdown_files_filters(tmp_path):
    (tmp_path / "a.md").write_text("# A", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.markdown").write_text("# B", encoding="utf-8")
    (tmp_path / "sub" / "c.txt").write_text("no", encoding="utf-8")
    (tmp_path / ".obsidian").mkdir()
    (tmp_path / ".obsidian" / "x.md").write_text("no", encoding="utf-8")
    (tmp_path / ".hidden.md").write_text("no", encoding="utf-8")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "README.md").write_text("no", encoding="utf-8")

    rels = [p.relative_to(tmp_path).as_posix() for p in iter_markdown_files(tmp_path)]

    assert rels == ["a.md", "sub/b.markdown"]


def test_read_text_utf8_and_gbk(tmp_path):
    utf8 = tmp_path / "u.md"
    utf8.write_text("中文内容", encoding="utf-8")
    gbk = tmp_path / "g.md"
    gbk.write_bytes("中文内容".encode("gb18030"))

    assert read_text(utf8) == "中文内容"
    assert read_text(gbk) == "中文内容"
