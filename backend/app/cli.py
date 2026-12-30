"""Create or update the administrator account.

    MF_ADMIN_PASSWORD=... python -m app.cli create-admin --email a@b.com --name "Full Name" --phone +91...

The password comes from the environment or a prompt, so it is never written to a file.
"""

import argparse
import getpass
import os
import uuid

from sqlalchemy import select

from app.core.db import get_session, init_engine
from app.core.passwords import hash_password
from app.core.tenant import bind_channel
from app.models import Channel, Membership, OAuthCredential, User, Workspace
from app.modules.identity import service as identity


def create_admin(db, *, email: str, password: str, name: str, phone: str, made_for_kids: bool | None = None) -> User:
    identity.check_password(password)
    email = identity.normalize_email(email)
    user = db.scalars(select(User).where(User.email == email)).first()
    if user is None:
        user = identity.create_user(db, email=email, password=password, full_name=name, phone=phone, is_admin=True)
    else:
        user.password_hash, user.is_admin, user.is_active = hash_password(password), True, True
        user.token_version += 1

    membership = db.scalars(select(Membership).where(Membership.user_id == user.id)).first()
    if membership is None:
        # Adopt the workspace the migration created for the data that already existed.
        taken = select(Membership.workspace_id)
        workspace = db.scalars(
            select(Workspace).where(Workspace.id.not_in(taken)).order_by(Workspace.created_at.asc())
        ).first()
        if workspace is None:
            workspace = identity.create_workspace(db, user)
        else:
            workspace.name = f"{user.full_name}'s workspace"[:200]
            db.add(Membership(workspace_id=workspace.id, user_id=user.id, role="owner"))
    else:
        workspace = db.get(Workspace, membership.workspace_id)
    workspace.uses_env_keys = True

    channel = db.scalars(select(Channel).where(Channel.workspace_id == workspace.id)).first()
    if channel is not None:
        bind_channel(db, channel)
        if made_for_kids is not None:
            channel.made_for_kids = made_for_kids
        # Re-save tokens written before encryption so they are no longer stored as plain text.
        for row in db.scalars(select(OAuthCredential).where(OAuthCredential.channel_id == channel.id)):
            access, refresh = row.access_token, row.refresh_token
            row.access_token, row.refresh_token = "", None
            db.flush()
            row.access_token, row.refresh_token = access, refresh
    db.commit()
    return user


def _cleanup(args) -> None:
    import json

    from app.core.tenant import bind_channel_id
    from app.modules.ops.backup import backup_database
    from app.modules.ops.cleanup import apply_report, build_report

    with get_session() as db:
        channels = db.scalars(select(Channel)).all()
        reports = []
        for channel in channels:
            bind_channel_id(db, channel.id)
            if args.command == "cleanup-apply":
                if str(channel.id) != args.channel:
                    continue
                print("Backing up the database first...")
                print(backup_database())
                print(apply_report(db, channel.id, args.confirm, include_pending=args.include_pending,
                                   keep_series=tuple(args.keep_series)))
                return
            report = build_report(db, channel.id, include_pending=args.include_pending,
                                  keep_series=tuple(args.keep_series)).as_dict()
            report["channel_name"] = channel.name
            reports.append(report)
        if args.command == "cleanup-apply":
            raise SystemExit("No channel with that id")
    from app.modules.ops.evaluation import eval_root

    out = eval_root().parent / "cleanup-report.json"
    out.write_text(json.dumps(reports, ensure_ascii=False, indent=2), encoding="utf-8")
    for report in reports:
        keep = report["keep"]
        print(f"\nChannel {report['channel_name']} ({report['channel_id']})")
        print(f"  keep: {len(keep['published_episodes'])} published episodes, {keep['scripts']} scripts, "
              f"{keep['stories']} stories, {keep['topics']} topics")
        for item in report["pending_review"]:
            print(f"  waiting to publish ({'kept' if item['kept'] else 'REMOVED'}): episode {item['id']} [{item['state']}]")
        print("  remove: " + ", ".join(f"{n} {name}" for name, n in report["remove"].items()))
        print(f"  files: {report['files']} ({report['file_mb']} MB)")
        print(f"  to apply: python -m app.cli cleanup-apply --channel {report['channel_id']} --confirm {report['confirmation_code']}"
              + (" --include-pending" if args.include_pending else "")
              + "".join(f" --keep-series {value}" for value in args.keep_series))
    print(f"\nFull report (every id and file): {out}")


