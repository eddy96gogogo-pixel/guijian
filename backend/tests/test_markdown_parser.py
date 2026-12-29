from app.markdown.parser import parse_markdown, split_chunks


def test_parse_frontmatter_title_tags_links():
    text = (
        "---\n"
        "title: 发布复盘\n"
        "tags: [上线, 复盘]\n"
        "date: 2026-11-28\n"
        "---\n"
        "\n"
        "# 发布复盘\n\n"
        "遗留问题见 [[支付回调]] 和 [[上线检查单|检查单]]。\n"
        "另外 #风险 要跟进。\n"
        "## 改进项\n\n"
        "下次提前冻结文案排期。\n"
    )
    note = parse_markdown(text, fallback_title="note")

    assert note.title == "发布复盘"
    assert note.tags == ["上线", "复盘", "风险"]
    assert note.links == ["支付回调", "上线检查单"]
    assert note.created_at == "2026-11-28"
    assert [c.heading for c in note.chunks] == [None, "改进项"]


def test_title_falls_back_to_filename():
    note = parse_markdown("正文没有标题", fallback_title="我的笔记")
    assert note.title == "我的笔记"


def test_title_from_first_h1():
    note = parse_markdown("# 深度工作\n\n## 小节\n内容")
    assert note.title == "深度工作"
    assert [c.heading for c in note.chunks] == [None, "小节"]


def test_invalid_yaml_is_treated_as_body():
    text = "---\n: bad: yaml: [\n---\n正文"
    note = parse_markdown(text, fallback_title="x")
    assert note.frontmatter == {}
    assert "正文" in note.body


def test_split_chunks_without_headings():
    chunks = split_chunks("只有一段正文，没有小节。")
    assert len(chunks) == 1
    assert chunks[0].heading is None
    assert chunks[0].text == "只有一段正文，没有小节。"
    assert chunks[0].char_start == 0
    assert chunks[0].char_end == len("只有一段正文，没有小节。")
