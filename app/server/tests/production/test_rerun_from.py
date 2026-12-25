from collector_server.production.picture_cache import PictureCache
import os
import shutil
from dataclasses import replace
from types import SimpleNamespace

import pytest

from collector_server.production.builtin import build_registry
from collector_server.production.catalog import StageLibrary
from collector_server.production.export_repository import ExportRepository
from collector_server.shared.ffmpeg import FfmpegRunner
from collector_server.production.pieces import Piece, PiecesData, VideoData
from collector_server.production.postiz_client import Media
from collector_server.production.registry import StageRegistry
from collector_server.production.output_paths import output_paths
from collector_server.production.path_rewrite import rewrite_stored_paths
from collector_server.production.repositories import BatchRepository, LogRepository, PassRepository, RunRepository
from collector_server.production.runner import ROLLBACK, PassRunner, archived_cuts
from collector_server.production.schema import ensure_schema
from collector_server.production.postiz_client import PostizError
from collector_server.production.service import ProductionService, StateError
from collector_server.production.stage_api import StageError, StageStep
from collector_server.production.stages import cut_versions
from collector_server.production.stages.apply_trims import ApplyTrims
from collector_server.production.stages.detect_action import DetectSettings
from collector_server.production.stages.limit_length import LimitLength
from collector_server.production.stages.postiz_export import STAGE as POSTIZ
from collector_server.shared.worker import LocalWorker
from collector_server.shared.camel_model import CamelModel
from collector_server.shared.errors import InvalidInputError
from tests.production.helpers import FakePipelines, FakeStage
from tests.production.test_postiz_export import ELSEWHERE, INSTAGRAM, INSTAGRAM_POST, PAST, YOUTUBE, YOUTUBE_POST, FakeClient

NOW = "2026-11-22T10:00:00+00:00"


class Make(FakeStage):
    def __init__(self):
        super().__init__("make", "Make", {"none": "video"}, "first")
        self.runs = 0

    def run(self, data, settings, ctx):
        self.runs += 1
        path = os.path.join(ctx.output_dir, "output.mp4")
        with open(path, "wb") as video:
            video.write(b"video")
        return VideoData(path=path, duration=1, size_bytes=5)


class Detect(FakeStage):
    """Makes clip pieces and records the cut-point version this card uses, the way Detect action does."""

    def __init__(self):
        super().__init__("detect_action", "Detect action", {"video": "pieces"})
        self.runs = 0

    def run(self, data, settings, ctx):
        self.runs += 1
        number = cut_versions.add(ctx.cache_root, "clip-a", "model", "prompt", [(0.0, 1.0)])
        cut_versions.select(ctx.cache_root, "clip-a", ctx.card_id, number)
        ctx.stage_report["clips"] = [{"clipKey": "clip-a", "version": number}]
        clip = os.path.join(ctx.input_folder, "clip-a.mp4")  # a source clip, so its piece stays readable
        open(clip, "ab").close()
        return PiecesData(items=[Piece(clip=clip, clip_duration=2.0)])


class JoinSettings(CamelModel):
    strength: int = 1


class Join(FakeStage):
    settings_model = JoinSettings

    def __init__(self):
        super().__init__("join", "Join", {"pieces": "video"})
        self.runs, self.strengths = 0, []

    def run(self, data, settings, ctx):
        self.runs += 1
        self.strengths.append(settings.strength)
        path = os.path.join(ctx.work_dir, "joined.mp4")
        with open(path, "wb") as video:
            video.write(f"joined-{self.runs}".encode())  # each run's cut has its own content, so a rollback can be told apart
        return VideoData(path=path, duration=self.runs, size_bytes=6)  # and its own length: run 1 is 1 second, run 2 is 2 seconds


class Post(FakeStage):
    export = True

    def __init__(self):
        super().__init__("post", "Post", {"video": "video"}, "last")
        self.seen, self.fail = [], True

    def run(self, data, settings, ctx):
        self.seen.append(data.nas_path or data.path)  # the real export reads the NAS copy first
        if self.fail:
            raise StageError("Postiz said no")
        return data


def _environment(db, tmp_path, stages, keys, postiz=None):
    ensure_schema(db)
    registry = StageRegistry()
    for stage in stages:
        registry.register(stage)
    batches, passes, logs = BatchRepository(db), PassRepository(db), LogRepository(db)
    runner = PassRunner(batches, passes, logs, registry, FakePipelines(), lambda: NOW)
    service = ProductionService(batches, passes, logs, StageLibrary(registry), FakePipelines(), lambda: NOW, str(tmp_path / "out"), ["local"], postiz=postiz or (lambda: None), pictures=PictureCache(str(tmp_path / "cache")))
    inbox = tmp_path / "in"
    inbox.mkdir()
    batch = batches.create("B", str(inbox), None, [StageStep(key=k) for k in keys], "any", str(tmp_path / "out"), NOW)
    card = passes.create(batch.id, NOW)
    e = SimpleNamespace(passes=passes, batches=batches, logs=logs, service=service, card=card, runner=runner, out=str(tmp_path / "out"))
    e.run = lambda: (runner.run(card.id, LocalWorker()), passes.get(card.id))[1]
    return e


@pytest.fixture
def env(db, tmp_path):
    make, post = Make(), Post()
    e = _environment(db, tmp_path, [make, post], ["make", "post"])
    e.make, e.post = make, post
    return e


@pytest.fixture
def chain(db, tmp_path):
    make, detect, join, post = Make(), Detect(), Join(), Post()
    e = _environment(db, tmp_path, [make, detect, join, post], ["make", "detect_action", "join", "post"])
    e.make, e.detect, e.join, e.post = make, detect, join, post
    return e


def reasons(env):
    return env.service.cards()[0].start_reasons


