"""+ New video: one request takes an idea to story ideas, a script and, when asked, a finished render.

The owner chooses two gates when starting:
- pick_story: "me" waits for them to choose an idea; "best" approves the highest-scoring clean idea and writes it.
- after_script: "review" stops at the script (and its storyboard); "render" approves and renders a script that has
  no lint problems and no fact claims to check. Nothing is ever published without the owner.

The choices live on the topic (TopicAutomation), so the background jobs that finish each step can continue the flow.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from app.core.errors import AppError
from app.core.time import as_utc
from app.models import Episode, Script, ScriptDraftRun, Story, StoryGenerationRun, TopicIdea

logger = logging.getLogger(__name__)

IDEA_STATES = {"draft", "approved"}


class NewVideoBody(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    idea: str = Field(default="", max_length=300)  # the title; with topic_id, the edited title of that idea
    description: str = Field(default="", max_length=600)  # what happens in the video
    topic_id: uuid.UUID | None = None
    template_id: uuid.UUID | None = None
    series_id: uuid.UUID | None = None
    ideas: int = Field(default=3, ge=1, le=5)
    guidance: str = Field(default="", max_length=600)
    pick_story: Literal["me", "best"] = "me"
    after_script: Literal["review", "render"] = "review"
    allow_similar: bool = False

    @model_validator(mode="after")
    def idea_or_topic(self) -> "NewVideoBody":
        if self.topic_id is None and len(self.idea) < 3:
            raise ValueError("Write the idea (at least 3 characters) or pick a topic")
        return self


def _flow(topic: TopicIdea) -> dict:
    auto = topic.automation or {}
    return {"pick_story": auto.get("pick_story") or "me", "after_script": auto.get("after_script") or "review"}


def started_by(topic: TopicIdea) -> str:
    return "schedule" if (topic.automation or {}).get("slot") else "you"


def story_guidance(title: str, description: str, extra: str) -> str:
    """What the story writer is told: with a description the owner already chose the story, so it must be that one."""

    from app.modules.stories.meaning import OWNER_CHOSE

    told = f"{OWNER_CHOSE}, keep the title: {title}. What happens: {description}" if description else ""
    return "\n".join(filter(None, [told[:700], extra and f"It must have: {extra}"]))[:1000] if told else extra


def create_video(db, background, body: NewVideoBody) -> dict:
    """Make (or reuse) the topic with the chosen template, series and gates, then start writing story ideas."""
    from app.modules.content_planning.service import add_topic, update_topic
    from app.modules.new_video.suggest import not_from_form
    from app.modules.series.service import get_series
    from app.modules.stories.service import run_out, start_story_run
    from app.modules.channels.service import current_channel

    channel = current_channel(db)
    series = get_series(db, channel, body.series_id) if body.series_id else None
    if not_from_form(series):
        raise AppError(not_from_form(series), 409)
    template_id = body.template_id or (series.template_id if series is not None else None)
    gates = {"pick_story": body.pick_story, "after_script": body.after_script}
    if body.topic_id is not None:
        topic = db.get(TopicIdea, body.topic_id)
        if topic is None or topic.channel_id != channel.id:
            raise AppError("Topic not found", 404)
        if topic.status == "dismissed":
            raise AppError("Restore this topic before making a video from it", 409)
        edited = {}
        if body.idea and body.idea != topic.title:
            edited["title"] = body.idea
        if body.description:
            edited.update(angle=body.description, description=body.description)
        if edited:
            topic = update_topic(db, topic.id, edited)
        topic.status = "scripted" if topic.status == "scripted" else "accepted"
        topic.automation = {**(topic.automation or {}), **gates}
        if template_id:
            topic.template_id = template_id
    else:
        topic = add_topic(
            db, title=body.idea, angle=body.description or body.guidance, description=body.description, template_id=template_id, accept=True,
            allow_similar=body.allow_similar,
            # A one-off video: the autopilot leaves this topic alone.
            automation={"enabled": False, **gates},
        )
    if series is not None:
        topic.series_id = series.id
    db.commit()
    run = start_story_run(db, topic.id, background, count=body.ideas,
                          guidance=story_guidance(topic.title, body.description, body.guidance))
    return {"topic_id": str(topic.id), "story_run": run_out(run)}


def _best_story(stories: list[Story]) -> Story | None:
    from app.modules.stories.service import blocking_flags

    clean = [s for s in stories if s.status in IDEA_STATES and not blocking_flags(s)]
    return max(clean, key=lambda s: (s.priority_score or 0.0, s.originality_score or 0.0), default=None)


def after_stories(db, run: StoryGenerationRun | None) -> None:
    """A story run finished: with pick_story "best", approve the best idea and start its script."""
    if run is None or not run.story_ids:
        return
    topic = db.get(TopicIdea, run.topic_id)
    if topic is None or _flow(topic)["pick_story"] != "best":
        return
    from app.modules.script_generation.jobs import queue_draft, submit_draft
    from app.modules.stories.service import change_status

    stories = [db.get(Story, uuid.UUID(str(sid))) for sid in run.story_ids]
    remaining = [s for s in stories if s is not None]
    while remaining:
        best = _best_story(remaining)
        if best is None:
            return
        remaining.remove(best)
        try:
            change_status(db, best.id, "approve")
            draft, created = queue_draft(db, topic.id, story_id=best.id)
        except AppError as exc:
            db.rollback()
            logger.info("New video: idea %s not used: %s", best.id, exc.message)
            if "cap" in exc.message.lower() or "limit" in exc.message.lower():
                return  # a daily limit: the owner picks later
            continue
        if created:
            submit_draft(db, draft, by=started_by(topic))
        if topic.automation.get("slot"):  # nobody chooses between these: the ones left over would only wait in the Inbox
            for story in stories:
                if story is not None and story.id != best.id and story.status == "draft":
                    change_status(db, story.id, "archive")
        return


def render_blockers(script: Script) -> list[str]:
    """Why a script must wait for the owner instead of rendering straight away."""
    from app.modules.script_generation.lint import lint_script

    payload = script.payload or {}
    reasons: list[str] = []
    try:
        reasons += lint_script(payload)
    except Exception:  # an invalid draft is for the owner to fix
        reasons.append("The script needs fixing before it can be approved.")
    if payload.get("fact_claims"):
        reasons.append("It states facts: check them before it is approved.")
    return reasons


def after_script(db, script: Script | None) -> None:
    """A script was written: with after_script "render", approve and render it when nothing needs a person."""
    if script is None or script.status != "draft":
        return
    topic = db.get(TopicIdea, script.topic_id)
    if topic is None or _flow(topic)["after_script"] != "render":
        return
    if (topic.automation or {}).get("slot"):  # nobody reads this script: the app checks it first
        from app.modules.script_generation.review import submit_review

        submit_review(db, script)
        return
    approve_and_render(db, script)


def approve_and_render(db, script: Script) -> None:
    """Approve and render a draft, or keep it for the owner with the reason."""
    topic = db.get(TopicIdea, script.topic_id)
    blockers = render_blockers(script)
    if blockers:
        script.payload = {**(script.payload or {}), "new_video_hold": blockers}
        db.commit()
        return
    from app.modules.script_generation.service import approve_script
    from app.modules.video_rendering.service import begin_render, start_render

    try:
        approve_script(db, script.id, facts_acknowledged=False)
        episode = begin_render(db, script.id)
    except AppError as exc:
        db.rollback()
        script = db.get(Script, script.id, populate_existing=True)
        script.payload = {**(script.payload or {}), "new_video_hold": [exc.message]}
        db.commit()
        return
    start_render(db, episode, by=started_by(topic))


def _story_card(story: Story) -> dict:
    from app.modules.stories.service import blocking_flags

    review = (story.score_breakdown or {}).get("review") or {}
    return {
        "id": str(story.id), "title": story.title, "summary": story.summary, "hook": story.hook,
        "status": story.status, "score": round(float(story.priority_score or 0.0), 1),
        "review_note": review.get("note") or "", "blocking": blocking_flags(story),
        "flags": story.quality_flags or [],
    }


def video_status(db, topic_id: uuid.UUID) -> dict[str, Any]:
    """Where a new video is: ideas → choose → writing → script → rendering → review, with what to show."""
    from app.modules.stories.service import run_out
    from app.modules.channels.service import current_channel

    channel = current_channel(db)
    topic = db.get(TopicIdea, topic_id)
    if topic is None or topic.channel_id != channel.id:
        raise AppError("Topic not found", 404)
    run = db.scalars(select(StoryGenerationRun).where(StoryGenerationRun.topic_id == topic.id)
                     .order_by(StoryGenerationRun.created_at.desc()).limit(1)).first()
    stories = list(db.scalars(select(Story).where(Story.topic_id == topic.id, Story.status.in_(IDEA_STATES | {"rejected"}))
                              .order_by(Story.priority_score.desc())))
    draft = db.scalars(select(ScriptDraftRun).where(ScriptDraftRun.topic_id == topic.id)
                       .order_by(ScriptDraftRun.created_at.desc()).limit(1)).first()
    script = db.scalars(select(Script).where(Script.topic_id == topic.id, Script.status.in_(("draft", "approved")))
                        .order_by(Script.created_at.desc()).limit(1)).first()
    episode = db.scalars(select(Episode).where(Episode.script_id == script.id)).first() if script else None

    stage, message = "ideas", "Writing story ideas…"
    if run is not None and run.status == "failed" and not stories:
        stage, message = "failed", run.error or "The story ideas could not be written."
    elif stories and run is not None and run.status not in {"queued", "running"}:
        stage, message = "choose", "Pick the idea to make."
        if run.status == "failed" or not run.story_ids:
            message = f"No new story this time. {run.error or ''} Pick one of these, or try again."
    kept = ""
    # A draft older than the newest story run belongs to stories the owner has since replaced.
    if draft is not None and (run is None or as_utc(draft.created_at) >= as_utc(run.created_at)) and (
            script is None or as_utc(draft.created_at) >= as_utc(script.created_at)):
        if draft.status in {"queued", "running"}:
            stage, message = "writing", "Writing the script…"
        elif draft.status == "failed":
            stage, message = "failed", draft.error or "The script could not be written."
            kept = f"The new script could not be written, so the old one is kept. {draft.error or ''}".strip()
    if script is not None and stage != "writing":
        stage, message = "script", kept or "The script is ready for you to check."
        hold = (script.payload or {}).get("new_video_hold")
        if hold and not kept:
            message = "Held for your review: " + " ".join(hold)
        if episode is not None and episode.state == "rendering":
            stage, message = "rendering", "Rendering the video…"
        elif episode is not None and episode.video_path:
            stage, message = "review", "The video is ready to review."
        elif episode is not None and episode.state == "qc_failed":
            stage, message = "review", "The render needs a fix."
    return {
        "topic": {"id": str(topic.id), "title": topic.title, "template_id": str(topic.template_id) if topic.template_id else None,
                  "series_id": str(topic.series_id) if topic.series_id else None, **_flow(topic)},
        "stage": stage,
        "message": message,
        "story_run": run_out(run) if run is not None else None,
        "stories": [_story_card(s) for s in stories],
        "draft": {"id": str(draft.id), "status": draft.status, "phase": draft.phase, "error": draft.error,
                  "story_id": str(draft.story_id) if draft.story_id else None} if draft else None,
        "script_id": str(script.id) if script else None,
        "script_status": script.status if script else None,
        "episode": {"id": str(episode.id), "state": episode.state} if episode else None,
    }


def new_stories(db, background, topic_id: uuid.UUID, guidance: str = "") -> dict:
    """The owner wants another story. A script not yet approved is set aside, and its replacement goes on to a script."""
    from app.modules.channels.service import current_channel
    from app.modules.script_generation.service import reject_script
    from app.modules.stories.service import start_story_run

    channel = current_channel(db)
    topic = db.get(TopicIdea, topic_id)
    if topic is None or topic.channel_id != channel.id:
        raise AppError("Topic not found", 404)
    drafting = db.scalar(select(ScriptDraftRun.id).where(
        ScriptDraftRun.topic_id == topic.id, ScriptDraftRun.status.in_(("queued", "running"))).limit(1))
    if drafting:
        raise AppError("A script is being written now. Wait until it is ready.", 409)
    scripts = list(db.scalars(select(Script).where(Script.topic_id == topic.id, Script.status.in_(("draft", "approved")))))
    if any(script.status == "approved" for script in scripts):
        raise AppError("This video's script is already approved. Start a new video instead.", 409)
    told = story_guidance(topic.title, (topic.angle or "")[:600], "")
    old = [s.title for s in db.scalars(select(Story).where(Story.topic_id == topic.id).limit(5))]
    wish = " ".join(filter(None, [f"The owner did not like the last version and wants: {guidance}" if guidance else
                                  "Tell it in a clearly different way than before.",
                                  f"Earlier versions: {'; '.join(old)}"[:200] if old else ""]))
    run = start_story_run(db, topic.id, background, count=1, guidance=f"{wish}\n{told}"[:1000])
    if scripts:
        for script in scripts:
            reject_script(db, script.id)
    # Without a script yet, the owner is choosing between stories: show the new one next to the others.
    topic = db.get(TopicIdea, topic_id)
    topic.automation = {**(topic.automation or {}), "pick_story": "best" if scripts else "me"}
    db.commit()
    logger.info("New video: story run %s replaces the story of topic %s", run.id, topic.id)
    return video_status(db, topic_id)


def choose_story(db, background, topic_id: uuid.UUID, story_id: uuid.UUID) -> dict:
    """The owner picked an idea: approve it and start its script."""
    from app.modules.script_generation.jobs import start_draft
    from app.modules.stories.service import change_status

    story = db.get(Story, story_id)
    if story is None or story.topic_id != topic_id:
        raise AppError("Story not found", 404)
    if story.status != "approved":
        change_status(db, story.id, "approve")
    start_draft(db, topic_id, background, story_id=story.id)
    return video_status(db, topic_id)
