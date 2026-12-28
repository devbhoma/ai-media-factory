"""A hand-written block story is drawn with its own things only, in the video and in its preview pictures."""

from pathlib import Path

import pytest

from app.core.time import iso
from app.models import Episode, Script, TopicIdea
from app.modules.channels.service import current_channel
from app.modules.video_rendering import block_world
from app.modules.video_rendering import service as render_service
from app.modules.video_rendering.block_world import director

pytestmark = pytest.mark.skipif(not any(Path(p).is_file() for p in block_world.CHROME), reason="needs Chrome")


def _payload(generator: str) -> dict:
    line = "Who took my crown? I want my crown back now!"
    scene = {"visual_prompt": line, "narration": line, "action_description": line, "duration_seconds": 5, "background_id": "place",
             "dialogue_speaker": "raja", "actors": [{"character_id": "raja", "x": 0.5, "y": 0.72, "pose": "point", "expression": "angry"}]}
    return {"topic": "The king and the crown", "audience": "families", "language": "en", "format": "short", "video_type": "block_world",
            "title": "Who took the crown?", "hook": line, "narration": " ".join([line] * 4), "scenes": [scene] * 4,
            "characters": [{"id": "raja", "name": "Raja", "role": "king", "rig_type": "human", "locked": True}],
            "stage_backgrounds": [{"id": "place", "theme": "village", "place": "night", "description": "a village"}],
            "duration_target_seconds": 20, "ending": line, "cta": "More stories soon!", "voice": {"tone": "energetic", "speed": "normal", "emotion": "excited"}, "description": line, "tags": ["comedy"],
            "thumbnail_concept": "a king without a crown", "fact_claims": [], "series": "stories", "generator": generator}


@pytest.mark.parametrize(("generator", "adds_things"), [("hand_written", False), ("local", True)])
def test_only_a_generated_story_gets_things_from_its_words(db, monkeypatch, generator, adds_things):
    channel, payload = current_channel(db), _payload(generator)
    topic = TopicIdea(channel_id=channel.id, cluster_key="crown", title="crown", angle="", description="", series="stories", status="scripted")
    db.add(topic)
    db.flush()
    script = Script(channel_id=channel.id, topic_id=topic.id, status="approved", title=payload["title"], narration=payload["narration"],
                    video_type="block_world", payload=payload)
    db.add(script)
    db.flush()
    db.add(Episode(channel_id=channel.id, script_id=script.id, topic_id=topic.id, state="script_approved", format="short", video_type="block_world"))
    db.commit()
    seen, plan = [], director.scene_plan

    def watch(scene, **options):
        seen.append([prop.kind for prop in scene.props])
        return plan(scene, **options)

    monkeypatch.setattr(director, "scene_plan", watch)
    episode = render_service.begin_render(db, script.id)
    render_service.execute_render(str(episode.id), iso(episode.render_started_at))
    db.expire_all()
    episode = db.get(Episode, episode.id)
    assert episode.video_path, episode.error
    assert len(seen) > 4  # the scenes and the preview pictures
    assert all(seen) if adds_things else not any(seen), seen