def test_a_failed_post_stage_runs_again_without_making_the_video_again(env):
    failed = env.run()
    assert failed.status == "failed" and env.make.runs == 1
    assert env.service.cards()[0].can_resume_from == [True, True]
    env.post.fail = False
    queued = env.service.rerun_from(env.card.id, 1)
    assert queued.status == "queued" and queued.resume_at == 1
    done = env.run()
    assert done.status == "approved" and done.error is None and done.resume_at is None
    assert env.make.runs == 1 and env.post.seen[0] == env.post.seen[1]
    assert [s.status for s in done.stages] == ["done", "done"]
    log = env.logs.for_pass(env.card.id, "pipeline")
    assert "Running again from Post" in log and log.count("Make started") == 1


def test_a_card_run_on_its_own_pipeline_uses_those_steps_and_the_batch_keeps_its_own(env):
    from collector_server.shared.pipeline import PipelineRef
    make_only = PipelineRef(id=2, name="Make only", enabled=True, steps=[StageStep(key="make")])
    env.runner._pipelines.pipelines[2] = make_only
    env.service._pipelines.pipelines[2] = make_only
    env.run()  # the card is made on the batch's pipeline first
    posted = len(env.post.seen)
    env.service.run_card(env.card.id, 2)
    done = env.run()
    assert done.status == "review" and done.pipeline_id == 2
    assert [step.key for step in done.steps_used] == ["make"]
    assert len(env.post.seen) == posted  # the batch pipeline's Post stage did not run for this card
    assert env.batches.get(env.card.batch_id).pipeline_id is None


def test_a_stage_whose_saved_files_are_gone_is_not_allowed_and_shows_why(env):
    env.post.fail = False
    env.run()
    os.remove(env.passes.get(env.card.id).stages[0].output.path)  # what a move leaves behind: the stored path, no file
    cards = env.service.cards()[0]
    assert cards.can_resume_from == [True, False]
    assert "Make's saved output is gone" in cards.start_reasons[1]


def test_rerun_from_refuses_a_stage_whose_saved_files_are_gone_instead_of_running_from_the_start(env):
    env.post.fail = False
    env.run()
    os.remove(env.passes.get(env.card.id).stages[0].output.path)
    with pytest.raises(StateError, match="Make's saved output is gone"):
        env.service.rerun_from(env.card.id, 1)
    assert env.passes.get(env.card.id).status == "approved" and env.make.runs == 1  # nothing was queued


def test_the_whole_card_rerun_renders_again_from_the_source_clips_when_saved_files_are_gone(env):
    env.post.fail = False
    env.run()
    os.remove(env.passes.get(env.card.id).stages[0].output.path)  # what a move leaves behind: the stored path, no file
    env.service.rerun_from(env.card.id, 0)
    done = env.run()
    assert done.status == "approved"
    assert env.make.runs == 2  # the first stage ran again from the source clips, not from the missing file
    assert [row.key for row in done.stages] == ["make", "post"]
    assert os.path.exists(done.stages[0].output.path)


def test_a_card_whose_intermediate_files_were_left_behind_reruns_into_the_batch_current_output_folder(env, db, tmp_path):
    env.post.fail = False
    env.run()
    moved = str(tmp_path / "moved-out")
    rewrite_stored_paths(db, [(env.out, moved)], batch_id=env.card.batch_id)  # what a move does to the stored paths: the files themselves are not copied
    env.batches.update(env.card.batch_id, output_root=moved)
    env.service.rerun_from(env.card.id, 0)
    done = env.run()
    assert done.status == "approved" and env.make.runs == 2
    assert done.output.path.startswith(moved + os.sep)
    assert os.path.exists(done.output.path)


def test_a_card_that_is_not_finished_cannot_run_from_a_stage(env):
    with pytest.raises(StateError, match="queued card"):
        env.service.rerun_from(env.card.id, 1)


def test_a_post_stage_run_posts_from_the_nas_copy_when_the_result_folder_is_gone(env, tmp_path):
    failed = env.run()
    assert failed.status == "failed"
    nas_copy = tmp_path / "nas-final.mp4"
    nas_copy.write_bytes(b"video")
    stages = [row.model_dump(mode="json") for row in failed.stages]
    video = stages[0]["output"]
    video["nas_path"] = str(nas_copy)  # the video was copied to the NAS before the post stage ran
    stages[0]["video"] = video
    env.passes.update(env.card.id, stages=stages)
    shutil.rmtree(os.path.dirname(video["path"]))  # a blocked worker card loses its result folder
    assert env.service.cards()[0].can_resume_from == [True, True]
    env.post.fail = False
    assert env.service.rerun_from(env.card.id, 1).status == "queued"
    done = env.run()
    assert done.status == "approved" and done.error is None
    assert env.make.runs == 1 and env.post.seen[-1] == str(nas_copy)


def test_a_card_from_before_stages_kept_their_video_uses_its_result(env):
    env.post.fail = False
    done = env.run()
    stages = [row.model_dump(mode="json") for row in done.stages]
    for row in stages:
        row["video"] = None
    env.passes.update(env.card.id, stages=stages)
    assert env.service.cards()[0].can_resume_from == [True, True]
    env.service.rerun_from(env.card.id, 1)
    assert env.run().status == "approved" and env.make.runs == 1


def test_playing_again_keeps_the_queued_record_so_the_post_iz_stage_can_replace(env):
    env.post.fail = False
    env.run()
    from collector_server.production.export_repository import ExportRepository

    exports = ExportRepository(env.passes.db, lambda: NOW)
    exports.update(exports.start(env.card.id, "abc", "caption"), status="queued", queue_id="q1")
    env.service.rerun_from(env.card.id, 1)
    assert exports.for_card(env.card.id).status == "queued"


def test_a_card_through_an_auto_export_stage_is_approved(env):
    env.post.fail = False
    assert env.run().status == "approved"