def _eval(args) -> None:
    import json
    import uuid as _uuid

    from app.core.tenant import bind_channel_id
    from app.models import Script
    from app.modules.ops.evaluation import compare_runs, load_testset, run_eval, save_testset

    if args.command == "eval-compare":
        for row in compare_runs():
            print(row)
        return
    if args.set:
        print(f"Test set saved: {save_testset(args.scripts)}")
    ids = args.scripts or load_testset()
    with get_session() as db:
        by_channel: dict = {}
        for raw in ids:
            script = db.get(Script, _uuid.UUID(raw))
            if script is not None:
                by_channel.setdefault(script.channel_id, []).append(raw)
        for channel_id, chunk in by_channel.items():
            bind_channel_id(db, channel_id)
            result = run_eval(db, chunk, label=args.label)
            print(json.dumps(result, ensure_ascii=False, indent=2))


def _eval_llm(args) -> None:
    import uuid as _uuid
    from pathlib import Path

    from sqlalchemy import func

    from app.core.config import get_settings
    from app.integrations.llm import maybe_llm
    from app.integrations.ollama import OllamaLLM
    from app.models import Script
    from app.modules.ops.llm_eval import run_eval

    settings = get_settings()
    with get_session() as db:
        channel_id = _uuid.UUID(args.channel) if args.channel else db.scalar(
            select(Script.channel_id).group_by(Script.channel_id).order_by(func.count().desc()).limit(1))
        channel = bind_channel(db, db.get(Channel, channel_id))
        models = {name: maybe_llm("script.write") if name == "cloud" else OllamaLLM(name)
                  for name in args.models or [settings.local_llm_model]}
        out = Path(args.out) if args.out else settings.storage_path / "evals" / "llm"
        run_eval(db, channel, models, count=args.count, out=out)
        print(f"Read {out / 'blind-test.md'} first, then answer-key.json")


