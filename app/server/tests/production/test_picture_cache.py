import os

from collector_server.production.picture_cache import STILL, PictureCache, PictureSpec


def _writes(size: int):
    def make(target: str) -> bool:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as file:
            file.write(b"\xff\xd8" + b"x" * (size - 2))
        return True

    return make


def _picture(cache, clip, make, *, source="readable"):
    return cache.picture(path=str(clip), spec=PictureSpec(STILL, "1.000"), source=str(clip) if source == "readable" else None, make=make)


def test_the_same_clip_gives_the_same_picture_and_a_changed_clip_gives_a_new_one(tmp_path):
    clip = tmp_path / "a.mp4"
    clip.write_bytes(b"0123")
    cache = PictureCache(str(tmp_path / "cache"))
    first = _picture(cache, clip, _writes(100))
    assert _picture(cache, clip, _writes(100)) == first
    clip.write_bytes(b"0123456789")  # a different size and modified time
    assert _picture(cache, clip, _writes(100)) != first


def test_the_picture_lives_in_the_cache_folder_and_not_next_to_the_clip(tmp_path):
    clip = tmp_path / "day" / "a.mp4"
    clip.parent.mkdir()
    clip.write_bytes(b"0123")
    cache = PictureCache(str(tmp_path / "cache"))
    path = _picture(cache, clip, _writes(100))
    assert os.path.dirname(path) == str(tmp_path / "cache")


def test_an_unreadable_clip_gets_the_cached_picture_for_its_path_or_nothing(tmp_path):
    clip = tmp_path / "a.mp4"
    clip.write_bytes(b"0123")
    cache = PictureCache(str(tmp_path / "cache"))
    made = _picture(cache, clip, _writes(100))
    clip.unlink()
    assert _picture(cache, clip, _writes(100), source="gone") == made
    assert _picture(cache, tmp_path / "other.mp4", _writes(100), source="gone") is None


def test_the_cache_is_trimmed_by_age_to_stay_under_its_limit(tmp_path):
    cache = PictureCache(str(tmp_path / "cache"), limit_bytes=2500)
    newest = None
    for index in range(4):
        clip = tmp_path / f"clip-{index}.mp4"
        clip.write_bytes(b"0123")
        newest = _picture(cache, clip, _writes(1000))
    files = [os.path.join(str(tmp_path / "cache"), name) for name in os.listdir(tmp_path / "cache")]
    assert sum(os.path.getsize(path) for path in files) <= 2500
    assert os.path.isfile(newest)