def test_a_manual_export_stage_holds_the_card_in_review_until_it_is_approved(env):
    env.post.fail = False
    env.post.holds_for_approval = staticmethod(lambda settings: True)
    held = env.run()
    assert held.status == "review" and held.output is not None and env.post.seen == []
    assert [s.key for s in held.stages] == ["make"]
    assert "Ready for approval: Post runs when you approve the card" in env.logs.for_pass(env.card.id, "pipeline")
    env.service.approve(env.card.id)
    assert env.passes.get(env.card.id).status == "queued"
    done = env.run()
    assert done.status == "approved" and len(env.post.seen) == 1 and env.make.runs == 1
    assert [s.key for s in done.stages] == ["make", "post"]


def test_a_pipeline_without_an_export_stage_still_ends_in_review(db, tmp_path):
    ensure_schema(db)
    make = Make()
    registry = StageRegistry()
    registry.register(make)
    batches, passes, logs = BatchRepository(db), PassRepository(db), LogRepository(db)
    batch = batches.create("B", str(tmp_path), None, [StageStep(key="make")], "any", str(tmp_path / "out"), NOW)
    card = passes.create(batch.id, NOW)
    PassRunner(batches, passes, logs, registry, FakePipelines(), lambda: NOW).run(card.id, LocalWorker())
    assert passes.get(card.id).status == "review"


# ---- start points: any stage, with the reasons and the changes that refuse them


def test_any_stage_can_start_a_run_and_the_first_stage_is_always_allowed(chain):
    chain.run()
    cards = chain.service.cards()[0]
    assert cards.can_resume_from == [True, True, True, True]
    assert cards.start_reasons == [None, None, None, None]
    assert cards.changed == [False, False, False, False]


def test_a_run_from_a_middle_stage_skips_the_stages_before_it_and_uses_their_output(chain):
    chain.post.fail = True
    chain.run()
    before = chain.passes.get(chain.card.id).stages[1].details
    chain.post.fail = False
    chain.service.rerun_from(chain.card.id, 2)
    done = chain.run()
    assert done.status == "approved"
    assert chain.make.runs == 1 and chain.detect.runs == 1 and chain.join.runs == 2
    assert chain.post.seen[-1] == done.stages[2].output.path
    assert [s.status for s in done.stages] == ["done", "done", "done", "done"]
    assert done.stages[1].details == before  # the stages before the start point keep their last-run details


def test_a_changed_stage_refuses_a_later_start_point_with_the_reason_shown(chain):
    chain.run()
    chain.service.save_stage_settings(chain.card.id, "join", {"strength": 2})
    cards = chain.service.cards()[0]
    assert cards.changed == [False, False, True, False]
    assert cards.can_resume_from == [True, True, True, False]
    assert "Join changed since the last run" in cards.start_reasons[3]
    with pytest.raises(StateError, match="Join changed since the last run"):
        chain.service.rerun_from(chain.card.id, 3)
    chain.service.rerun_from(chain.card.id, 2)  # the changed stage itself runs with its new settings
    chain.run()
    assert chain.join.strengths == [1, 2]


def test_saving_trims_or_choosing_a_cut_point_version_marks_its_stage_changed(chain):
    chain.run()
    root = cut_versions.store_root(chain.out)
    number = cut_versions.add(root, "clip-a", "model", "prompt", [(0.0, 2.0)])
    cut_versions.select(root, "clip-a", chain.card.id, number)
    cards = chain.service.cards()[0]
    assert cards.changed == [False, True, False, False]
    assert "Detect action changed since the last run" in cards.start_reasons[2]
    with pytest.raises(StateError, match="Detect action changed"):
        chain.service.rerun_from(chain.card.id, 3)


def test_one_run_fields_are_left_out_of_the_fingerprint(chain):
    chain.run()
    chain.passes.update(chain.card.id, overrides={"join": {"strength": 1, "resend": ["*"], "use_stored_once": True}})
    cards = chain.service.cards()[0]
    assert cards.changed == [False, False, False, False]
    assert cards.start_reasons[3] is None


def test_a_run_that_used_a_stored_version_once_does_not_read_as_changed(db, tmp_path):
    detect = Detect()
    detect.settings_model = DetectSettings
    chain = _environment(db, tmp_path, [Make(), detect, Join(), Post()], ["make", "detect_action", "join", "post"])
    chain.passes.update(chain.card.id, overrides={"detect_action": {"use_stored_once": True}})
    chain.run()
    cards = chain.service.cards()[0]
    assert cards.changed == [False, False, False, False]
    assert cards.start_reasons[2] is None


def test_changing_limit_lengths_choice_marks_it_changed(db, tmp_path):
    chain = _environment(db, tmp_path, [Make(), Detect(), LimitLength(), Join(), Post()], ["make", "detect_action", "limit_length", "join", "post"])
    chain.run()
    assert chain.service.cards()[0].changed == [False] * 5
    chain.service.save_stage_settings(chain.card.id, "limit_length", {"choice": "split"})
    cards = chain.service.cards()[0]
    assert cards.changed == [False, False, True, False, False]
    assert "Limit length changed since the last run" in cards.start_reasons[3]


def test_a_partial_run_uses_the_card_settings_merged_into_its_own_copy_of_the_stages(chain):
    chain.post.fail = True
    chain.run()
    chain.service.save_stage_settings(chain.card.id, "join", {"strength": 5})
    chain.post.fail = False
    chain.service.rerun_from(chain.card.id, 2)
    assert chain.run().status == "approved"
    assert chain.join.strengths[-1] == 5


def test_start_points_come_from_the_latest_run_only(chain):
    chain.run()
    chain.service.save_stage_settings(chain.card.id, "join", {"strength": 2})
    assert chain.service.cards()[0].can_resume_from[3] is False
    chain.service.rerun_from(chain.card.id, 2)
    chain.post.fail = False
    assert chain.run().status == "approved"
    cards = chain.service.cards()[0]
    assert cards.can_resume_from == [True, True, True, True] and cards.changed == [False, False, False, False]