def main() -> None:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    admin = sub.add_parser("create-admin")
    admin.add_argument("--email", required=True)
    admin.add_argument("--name", required=True)
    admin.add_argument("--phone", required=True)
    admin.add_argument("--made-for-kids", action="store_true", default=None, help="declare the channel as made for kids")
    report = sub.add_parser("cleanup-report", help="dry run: what a fresh start would remove and keep")
    report.add_argument("--include-pending", action="store_true", help="also remove finished videos waiting to publish")
    report.add_argument("--keep-series", action="append", default=[], help="series id whose open topics and approved stories stay")
    apply = sub.add_parser("cleanup-apply", help="remove what the dry run listed (backs up first)")
    apply.add_argument("--channel", required=True)
    apply.add_argument("--confirm", required=True, help="the confirmation code from cleanup-report")
    apply.add_argument("--include-pending", action="store_true")
    apply.add_argument("--keep-series", action="append", default=[])
    ev = sub.add_parser("eval-render", help="storyboard and video contact sheets for the test set")
    ev.add_argument("--scripts", nargs="*", default=[], help="script ids (default: the saved test set)")
    ev.add_argument("--set", action="store_true", help="save --scripts as the test set")
    ev.add_argument("--label", default="")
    writers = sub.add_parser("eval-llm", help="write saved stories again with other models and compare them blind")
    writers.add_argument("--models", nargs="+", default=[], help="Ollama models, or 'cloud' (default: LOCAL_LLM_MODEL)")
    writers.add_argument("--count", type=int, default=5)
    writers.add_argument("--channel", default="", help="channel id (default: the one with the most scripts)")
    writers.add_argument("--out", default="", help="folder for the report (default: storage/evals/llm)")
    sub.add_parser("eval-compare", help="average human rating per test-set run")
    music = sub.add_parser("make-music", help="generate original background music per mood (no licence needed)")
    music.add_argument("--per-mood", type=int, default=3)
    audio = sub.add_parser("audio-check", help="music and sound files per folder, and files without a licence entry")
    audio.add_argument("--write-template", action="store_true", help="add empty licence entries to fill in")
    reprice = sub.add_parser("reprice-usage", help="correct past Gemini costs logged at old rates (dry run without --apply)")
    reprice.add_argument("--apply", action="store_true")
    jungle = sub.add_parser("jungle-song", help="put a jungle band song (a sheet in jungle_band/songs) into the portal and make its video")
    jungle.add_argument("song")
    jungle.add_argument("--mix", help="sound version (default: the one in the sheet)")
    concert = sub.add_parser("jungle-concert", help="put a jungle band concert (jungle_band/concerts) into the portal and make the long video")
    concert.add_argument("concert")
    race = sub.add_parser("anime-race", help="put an anime race (anime_race/races.py or a sheet in anime_race/stories) into the portal and make its video; again: the same episode")
    race.add_argument("race")
    story = sub.add_parser("block-story", help="put a long block-world story (block_world/stories) into the portal and make the video; again: new words, same episode")
    story.add_argument("story")
    sub.add_parser("audit-published", help="published videos whose title, description or tags name a franchise")
    sub.add_parser("audience-audit", help="videos whose 'made for kids' setting on YouTube differs from the platform's, "
                                          "and uploads the platform has no record of")
    args = parser.parse_args()
    init_engine()
    if args.command == "eval-llm":
        return _eval_llm(args)
    if args.command == "reprice-usage":
        from app.modules.costs.reprice import reprice

        with get_session() as db:
            result = reprice(db, apply=args.apply)
        for name, g in sorted(result["groups"].items(), key=lambda kv: -kv[1]["after"]):
            print(f"  {name:<20} {g['rows']:>5} rows  ${g['before']:.4f} -> ${g['after']:.4f}  ({g['how']})")
        print(f"{'Updated' if args.apply else 'Dry run'}: ${result['before']:.2f} -> ${result['after']:.2f}")
        return
    if args.command == "anime-race":
        from app.models import Episode, TopicIdea
        from app.modules.video_rendering.anime_race import episode as anime
        from app.modules.video_rendering.service import begin_render
        from app.modules.work.runner import run_here

        with get_session() as db:
            from app.models import Series

            home = db.scalars(select(Series).where(Series.name == anime.CAST_FROM)).first()
            if home is None:
                raise SystemExit(f"There is no show called {anime.CAST_FROM}: the race takes its cast and channel from it")
            channel = db.get(Channel, home.channel_id)
            bind_channel(db, channel)
            show = anime.show(db, channel)
            found = db.scalars(select(Episode).join(TopicIdea, TopicIdea.id == Episode.topic_id).where(
                TopicIdea.channel_id == channel.id, TopicIdea.cluster_key == f"anime-race-{args.race}")).first()
            made = str(begin_render(db, (found or anime.add_race(db, channel, show, args.race)).script_id).id)
        run_here("render", made)
        with get_session() as db:
            episode = db.get(Episode, uuid.UUID(made))
            print(made, episode.state, episode.error or "")
        return
    if args.command in ("jungle-song", "jungle-concert", "block-story"):
        from app.models import Series
        from app.modules.video_rendering.block_world import long as stories
        from app.modules.video_rendering.jungle_band.episode import SHOW, add_concert, add_song
        from app.modules.video_rendering.service import begin_render

        with get_session() as db:
            wanted = stories.SHOW if args.command == "block-story" else SHOW
            show = db.scalars(select(Series).where(Series.name == wanted)).first()
            if show is None:
                raise SystemExit(f"There is no show called {wanted}")
            channel = db.get(Channel, show.channel_id)
            bind_channel(db, channel)
            if args.command == "block-story":
                added = stories.add_story(db, channel, show, args.story)
            else:
                added = add_song(db, channel, show, args.song, args.mix) if args.command == "jungle-song" else add_concert(db, channel, show, args.concert)
            episode = begin_render(db, added.script_id)
            made = str(episode.id)
        from app.modules.work.runner import run_here

        run_here("render", made)  # in this window, and visible in the Control room
        with get_session() as db:
            from app.models import Episode

            episode = db.get(Episode, uuid.UUID(made))
            print(made, episode.state, episode.error or "")
        return
    if args.command == "audit-published":
        from app.modules.publishing.service import audit_published

        with get_session() as db:
            total = 0
            for channel in db.scalars(select(Channel)).all():
                bind_channel(db, channel)
                for item in audit_published(db, channel):
                    total += 1
                    print(f"{channel.name}: https://youtube.com/watch?v={item['youtube_video_id']}  {item['title']}")
                    for problem in item["problems"]:
                        print(f"    {problem}")
            print(f"{total} published video(s) need a new title, description or tags (change them in YouTube Studio).")
        return
    if args.command == "audience-audit":
        from googleapiclient.discovery import build

        from app.models import OAuthCredential
        from app.modules.publishing.audience import audience_audit
        from app.modules.publishing.oauth import load_credentials

        with get_session() as db:
            for channel in db.scalars(select(Channel)).all():
                if db.scalars(select(OAuthCredential).where(OAuthCredential.channel_id == channel.id)).first() is None:
                    continue
                bind_channel(db, channel)
                youtube = build("youtube", "v3", credentials=load_credentials(db, channel.id), cache_discovery=False)
                report = audience_audit(db, channel, youtube)
                print(f"{channel.name}: channel declared {'made for kids' if channel.made_for_kids else 'not made for kids'}")
                for item in report["mismatched"]:
                    shown = "made for kids" if item["on_youtube"] else "not made for kids"
                    print(f"  AUDIENCE  https://youtube.com/shorts/{item['youtube_video_id']}  YouTube: {shown}. "
                          f"{item['reason']}  {item['title']}")
                for item in report["untracked"]:
                    print(f"  UNTRACKED https://youtube.com/shorts/{item['youtube_video_id']}  {item['published_at']}  {item['title']}")
                for item in report["missing"]:
                    print(f"  GONE      {item['youtube_video_id']} is recorded here but not on YouTube (deleted or removed)")
                if not any(report.values()):
                    print("  Everything matches.")
        print("Change a video's audience in YouTube Studio: Content → the video → Audience.")
        return
    if args.command in ("cleanup-report", "cleanup-apply"):
        return _cleanup(args)
    if args.command in ("eval-render", "eval-compare"):
        return _eval(args)
    if args.command == "make-music":
        from app.core.config import get_settings
        from app.modules.video_rendering.music_gen import build_library

        settings = get_settings()
        written = build_library(settings.storage_path, settings.resolved_ffmpeg, per_mood=args.per_mood)
        print(f"Wrote {len(written)} track(s); all generated tracks are listed in audio-licenses.json")
        for rel in written:
            print(f"  {rel}")
        return
    if args.command == "audio-check":
        from app.core.config import get_settings
        from app.modules.video_rendering.audio_licences import add_template_entries, library_check

        root = get_settings().storage_path
        result = library_check(root)
        for group, n in sorted(result["counts"].items()):
            print(f"  {group}: {n} file(s)")
        if not result["counts"]:
            print("  No music or sound files yet (see docs/mac-setup.md, step 8).")
        print(f"Without a licence entry: {len(result['unlicensed'])}")
        for rel in result["unlicensed"][:40]:
            print(f"  {rel}")
        if args.write_template and result["unlicensed"]:
            added = add_template_entries(root, result["unlicensed"])
            print(f"Added {added} empty entries to {result['registry']}: fill in source and license.")
        return
    password = os.environ.get("MF_ADMIN_PASSWORD") or getpass.getpass("Password: ")
    with get_session() as db:
        user = create_admin(db, email=args.email, password=password, name=args.name, phone=args.phone,
                            made_for_kids=args.made_for_kids)
        print(f"Administrator ready: {user.email}")


if __name__ == "__main__":
    main()
