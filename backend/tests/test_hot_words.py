from app import db, hot_words


def _conn(tmp_path):
    conn = db.connect(tmp_path / "h.db")
    db.run_migrations(conn)
    return conn


def test_add_list_remove_hot_words(tmp_path):
    conn = _conn(tmp_path)
    assert hot_words.add_hot_word(conn, "支付回调") is True
    assert hot_words.add_hot_word(conn, "支付回调") is False
    assert hot_words.add_hot_word(conn, "  ") is False
    assert hot_words.list_hot_words(conn) == ["支付回调"]
    assert hot_words.remove_hot_word(conn, "支付回调") is True
    assert hot_words.list_hot_words(conn) == []


def test_build_prompt_joins_words(tmp_path):
    conn = _conn(tmp_path)
    hot_words.add_hot_word(conn, "拾语")
    hot_words.add_hot_word(conn, "灰度名单")
    assert hot_words.build_prompt(conn) == "拾语 灰度名单"