def test_a_run_from_a_stage_removes_the_stage_files_from_that_stage_on(chain):
    chain.post.fail = True
    chain.run()
    join_file = chain.passes.get(chain.card.id).stages[2].output.path
    stage_files = os.path.dirname(join_file)
    stray = os.path.join(stage_files, "stage-04-old.mp4")
    open(stray, "wb").close()
    chain.post.fail = False
    chain.service.rerun_from(chain.card.id, 2)
    chain.run()
    assert not os.path.exists(stray) and os.path.isfile(join_file)


def test_saving_trims_marks_apply_my_trims_changed_with_the_real_stage(db, tmp_path):
    from collector_server.production.stages.apply_trims import ApplyTrims

    trims_chain = _environment(db, tmp_path, [Make(), Detect(), ApplyTrims(), Join(), Post()],
                               ["make", "detect_action", "apply_trims", "join", "post"])
    trims_chain.run()
    assert trims_chain.service.cards()[0].changed == [False, False, False, False, False]
    trims_chain.passes.update(trims_chain.card.id, overrides={"apply_trims": {"trims": {"clip-a.mp4": [{"start": 0, "end": 1}]}}})
    cards = trims_chain.service.cards()[0]
    assert cards.changed == [False, False, True, False, False]
    assert "Apply my trims changed since the last run" in cards.start_reasons[3]


# ---- confirm before a run that would replace the video on queued Postiz posts


@pytest.fixture
def replaceable(db, tmp_path):
    """A card whose Post-iz stage is the real export stage, approved, with a queued record of two channels."""
    from collector_server.production.export_repository import ExportRepository

    make, post = Make(), Post()
    post.key, post.fail = "postiz_export", False
    e = _environment(db, tmp_path, [make, post], ["make", "postiz_export"])
    e.make, e.post = make, post
    assert e.run().status == "approved"
    e.exports = ExportRepository(e.passes.db, lambda: NOW)
    e.exports.update(e.exports.start(e.card.id, "abc", "caption"), status="queued", queue_id="q1",
                     post_ids=[{"id": "p1", "integration": "c1"}, {"id": "p2", "integration": "c2"}])
    return e


@pytest.fixture
def listing(db, tmp_path):
    """A card approved with a queued record in Postiz group g1, and a Postiz client that lists the group's posts."""
    from collector_server.production.export_repository import ExportRepository

    make, post = Make(), Post()
    post.key, post.fail = "postiz_export", False
    client = FakeClient()
    e = _environment(db, tmp_path, [make, post], ["make", "postiz_export"], postiz=lambda: client)
    e.make, e.post, e.client = make, post, client
    assert e.run().status == "approved"
    e.exports = ExportRepository(e.passes.db, lambda: NOW)
    e.exports.update(e.exports.start(e.card.id, "abc", "caption"), status="queued", queue_id="q1", group_id="g1", media_id="m1",
                     post_ids=[{"id": "p1", "integration": "c1"}, {"id": "p2", "integration": "c2"}])
    return e


def test_a_run_that_would_replace_a_queued_post_is_refused_without_confirm_and_names_the_channels(listing):
    with pytest.raises(StateError, match="replaces the video on London Parkour and Studio queued in Postiz"):
        listing.service.rerun_from(listing.card.id, 1)
    assert listing.passes.get(listing.card.id).status == "approved"
    assert listing.service.rerun_from(listing.card.id, 1, confirm=True).status == "queued"


def test_the_confirm_lists_only_the_channels_whose_waiting_posts_are_on_the_original_video(listing):
    listing.client.posts = [INSTAGRAM_POST, replace(YOUTUBE_POST, image=[ELSEWHERE])]  # the YouTube post was moved to another video
    with pytest.raises(StateError, match="replaces the video on London Parkour queued in Postiz") as refused:
        listing.service.rerun_from(listing.card.id, 1)
    assert "Studio" not in str(refused.value)


@pytest.mark.parametrize("post", [replace(YOUTUBE_POST, state="PUBLISHED"), replace(YOUTUBE_POST, publish_date=PAST)])
def test_a_published_or_past_time_post_on_the_original_video_blocks_the_repost_naming_the_channel_and_changes_nothing(listing, post):
    listing.client.posts = [INSTAGRAM_POST, post]
    for confirm in (False, True):
        with pytest.raises(StateError, match="Studio") as refused:
            listing.service.rerun_from(listing.card.id, 1, confirm=confirm)
        assert "London Parkour" not in str(refused.value)
    assert listing.passes.get(listing.card.id).status == "approved"
    assert "replace_media" not in listing.client.names and "upload" not in listing.client.names


def test_no_post_on_the_original_video_needs_no_confirm(listing):
    listing.client.posts = [replace(INSTAGRAM_POST, image=[ELSEWHERE]), replace(YOUTUBE_POST, image=[ELSEWHERE])]
    assert listing.service.rerun_from(listing.card.id, 1).status == "queued"


def test_a_failed_postiz_read_says_the_channels_could_not_be_checked_and_changes_nothing(listing):
    listing.client.group_error = PostizError("Postiz is not answering")
    with pytest.raises(StateError, match="Postiz could not be checked, so the channels are not listed") as refused:
        listing.service.rerun_from(listing.card.id, 1)
    assert "replaces the video on" in str(refused.value)
    assert listing.passes.get(listing.card.id).status == "approved"


def test_a_run_that_stops_in_review_before_post_iz_needs_no_confirm(replaceable):
    replaceable.post.holds_for_approval = staticmethod(lambda settings: True)
    assert replaceable.service.rerun_from(replaceable.card.id, 0).status == "queued"


