"""Roadmap v2, step 6: translated title and description sent with the upload."""

import json

from app.integrations.youtube_publish import localized_body
from app.modules.channels.service import current_channel
from app.modules.publishing.localize import localizations_for, video_language
from tests.test_writing import ScriptedLLM


def test_video_language():
    assert video_language({"language": "hi"}, "en") == "hi"
    assert video_language({"title": "चाँद क्यों चलता है?"}, "en") == "hi"
    assert video_language({"title": "Why does the moon follow us?"}, "hi") == "en"
    assert video_language({}, "hi") == "hi"


def test_translation_is_made_once_and_cached(db):
    channel = current_channel(db)

    class S:  # a script stand-in
        payload = {"title": "चाँद क्यों चलता है?"}

    script = S()
    metadata = {"title": "चाँद क्यों चलता है?", "description": "चीकू पूछता है।\n\n0:00 शुरुआत"}
    model = ScriptedLLM(json.dumps({"title": "Why does the moon follow us?", "description": "Chiku asks.\n\n0:00 Start"}))
    language, loc = localizations_for(db, channel, script, dict(script.payload), metadata, llm=model)
    assert language == "hi" and loc == {"en": {"title": "Why does the moon follow us?", "description": "Chiku asks.\n\n0:00 Start"}}
    assert json.loads(model.calls[0][1])["target_language"] == "English"
    assert script.payload["localizations"]["en"]["source_title"] == metadata["title"]
    # Second upload attempt: no model call.
    again = localizations_for(db, channel, script, script.payload, metadata, llm=ScriptedLLM())
    assert again[1]["en"]["title"] == "Why does the moon follow us?"
    # Title changed since: translated again.
    changed = localizations_for(db, channel, script, script.payload, {**metadata, "title": "नया"},
                                llm=ScriptedLLM(json.dumps({"title": "New", "description": ""})))
    assert changed[1]["en"]["title"] == "New"
    # Bad reply or no model: upload goes on without it.
    assert localizations_for(db, channel, None, {}, {**metadata, "title": "x"}, llm=ScriptedLLM("nope"))[1] == {}
    assert localizations_for(db, channel, None, {}, metadata, llm=None)[1] == {}


def test_upload_body_and_part():
    body, part = localized_body({"snippet": {"title": "t"}, "status": {}}, "hi",
                                {"en": {"title": "T" * 150, "description": "d"}, "hi": {"title": "same"}})
    assert part == "snippet,status,localizations"
    assert body["snippet"]["defaultLanguage"] == "hi" and body["snippet"]["defaultAudioLanguage"] == "hi"
    assert list(body["localizations"]) == ["en"] and len(body["localizations"]["en"]["title"]) == 100
    plain, part = localized_body({"snippet": {"title": "t"}, "status": {}}, None, None)
    assert part == "snippet,status" and "defaultLanguage" not in plain["snippet"]
