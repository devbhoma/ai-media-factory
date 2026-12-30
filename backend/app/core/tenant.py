"""Tenant context: every request and background job works inside one workspace.

Two safeguards:
1. `current_channel` resolves only from the bound session and fails closed when nothing is bound.
2. Every ORM select/update/delete on a bound session is filtered to that workspace, so a lookup by
   another tenant's id finds nothing.
"""

from contextvars import ContextVar

from sqlalchemy import event, or_, select
from sqlalchemy.orm import Session, with_loader_criteria

from app.core.config import get_settings
from app.core.crypto import decrypt
from app.models import entities as m

# Keys each user brings themselves. Platform-level settings (OAuth client, URLs) are not overridable.
SECRET_NAMES = ("openai_api_key", "gemini_api_key", "youtube_api_key", "azure_speech_key", "azure_speech_region")

_keys: ContextVar[dict | None] = ContextVar("workspace_keys", default=None)
_routes: ContextVar[dict | None] = ContextVar("ai_routes", default=None)


def ai_routes() -> dict:
    """{task: mode} of the bound channel. Empty outside the owner's workspace: local models run on the owner's Mac."""
    return _routes.get() or {}


def ai_settings():
    """Global settings with the AI keys of the bound workspace. Without a workspace there are no keys."""
    keys = _keys.get()
    if keys is None:
        keys = {name: "" for name in SECRET_NAMES}
    return get_settings().model_copy(update=keys)


def _load_keys(db, workspace_id) -> dict:
    """Overrides on top of the server settings for this workspace."""
    workspace = db.get(m.Workspace, workspace_id)
    # The owner's workspace may keep using the keys in .env; everyone else only gets their own.
    keys = {} if workspace and workspace.uses_env_keys else {name: "" for name in SECRET_NAMES}
    for row in db.scalars(select(m.WorkspaceSecret).where(m.WorkspaceSecret.workspace_id == workspace_id)):
        if row.name in SECRET_NAMES:
            keys[row.name] = decrypt(row.value)
    return keys


def bind_channel(db, channel: m.Channel) -> m.Channel:
    """Scope this session (and the AI keys used on this thread) to the channel's workspace."""
    db.info["workspace_id"] = channel.workspace_id
    db.info["channel_id"] = channel.id
    _keys.set(_load_keys(db, channel.workspace_id))
    workspace = db.get(m.Workspace, channel.workspace_id)
    _routes.set(dict(channel.ai_routes or {}) if workspace and workspace.uses_env_keys else None)
    return channel


def bind_channel_id(db, channel_id) -> m.Channel | None:
    db.info.pop("workspace_id", None)
    channel = db.get(m.Channel, channel_id)
    return bind_channel(db, channel) if channel else None


def bind_workspace(db, workspace_id) -> None:
    db.info["workspace_id"] = workspace_id
    db.info.pop("channel_id", None)
    _keys.set(_load_keys(db, workspace_id))
    _routes.set(None)


def unbind(db) -> None:
    db.info.pop("workspace_id", None)
    db.info.pop("channel_id", None)
    _keys.set(None)
    _routes.set(None)


_BY_CHANNEL = (
    m.ContentProfile, m.TrendSource, m.OAuthCredential, m.TrendSnapshot, m.TrendItem, m.TopicIdea, m.Category,
    m.ContentTemplate, m.StoryGenerationRun, m.Story, m.Script, m.ScriptDraftRun, m.Episode, m.PublishingJob,
    m.VideoAnalytics, m.AIRecommendation, m.APIUsage, m.Character, m.PerformanceRollup, m.AutomationRun, m.Series,
    m.SocialAccount, m.SocialPost,
)


@event.listens_for(Session, "do_orm_execute")
def _scope_to_workspace(state) -> None:
    workspace_id = state.session.info.get("workspace_id")
    if workspace_id is None or state.execution_options.get("all_workspaces"):
        return
    if not (state.is_select or state.is_update or state.is_delete) or state.is_column_load:
        return
    # Core tables here so the criteria are not filtered again.
    channels = select(m.Channel.__table__.c.id).where(m.Channel.__table__.c.workspace_id == workspace_id)
    episodes = select(m.Episode.__table__.c.id).where(m.Episode.__table__.c.channel_id.in_(channels))
    topics = select(m.TopicIdea.__table__.c.id).where(m.TopicIdea.__table__.c.channel_id.in_(channels))
    criteria = [(m.Channel, m.Channel.workspace_id == workspace_id)]
    criteria += [(model, model.channel_id.in_(channels)) for model in _BY_CHANNEL]
    criteria += [(model, model.episode_id.in_(episodes)) for model in (m.Asset, m.SceneRender)]
    criteria += [(model, model.topic_id.in_(topics)) for model in (m.TopicScore, m.TopicCategory)]
    criteria.append((m.SystemAlert, or_(m.SystemAlert.channel_id.is_(None), m.SystemAlert.channel_id.in_(channels))))
    state.statement = state.statement.options(
        *[with_loader_criteria(model, clause, include_aliases=True) for model, clause in criteria]
    )