def test_manual_approval_holds_the_replace_until_approved_and_approving_needs_confirm(listing):
    listing.post.holds_for_approval = staticmethod(lambda settings: True)
    listing.service.rerun_from(listing.card.id, 0)
    seen = len(listing.post.seen)
    held = listing.run()
    assert held.status == "review" and len(listing.post.seen) == seen
    with pytest.raises(StateError, match="replaces the video on London Parkour and Studio queued in Postiz"):
        listing.service.approve(listing.card.id)
    listing.service.approve(listing.card.id, confirm=True)
    assert listing.run().status == "approved" and len(listing.post.seen) == seen + 1


def test_a_run_from_before_a_manual_post_iz_stops_in_review_and_does_not_replace(db, tmp_path):
    from collector_server.production.export_repository import ExportRepository

    make, detect, join, post = Make(), Detect(), Join(), Post()
    post.key, post.fail = "postiz_export", False
    post.holds_for_approval = staticmethod(lambda settings: True)
    e = _environment(db, tmp_path, [make, detect, join, post], ["make", "detect_action", "join", "postiz_export"])
    assert e.run().status == "review"
    e.service.approve(e.card.id)
    assert e.run().status == "approved"
    exports = ExportRepository(e.passes.db, lambda: NOW)
    exports.update(exports.start(e.card.id, "abc", "caption"), status="queued", queue_id="q1")
    e.service.rerun_from(e.card.id, 2)  # Join runs again; Post-iz stops in Review before the replace, so no confirm is needed to start
    seen, joins = len(post.seen), join.runs
    assert e.run().status == "review"
    assert len(post.seen) == seen and join.runs == joins + 1 and detect.runs == 1
    with pytest.raises(StateError, match="channel"):
        e.service.approve(e.card.id)


def test_a_stale_post_iz_choice_is_cleared_when_the_card_is_run_from_a_stage(replaceable):
    from collector_server.production.stage_api import POST_AS_NEW

    replaceable.passes.update(replaceable.card.id, overrides={"postiz_export": {"choice": POST_AS_NEW}})
    replaceable.service.rerun_from(replaceable.card.id, 1, confirm=True)
    assert "choice" not in replaceable.passes.get(replaceable.card.id).overrides.get("postiz_export", {})


# ---- earlier cuts, kept for a rollback by reposting one of them


class Limit(FakeStage):
    """Stands in for the limit-length stage: the video passes through, so only its place in the steps matters here."""

    def __init__(self):
        super().__init__("limit_length", "Limit length", {"video": "video"})


@pytest.fixture
def split_listing(db, tmp_path):
    """A card through Make, Limit length and Post-iz, approved with no queued record, and its part 2 card: approved, with a queued
    record in Postiz group g1 on the same two posts."""
    from collector_server.production.export_repository import ExportRepository

    make, limit, post = Make(), Limit(), Post()
    post.key, post.fail = "postiz_export", False
    client = FakeClient()
    e = _environment(db, tmp_path, [make, limit, post], ["make", "limit_length", "postiz_export"], postiz=lambda: client)
    e.make, e.post, e.client = make, post, client
    assert e.run().status == "approved"
    e.exports = ExportRepository(e.passes.db, lambda: NOW)
    e.part = e.passes.create(e.card.batch_id, NOW, {}, run_id=e.passes.get(e.card.id).run_id, status="approved")
    e.passes.update(e.part.id, split_of=e.card.id, part_number=2, part_count=2)
    e.exports.update(e.exports.start(e.part.id, "abc", "caption"), status="queued", queue_id="q2", group_id="g1", media_id="m1",
                     post_ids=[{"id": "p1", "integration": "c1"}, {"id": "p2", "integration": "c2"}])
    return e


def test_a_run_through_the_limit_stage_asks_to_confirm_when_a_part_card_has_a_queued_post(split_listing):
    with pytest.raises(StateError, match="replaces the video on London Parkour and Studio queued in Postiz"):
        split_listing.service.rerun_from(split_listing.card.id, 1)
    assert split_listing.passes.get(split_listing.card.id).status == "approved"
    assert split_listing.service.rerun_from(split_listing.card.id, 1, confirm=True).status == "queued"


def test_a_run_through_the_limit_stage_is_refused_while_a_part_card_is_running(split_listing):
    split_listing.passes.update(split_listing.part.id, status="running")
    with pytest.raises(StateError, match="A part card of this card is running. Stop it first"):
        split_listing.service.rerun_from(split_listing.card.id, 1, confirm=True)
    assert split_listing.passes.get(split_listing.card.id).status == "approved"


class DetectStub(FakeStage):
    """Stands in for Detect action: the cut-point path only checks that the step is there, so it passes the video through."""

    def __init__(self):
        super().__init__("detect_action", "Detect action", {"video": "video"})


@pytest.fixture
def cut_listing(db, tmp_path):
    """A split card through Make, Detect action, Limit length and Post-iz, stopped so a cut change needs no finish confirm, with its
    part 2 card queued in Postiz group g1 on the same two posts."""
    from collector_server.production.export_repository import ExportRepository

    make, detect, limit, post = Make(), DetectStub(), Limit(), Post()
    post.key, post.fail = "postiz_export", False
    client = FakeClient()
    e = _environment(db, tmp_path, [make, detect, limit, post], ["make", "detect_action", "limit_length", "postiz_export"],
                     postiz=lambda: client)
    e.make, e.post, e.client = make, post, client
    assert e.run().status == "approved"
    e.passes.update(e.card.id, status="stopped")
    e.exports = ExportRepository(e.passes.db, lambda: NOW)
    e.part = e.passes.create(e.card.batch_id, NOW, {}, run_id=e.passes.get(e.card.id).run_id, status="queued")
    e.passes.update(e.part.id, split_of=e.card.id, part_number=2, part_count=2)
    e.exports.update(e.exports.start(e.part.id, "abc", "caption"), status="queued", queue_id="q2", group_id="g1", media_id="m1",
                     post_ids=[{"id": "p1", "integration": "c1"}, {"id": "p2", "integration": "c2"}])
    return e


