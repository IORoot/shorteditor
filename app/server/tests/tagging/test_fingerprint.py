from collector_server.tagging.fingerprint import SAMPLE_BYTES, fingerprint


def write(path, data: bytes):
    path.write_bytes(data)
    return str(path)


def test_the_same_contents_give_the_same_fingerprint_whatever_the_name_or_folder(tmp_path):
    (tmp_path / "sub").mkdir()
    a = write(tmp_path / "a.mp4", b"hello" * 1000)
    b = write(tmp_path / "sub" / "renamed.mp4", b"hello" * 1000)
    assert fingerprint(a) == fingerprint(b)


def test_a_normal_file_starts_with_its_size(tmp_path):
    big = write(tmp_path / "big.mp4", b"x" * (SAMPLE_BYTES * 3))
    assert fingerprint(big).startswith(f"{SAMPLE_BYTES * 3}-")


def test_a_tiny_file_has_a_fingerprint(tmp_path):
    assert fingerprint(write(tmp_path / "t.jpg", b"a")) != fingerprint(write(tmp_path / "u.jpg", b"b"))


def test_an_empty_file_has_a_fingerprint(tmp_path):
    assert fingerprint(write(tmp_path / "e.jpg", b"")).startswith("0-")


def test_files_of_equal_size_with_different_contents_differ(tmp_path):
    a = write(tmp_path / "a.mp4", b"a" * 500)
    b = write(tmp_path / "b.mp4", b"b" * 500)
    assert fingerprint(a) != fingerprint(b)


def test_a_difference_at_the_start_or_end_of_a_big_file_changes_it(tmp_path):
    body = b"m" * (SAMPLE_BYTES * 4)
    plain = fingerprint(write(tmp_path / "p.mp4", body))
    assert fingerprint(write(tmp_path / "s.mp4", b"S" + body[1:])) != plain
    assert fingerprint(write(tmp_path / "e.mp4", body[:-1] + b"E")) != plain


def test_a_file_just_over_the_sample_size_is_fully_covered(tmp_path):
    body = b"m" * (SAMPLE_BYTES + 10)
    assert fingerprint(write(tmp_path / "a.mp4", body)) != fingerprint(write(tmp_path / "b.mp4", body[:-1] + b"E"))


def test_a_big_file_is_not_read_whole(tmp_path, monkeypatch):
    path = tmp_path / "huge.mp4"
    with open(path, "wb") as handle:
        handle.truncate(SAMPLE_BYTES * 1000)  # a sparse file
    reads: list[int] = []
    real_open = open

    class Spy:
        def __init__(self, handle):
            self._handle = handle

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self._handle.close()

        def read(self, n=-1):
            data = self._handle.read(n)
            reads.append(len(data))
            return data

        def seek(self, *args):
            return self._handle.seek(*args)

    monkeypatch.setattr("builtins.open", lambda *a, **k: Spy(real_open(*a, **k)))
    fingerprint(str(path))
    assert sum(reads) <= SAMPLE_BYTES * 2
