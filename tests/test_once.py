"""One script, one video: nothing that already became a video is rendered for upload again."""
import json
from datetime import datetime, timezone

import pytest

from src import pipeline, script as S, studio
from src.render import NoFootage

TEXT = "story: {id}\ntitle: {id} title\nteaser: the {id}\nanimal: elephant\nkind: true\n\n{line} [elephant]\nIt never forgot. [elephant]\n"


@pytest.fixture
def used(monkeypatch, tmp_path):
    f = tmp_path / "used.json"
    f.write_text("[]")
    monkeypatch.setattr(S, "USED", f)
    return f


def _parsed(id_, line): return studio.parse_script(TEXT.format(id=id_, line=line))


def test_the_same_words_are_the_same_script(used):
    a = _parsed("one", "An elephant waited nine years.")
    assert S.made_before(a) is None
    S.remember(a, "vid1")
    again = {**_parsed("other", "An elephant waited NINE years!"), "title": "New title"}
    assert S.made_before(again) == "vid1"
    assert S.made_before(_parsed("two", "Another elephant went home.")) is None


def test_a_told_story_is_skipped_in_the_queue(used, monkeypatch, tmp_path):
    monkeypatch.setattr(studio, "QUEUE", tmp_path)
    (tmp_path / "1.txt").write_text(TEXT.format(id="capitan", line="A dog lay on a grave."))
    (tmp_path / "2.txt").write_text(TEXT.format(id="moko", line="A dolphin showed the way."))
    used.write_text(json.dumps([{"topic": "capitan", "video_id": "old"}]))       # told before fingerprints existed
    script, path = studio.next_queued(funny=False)
    assert path.name == "2.txt" and studio.teaser_after(None) == "the moko"


def test_nothing_is_rendered_or_uploaded_twice(used):
    a = _parsed("one", "An elephant waited nine years.")
    S.remember(a, "vid1")
    def render(_): raise AssertionError("rendered again")
    with pytest.raises(NoFootage, match="vid1"):                                 # the daily run then takes another script
        pipeline._finish_short(a, datetime.now(timezone.utc), False, render)
    with pytest.raises(SystemExit):
        studio.make(a, upload=True)


def test_an_unfinished_upload_does_not_block_the_script(used):
    a = _parsed("one", "An elephant waited nine years.")
    S.remember(a, None)
    assert S.made_before(a) is None
