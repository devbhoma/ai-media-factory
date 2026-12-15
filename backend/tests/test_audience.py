import pytest

from app.core.errors import AppError
from app.integrations.youtube_publish import audience_warning, find_recent_upload
from app.models import Episode, Script, Story, SystemAlert, TopicIdea
from app.modules.channels.service import current_channel, update_settings
from app.modules.publishing.audience import declared_made_for_kids, is_kids_audience, normalize_title
from app.modules.publishing.service import publish_episode
from app.modules.script_generation.fallback import build_template_script
from sqlalchemy import select


@pytest.mark.parametrize("text", ["बच्चे 4-10 साल", "Kids 5-8", "General English-speaking audience (Kids 5-8)",
                                  "ages 3 to 7", "preschoolers", "children who love animals"])
def test_kids_audiences(text):
    assert is_kids_audience(text)


@pytest.mark.parametrize("text", ["", "General English-speaking audience", "परिवार और सभी उम्र के दर्शक",
                                  "Teens and adults 13-35", "Gamers 18-30"])
def test_general_audiences(text):
    assert not is_kids_audience(text)


def _episode(db, tmp_path, *, title="The sky road ride", audience=None, video_id=None, state="approved_for_upload"):
    channel = current_channel(db)
    topic = TopicIdea(channel_id=channel.id, cluster_key=f"k {title} {video_id}", title=title, angle="a",
                      series="funny_situations", status="scripted", source_urls=[])
    db.add(topic)
    db.flush()
    story = None
    if audience is not None:
        story = Story(channel_id=channel.id, topic_id=topic.id, title=title, status="approved", target_audience=audience)
        db.add(story)
        db.flush()
    payload = build_template_script(title, "funny_situations", "a", "General")
    payload["title"] = title
    script = Script(channel_id=channel.id, topic_id=topic.id, status="approved", title=title, narration=payload["narration"],
                    payload=payload, facts_acknowledged=True, story_id=story.id if story else None)
    db.add(script)
    db.flush()
    video = tmp_path / f"{video_id or 'new'}.mp4"
    video.write_bytes(b"not a real video")
    episode = Episode(channel_id=channel.id, script_id=script.id, topic_id=topic.id, state=state, format="short",
                      video_path=str(video), youtube_video_id=video_id)
    db.add(episode)
    db.commit()
    return channel, episode


def test_kids_story_is_declared_made_for_kids_on_a_general_channel(db, tmp_path):
    channel, episode = _episode(db, tmp_path, audience="बच्चे 4-10 साल")
    channel.made_for_kids = False
    seen = {}

    def uploader(**kwargs):
        seen.update(kwargs)
        return "vidKids"

    publish_episode(db, episode.id, privacy="private", publish_at=None, uploader=uploader)
    assert seen["made_for_kids"] is True
    assert declared_made_for_kids(db, channel, episode)[0] is True


def test_general_story_is_not_made_for_kids(db, tmp_path):
    channel, episode = _episode(db, tmp_path, audience="परिवार और सभी उम्र के दर्शक")
    channel.made_for_kids = False
    assert declared_made_for_kids(db, channel, episode) == (False, "Not made for kids (general audience).")
    channel.made_for_kids = True
    assert declared_made_for_kids(db, channel, episode)[0] is True


def test_same_title_is_not_uploaded_twice(db, tmp_path):
    _episode(db, tmp_path, title="आसमान की सड़क पर नन्ही कार का मजेदार सफर!", video_id="first1", state="public")
    _, again = _episode(db, tmp_path, title="आसमान की सड़क पर नन्ही कार का मजेदार सफर")

    def uploader(**kwargs):
        raise AssertionError("must not upload a duplicate")

    with pytest.raises(AppError) as err:
        publish_episode(db, again.id, privacy="public", publish_at=None, uploader=uploader)
    assert err.value.status_code == 409 and "first1" in str(err.value)


def test_normalize_title_ignores_punctuation_and_case():
    assert normalize_title("  The Sky-Road Ride! ") == normalize_title("the sky road ride")
    assert normalize_title("") == ""


class _Exec:
    def __init__(self, value):
        self.value = value

    def execute(self):
        return self.value


class _FakeYouTube:
    def __init__(self, titles):
        self.titles = titles

    def channels(self):

        class C:
            def list(self, **_):
                return _Exec({"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}]})
        return C()

    def playlistItems(self):
        outer = self

        class P:
            def list(self, **_):
                return _Exec({"items": [{"snippet": {"title": t, "resourceId": {"videoId": v}}} for v, t in outer.titles]})
        return P()


def test_find_recent_upload_catches_uploads_the_database_missed():
    youtube = _FakeYouTube([("abc", "जब स्मार्ट फ्रिज ने आर्डर कर दिया सिर्फ गाजर!")])
    assert find_recent_upload(youtube, "जब स्मार्ट फ्रिज ने आर्डर कर दिया सिर्फ गाजर") == "abc"
    assert find_recent_upload(youtube, "Something else") is None


def test_audience_warning_when_youtube_overrides():
    assert audience_warning(False, {"madeForKids": True})
    assert audience_warning(True, {"madeForKids": True}) is None
    assert audience_warning(False, None) is None


def test_switching_to_kids_raises_a_visible_alert(db):
    channel = current_channel(db)
    channel.made_for_kids = False
    db.commit()
    update_settings(db, {"made_for_kids": True})
    db.commit()
    alert = db.scalars(select(SystemAlert).where(SystemAlert.kind == "audience", SystemAlert.resolved_at.is_(None))).first()
    assert alert is not None and "comments" in alert.message
    update_settings(db, {"made_for_kids": False})
    db.commit()
    assert db.scalars(select(SystemAlert).where(SystemAlert.kind == "audience", SystemAlert.resolved_at.is_(None))).first() is None