def test_a_cut_change_on_a_split_card_is_refused_while_a_part_card_is_running(cut_listing):
    cut_listing.passes.update(cut_listing.part.id, status="running")
    with pytest.raises(StateError, match="A part card of this card is running. Stop it first"):
        cut_listing.service.resend_cuts(cut_listing.card.id, None, confirm=True)
    assert cut_listing.passes.get(cut_listing.card.id).status == "stopped"
    assert cut_listing.passes.get(cut_listing.part.id).status == "running"


def test_a_cut_change_on_a_split_card_with_a_queued_part_post_asks_to_confirm(cut_listing):
    with pytest.raises(StateError, match="replaces the video on London Parkour and Studio queued in Postiz"):
        cut_listing.service.resend_cuts(cut_listing.card.id, None)
    assert cut_listing.passes.get(cut_listing.card.id).status == "stopped"
    assert cut_listing.service.resend_cuts(cut_listing.card.id, None, confirm=True).status == "queued"


def _output_dir(env):
    card = env.passes.get(env.card.id)
    return output_paths(env.batches.get(card.batch_id), card.id, card.number)[0]


def _previous(env):
    """The newest earlier cut the card keeps, or None when it keeps none."""
    kept = archived_cuts(_output_dir(env))
    return kept[0]["path"] if kept else None


def _read(path):
    with open(path, "rb") as video:
        return video.read()


def test_there_is_no_previous_cut_before_the_first_re_cut(chain):
    chain.post.fail = False
    assert chain.run().status == "approved"
    assert _previous(chain) is None


def _board_card(env):
    return next(card for card in env.service.cards() if card.pass_id == env.card.id)


def test_the_board_card_says_whether_it_keeps_a_previous_cut(chain):
    run = RunRepository(chain.passes.db).create(chain.card.batch_id, NOW)
    chain.passes.db.execute("UPDATE production_cards SET run_id = ? WHERE id = ?", (run.id, chain.card.id))  # the board shows the cards of a batch's newest run
    chain.post.fail = False
    chain.run()
    assert _board_card(chain).has_previous_cut is False
    chain.service.rerun_from(chain.card.id, 2)
    chain.run()
    assert _board_card(chain).has_previous_cut is True


def test_a_re_cut_keeps_the_last_cut_as_an_earlier_cut(chain):
    chain.post.fail = False
    chain.run()
    chain.service.rerun_from(chain.card.id, 2)
    done = chain.run()
    assert done.status == "approved"
    assert os.path.basename(_previous(chain)) == "cut-1.mp4"
    assert _read(_previous(chain)) == b"joined-1"
    assert _read(done.output.path) == b"joined-2"


def test_every_earlier_cut_is_kept_newest_first(chain):
    chain.post.fail = False
    chain.run()
    chain.service.rerun_from(chain.card.id, 2)
    chain.run()
    chain.service.rerun_from(chain.card.id, 2)
    chain.run()
    kept = archived_cuts(_output_dir(chain))
    assert [cut["id"] for cut in kept] == [2, 1]
    assert _read(kept[0]["path"]) == b"joined-2"
    assert _read(kept[1]["path"]) == b"joined-1"


def test_the_cuts_list_marks_the_one_in_use_and_lists_the_earlier_ones(chain):
    chain.post.fail = False
    chain.run()
    chain.service.rerun_from(chain.card.id, 2)
    chain.run()
    cuts = chain.service.list_cuts(chain.card.id)
    assert [(cut.id, cut.current, cut.restorable) for cut in cuts] == [(2, True, False), (1, False, True)]


def test_a_rollback_to_a_cut_that_is_not_kept_is_refused(chain):
    chain.post.fail = False
    chain.run()
    with pytest.raises(StateError, match="no longer kept"):
        chain.service.rerun_from(chain.card.id, 2, cut_id=99)


def test_a_run_from_after_the_cut_leaves_the_previous_version_alone(chain):
    chain.post.fail = False
    chain.run()
    chain.service.rerun_from(chain.card.id, 2)
    chain.run()
    chain.service.rerun_from(chain.card.id, 3)
    assert chain.run().status == "approved"
    assert _read(_previous(chain)) == b"joined-1"


# ---- repost: a new cut from apply trims, rendered before the Post-iz replace path, with the real Post-iz stage


class Sent(FakeClient):
    """A Postiz client whose every upload is a new media, so a replace shows which upload it sent."""

    def __init__(self):
        super().__init__()
        self.uploads = 0

    def upload(self, path):
        self.uploads += 1
        self.calls.append(("upload", path))
        return Media(f"m{self.uploads}", "https://x/media.mp4")


class RecordingJoin(Join):
    """Join renders the cut. It notes how many Postiz calls had been made when it ran, and can be made to fail."""

    def __init__(self, client):
        super().__init__()
        self.client, self.fail, self.postiz_calls_at_render = client, False, []

    def run(self, data, settings, ctx):
        self.postiz_calls_at_render.append(len(self.client.calls))
        if self.fail:
            raise StageError("The render failed")
        return super().run(data, settings, ctx)


