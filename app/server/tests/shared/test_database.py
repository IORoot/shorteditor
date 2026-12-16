from collector_server.shared.database import Database


def test_executemany_inserts_all_rows_in_one_call(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    db.execute("CREATE TABLE t (n INTEGER)")
    db.executemany("INSERT INTO t (n) VALUES (?)", [(1,), (2,), (3,)])
    assert [r["n"] for r in db.query("SELECT n FROM t ORDER BY n")] == [1, 2, 3]
    db.close()


def test_a_transaction_inside_a_transaction_is_refused_and_the_outer_one_keeps_every_write(tmp_path):
    import pytest

    db = Database(str(tmp_path / "t.db"))
    db.execute("CREATE TABLE t (n INTEGER)")
    with pytest.raises(ValueError):
        with db.transaction():
            db.execute("INSERT INTO t (n) VALUES (1)")
            with pytest.raises(RuntimeError, match="nested"):
                with db.transaction():
                    pass
            db.execute("INSERT INTO t (n) VALUES (2)")  # still inside the outer transaction, not autocommitted
            raise ValueError("the outer block fails")
    assert db.query("SELECT n FROM t") == []
    db.close()