@pytest.fixture
def sent(db, tmp_path, monkeypatch):
    """A card made through Make, Detect, Apply my trims, Join and the real Post-iz stage, and sent: its record is queued."""
    ensure_schema(db)
    monkeypatch.setattr(FfmpegRunner, "duration", lambda self, path: float(_read(path)[-1:]))  # the fake cut's last digit is its length: joined-1 is 1 second, joined-2 is 2
    client = Sent()
    make, detect, join = Make(), Detect(), RecordingJoin(client)
    registry = StageRegistry()
    for stage in [make, detect, ApplyTrims(), join, POSTIZ]:
        registry.register(stage)
    batches, passes, logs = BatchRepository(db), PassRepository(db), LogRepository(db)
    exports = ExportRepository(db, lambda: NOW)
    runner = PassRunner(batches, passes, logs, registry, FakePipelines(), lambda: NOW, postiz=lambda: client, exports=exports)
    service = ProductionService(batches, passes, logs, StageLibrary(registry), FakePipelines(), lambda: NOW, str(tmp_path / "out"), ["local"], pictures=PictureCache(str(tmp_path / "cache")))
    inbox = tmp_path / "in"
    inbox.mkdir()
    steps = [StageStep(key="make"), StageStep(key="detect_action"), StageStep(key="apply_trims"), StageStep(key="join"),
             StageStep(key="postiz_export", settings={"folderId": "f1", "pipelineId": "p1", "channels": [INSTAGRAM, YOUTUBE], "caption": "Saturday class"})]
    batch = batches.create("B", str(inbox), None, steps, "any", str(tmp_path / "out"), NOW)
    card = passes.create(batch.id, NOW)
    e = SimpleNamespace(passes=passes, batches=batches, logs=logs, service=service, card=card, exports=exports, client=client,
                        make=make, detect=detect, join=join, out=str(tmp_path / "out"))
    e.run = lambda: (runner.run(card.id, LocalWorker()), passes.get(card.id))[1]
    return e


def _repost(env, confirm=True):
    """The reviewer changes the cut by hand, then Repost runs the card from Apply my trims (stage index 2)."""
    env.passes.update(env.card.id, overrides={"apply_trims": {"trims": {"clip-a.mp4": [{"start": 0, "end": 1}]}}})
    return env.service.rerun_from(env.card.id, 2, confirm=confirm)


def test_a_repost_runs_from_apply_trims_and_the_stages_before_it_do_not_run_again(sent):
    assert sent.run().status == "approved"
    with pytest.raises(StateError, match="replaces the video on"):
        _repost(sent, confirm=False)  # the swap on queued posts still needs the confirmation
    assert _repost(sent).status == "queued"
    assert sent.run().status == "approved"
    assert sent.make.runs == 1 and sent.detect.runs == 1 and sent.join.runs == 2
    assert "Running again from Apply my trims" in sent.logs.for_pass(sent.card.id, "pipeline")


def test_the_new_cut_is_rendered_before_any_postiz_call(sent):
    sent.run()
    sent.client.calls.clear()
    _repost(sent)
    sent.run()
    assert sent.join.postiz_calls_at_render == [0, 0]  # nothing had been sent to Postiz when either cut was rendered
    assert sent.client.names[0] == "group_posts"


def test_a_failed_render_changes_nothing_on_postiz(sent):
    sent.run()
    before = sent.exports.for_card(sent.card.id)
    sent.client.calls.clear()
    sent.join.fail = True
    _repost(sent)
    assert sent.run().status == "failed"
    assert sent.client.calls == []
    assert sent.exports.for_card(sent.card.id) == before  # the record still points at the queued posts, unchanged


def test_a_repost_uploads_the_new_cut_and_records_its_media_id_on_the_export_record(sent):
    sent.run()
    first = sent.exports.for_card(sent.card.id)
    assert first.media_id == "m1"
    sent.client.calls.clear()
    _repost(sent)
    assert sent.run().status == "approved"
    record = sent.exports.for_card(sent.card.id)
    assert (record.kind, record.status, record.replaces_id, record.media_id, record.replaced_media_id) == ("replace", "queued", first.id, "m2", "m1")
    assert sent.client.names == ["group_posts", "upload", "move", "replace_media", "replace_media"]
    assert [call[1:] for call in sent.client.calls if call[0] == "replace_media"] == [("p1", "m2"), ("p2", "m2")]


def test_a_repost_keeps_the_previous_cut_for_a_rollback(sent):
    sent.run()
    _repost(sent)
    assert sent.run().status == "approved"
    assert _read(_previous(sent)) == b"joined-1"
    assert _read(sent.passes.get(sent.card.id).output.path) == b"joined-2"


def test_a_run_from_the_start_keeps_the_previous_cut_for_a_rollback(sent):
    """A source change starts the run at the first stage, which is not a resumed run, so the previous cut must still be kept."""
    sent.run()  # joined-1
    assert sent.service.rerun_from(sent.card.id, 0, confirm=True).status == "queued"
    assert sent.run().status == "approved"  # joined-2
    assert _read(_previous(sent)) == b"joined-1"
    assert sent.service.rerun_from(sent.card.id, 2, confirm=True, cut_id=1).status == "queued"
    assert sent.run().status == "approved"
    assert _read(sent.passes.get(sent.card.id).output.path) == b"joined-1"


def test_a_rollback_reposts_the_previous_cut_through_the_repost_path(sent):
    sent.run()  # the first cut, joined-1, is posted as media m1
    _repost(sent)  # the second cut, joined-2, replaces it on the queued posts as media m2
    assert sent.run().status == "approved"
    sent.client.calls.clear()
    sent.join.runs = 0  # the rollback must not cut the video again
    uploaded = []
    upload = sent.client.upload

    def record_upload(path):
        uploaded.append(_read(path))
        return upload(path)

    sent.client.upload = record_upload
    with pytest.raises(StateError, match="replaces the video on"):
        sent.service.rerun_from(sent.card.id, 2, confirm=False, cut_id=1)
    assert sent.service.rerun_from(sent.card.id, 2, confirm=True, cut_id=1).status == "queued"
    assert sent.run().status == "approved"
    assert sent.join.runs == 0
    assert uploaded == [b"joined-1"]
    assert [call[1:] for call in sent.client.calls if call[0] == "replace_media"] == [("p1", "m3"), ("p2", "m3")]
    assert _read(sent.passes.get(sent.card.id).output.path) == b"joined-1"
    assert _read(_previous(sent)) == b"joined-2"  # the cut that was rolled back is now the previous version, so a repost can roll forward


def test_a_rollback_records_the_duration_of_the_restored_cut(sent):
    sent.run()  # joined-1, 1 second
    _repost(sent)  # joined-2, 2 seconds
    assert sent.run().status == "approved"
    assert sent.service.rerun_from(sent.card.id, 2, confirm=True, cut_id=1).status == "queued"
    assert sent.run().status == "approved"
    rolled_back = sent.passes.get(sent.card.id).output
    assert _read(rolled_back.path) == b"joined-1"
    assert rolled_back.duration == 1.0  # not the 2 seconds of the cut that was rolled back


CUT_A = {"clip-a.mp4": [{"start": 0, "end": 1.5}]}
CUT_B = {"clip-a.mp4": [{"start": 0, "end": 1}]}


def _set_cut(env, trims, source):
    env.passes.update(env.card.id, overrides={"apply_trims": {"trims": trims}, "scan_folder": {"source": source}})


def test_a_rollback_records_the_restored_cut_on_the_new_record(sent):
    _set_cut(sent, CUT_A, "a.mp4")
    sent.run()  # cut A is posted
    _set_cut(sent, CUT_B, "b.mp4")
    assert sent.service.rerun_from(sent.card.id, 2, confirm=True).status == "queued"
    assert sent.run().status == "approved"  # cut B is posted
    assert sent.service.rerun_from(sent.card.id, 2, confirm=True, cut_id=1).status == "queued"
    assert sent.run().status == "approved"
    record = sent.exports.for_card(sent.card.id)
    assert (record.trims, record.source) == (CUT_A, "a.mp4")  # the posts show cut A, so the record stores cut A
    assert sent.passes.get(sent.card.id).overrides["apply_trims"]["trims"] == CUT_A  # the editor starts from cut A, so Repost compares against the posted cut


def test_a_rollback_needs_the_previous_cut_trims_to_be_saved_with_it(sent):
    _set_cut(sent, CUT_A, "a.mp4")
    sent.run()
    _set_cut(sent, CUT_B, "b.mp4")
    sent.service.rerun_from(sent.card.id, 2, confirm=True)
    sent.run()
    os.remove(os.path.join(os.path.dirname(_previous(sent)), "cut-1.json"))
    with pytest.raises(StateError, match="trims"):
        sent.service.rerun_from(sent.card.id, 2, confirm=True, cut_id=1)


def test_a_rollback_needs_a_previous_cut(sent):
    sent.run()
    with pytest.raises(StateError, match="no longer kept"):
        sent.service.rerun_from(sent.card.id, 2, confirm=True, cut_id=1)


@pytest.fixture
def picker(db, tmp_path):
    """A sent-style card in a folder of two videos, run by the real stages, so the scan's source can be chosen."""
    ensure_schema(db)
    inbox = tmp_path / "in"
    inbox.mkdir()
    (inbox / "a.mp4").write_bytes(b"a")
    (inbox / "b.mp4").write_bytes(b"b")
    batches, passes, logs = BatchRepository(db), PassRepository(db), LogRepository(db)
    service = ProductionService(batches, passes, logs, StageLibrary(build_registry()), FakePipelines(), lambda: NOW, str(tmp_path / "out"), ["local"], pictures=PictureCache(str(tmp_path / "cache")))
    batch = service.create_batch(name="Coach", input_folder=str(inbox), pipeline_id=1, run_on="any", output_root=None)
    [card] = passes.for_batch(batch.id)
    passes.update(card.id, status="approved")
    return SimpleNamespace(service=service, passes=passes, card=card, inbox=inbox)


def test_a_card_offers_the_videos_in_its_folder_as_sources_and_none_is_chosen_yet(picker):
    assert picker.service.source_choices(picker.card.id) == {"current": "", "options": ["a.mp4", "b.mp4"]}


def test_a_repost_with_a_new_source_runs_from_the_scan_and_stores_the_source_on_the_scan_stage(picker):
    queued = picker.service.rerun_from(picker.card.id, 0, source="b.mp4")
    assert (queued.status, queued.resume_at, queued.stage_index) == ("queued", 0, 0)
    assert queued.overrides["scan_folder"]["source"] == "b.mp4"
    assert picker.service.source_choices(picker.card.id)["current"] == "b.mp4"


def test_the_service_takes_the_source_in_the_order_the_client_sends_it(picker):
    queued = picker.service.rerun_from(picker.card.id, 0, False, "b.mp4")  # confirm, then source, as api.ts sends them
    assert queued.overrides["scan_folder"]["source"] == "b.mp4"
    assert queued.overrides.get(ROLLBACK) is None


def test_a_source_that_is_not_a_video_of_the_card_is_refused(picker):
    with pytest.raises(InvalidInputError, match="nothing.mp4"):
        picker.service.rerun_from(picker.card.id, 0, source="nothing.mp4")


def test_a_card_whose_folder_holds_one_video_has_no_other_source_to_choose(picker):
    (picker.inbox / "b.mp4").unlink()
    assert picker.service.source_choices(picker.card.id)["options"] == ["a.mp4"]
    with pytest.raises(InvalidInputError, match="only one video"):
        picker.service.rerun_from(picker.card.id, 0, source="a.mp4")


def test_the_api_reposts_with_a_source_and_lists_the_choices(picker):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from collector_server.production.api import build_router

    app = FastAPI()
    app.include_router(build_router(picker.service))
    client = TestClient(app)
    assert client.get(f"/api/production/passes/{picker.card.id}/sources").json()["options"] == ["a.mp4", "b.mp4"]
    response = client.post(f"/api/production/passes/{picker.card.id}/rerun-from", json={"stageIndex": 0, "source": "a.mp4"})
    assert response.status_code == 200 and response.json()["overrides"]["scan_folder"]["source"] == "a.mp4"
