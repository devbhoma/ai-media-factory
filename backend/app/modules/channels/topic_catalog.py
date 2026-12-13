"""Suggested Shorts slate for the first channel.

Research can still add live topics. These rows are the default bank, and the
first ten are the ones to draft before the rest of the list.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import select

from app.core.time import utcnow
from app.models import Channel, ContentProfile, TopicIdea
from app.modules.channels.defaults import DEFAULT_KEYWORDS, DEFAULT_SERIES, LEGACY_KEYWORDS, LEGACY_SERIES

_SLUG = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True)
class CatalogTopic:
    title: str
    series: str
    subcategory: str
    priority: int

    @property
    def cluster_key(self) -> str:
        slug = _SLUG.sub("-", self.title.lower()).strip("-")
        return f"catalog-{slug}"[:180]


def _group(series: str, subcategory: str, titles: list[str]) -> list[tuple[str, str, str]]:
    return [(title, series, subcategory) for title in titles]


_ROWS: list[tuple[str, str, str]] = []
_ROWS += _group(
    "what_if",
    "What if",
    [
        "What If Earth Stopped Rotating for 5 Seconds?",
        "What If Gravity Suddenly Disappeared?",
        "What If Animals Could Talk?",
        "What If Humans Never Needed Sleep?",
        "What If Dinosaurs Returned Today?",
        "What If You Woke Up Invisible?",
        "What If Your Phone Could Talk?",
        "What If Everyone Became a Millionaire?",
        "What If the Sun Disappeared for 24 Hours?",
        "What If Humans Could Live Underwater?",
        "What If You Could Travel Through Time?",
        "What If Earth Had Two Moons?",
        "What If All the Oceans Disappeared?",
        "What If You Were the Last Person on Earth?",
        "What If AI Controlled the Entire World?",
        "What If Humans Could Read Minds?",
        "What If You Could Stop Time?",
        "What If the Moon Disappeared?",
        "What If Every Human Had Superpowers?",
        "What If Earth Became 10 Times Bigger?",
    ],
)
_ROWS += _group(
    "ai_comedy",
    "Funny AI animation",
    [
        "The Monkey Who Outsmarted Everyone",
        "The World's Most Unlucky Robot",
        "When Cats Start Acting Like Humans",
        "A Robot Tries to Understand Love",
        "The Lazy Superhero",
        "When Animals Go to School",
        "The Cat Who Became a Millionaire",
        "A Monkey Becomes a CEO",
        "The World's Funniest Cooking Competition",
        "When AI Becomes Your Best Friend",
        "The Dog Who Thinks He's Human",
        "A Robot's First Day at Work",
        "When Animals Become Doctors",
        "The Smartest Baby in the World",
        "The World's Worst Detective",
        "A Cat Opens a Restaurant",
        "When Robots Become Parents",
        "The Monkey Who Became a Police Officer",
        "The World's Most Confused Alien",
        "When Your Pet Becomes Your Boss",
    ],
)
_ROWS += _group(
    "science_facts",
    "Science and facts",
    [
        "5 Strange Facts That Sound Fake but Are True",
        "What Happens If You Fall Into a Black Hole?",
        "Why Is Space Completely Silent?",
        "What Is the Deepest Place on Earth?",
        "5 Animals With Incredible Abilities",
        "What Happens Inside Your Brain When You Sleep?",
        "Why Can't We See Stars During the Day?",
        "The Most Mysterious Places on Earth",
        "How Long Could You Survive on Different Planets?",
        "5 Things You Didn't Know About the Human Body",
        "What Happens If You Travel Faster Than Light?",
        "The World's Most Intelligent Animals",
        "Why Is the Ocean Blue?",
        "How Do Astronauts Sleep in Space?",
        "What Is Dark Matter?",
        "5 Incredible Facts About the Universe",
        "The Strangest Creatures Found in the Ocean",
        "How Powerful Is the Human Brain?",
        "What Happens Inside a Volcano?",
        "How Do Black Holes Form?",
    ],
)
_ROWS += _group(
    "mystery",
    "Mystery",
    [
        "The Mystery of the Disappearing Island",
        "The Door That Appeared in the Middle of Nowhere",
        "The Village Where Nobody Sleeps",
        "The Strange Message From the Future",
        "The Last Train That Never Arrived",
        "A Mysterious Signal From Deep Space",
        "The House That Changed Every Night",
        "The Secret Hidden Beneath the Ocean",
        "The Boy Who Could Predict Tomorrow",
        "The Mystery of the Missing Shadow",
        "The Secret Room Nobody Could Open",
        "The Mysterious Person Who Never Aged",
        "The Island That Appeared Overnight",
        "The Strange Voice Coming From an Empty House",
        "The Man Who Disappeared From a Locked Room",
        "The Mysterious Lights in the Forest",
        "The Secret Behind the Abandoned City",
        "The Clock That Stopped at Midnight",
        "The Mysterious Footprints in the Snow",
        "The Last Message From Another Planet",
    ],
)
_ROWS += _group(
    "puzzles",
    "Puzzle",
    [
        "Can You Solve This Puzzle in 10 Seconds?",
        "Find the Different Emoji",
        "Which Shape Doesn't Belong?",
        "Guess the Object From Its Shadow",
        "Watch These Perfectly Satisfying Patterns",
        "Can You Spot the Hidden Animal?",
        "Choose the Correct Door",
        "Find the Hidden Number",
        "What Comes Next in This Pattern?",
        "Only 1% Can Solve This Challenge",
        "Find the Missing Piece",
        "Can You Spot the Difference?",
        "Guess the Logo in 5 Seconds",
        "Which Glass Fills First?",
        "Find the Hidden Face",
        "Solve This Tricky Math Puzzle",
        "Choose the Correct Path",
        "Guess the Country From Its Shape",
        "Find the Odd One Out",
        "Can You Escape This Puzzle?",
    ],
)
_ROWS += _group(
    "future",
    "Future world",
    [
        "A City in the Year 3000",
        "What Will Homes Look Like in 100 Years?",
        "How Will We Travel in 2100?",
        "A World Without Money",
        "What If Humans Lived on Mars?",
        "The Future of Robots and Humans",
        "A School Run Entirely by AI",
        "What Would Earth Look Like in 1,000 Years?",
        "A World Where Everyone Has Superpowers",
        "The World's First Floating City",
        "What Will Cars Look Like in 2200?",
        "A World Without the Internet",
        "What If Humans Built Cities in Space?",
        "The Future of Artificial Intelligence",
        "What Will Restaurants Look Like in 2100?",
        "A World Where Robots Do Every Job",
        "What If We Discovered Another Earth?",
        "The World's First Underwater Country",
        "How Will Humans Live in the Future?",
        "What If We Could Upload Our Memories?",
    ],
)
_ROWS += _group(
    "gaming",
    "Funny gaming moment",
    [
        "When a Noob Becomes a Pro",
        "Funniest Gaming Fails Ever",
        "When Your Teammate Has No Brain",
        "The Unluckiest Gamer in the World",
        "When You Play Games at 3 AM",
        "Noob vs Pro vs Hacker",
        "When Your Mom Calls During a Boss Fight",
        "The Most Unexpected Victory",
        "When Lag Destroys Your Game",
        "Every Gamer's Worst Nightmare",
        "When a Noob Finds a Secret Weapon",
        "The Funniest Rage Quit Ever",
        "When Your Friend Steals Your Loot",
        "Gaming With the Worst Teammate",
        "When the Final Boss Is Too Easy",
    ],
)
_ROWS += _group(
    "gaming",
    "Gaming challenge",
    [
        "Can You Survive 100 Days in Minecraft?",
        "Survive Without Jumping",
        "Only One Life Challenge",
        "Can You Win Using the Worst Weapon?",
        "Noob Tries a Pro-Level Challenge",
        "Survive on One Block",
        "Build a Secret Base in 60 Seconds",
        "Can You Escape This Impossible Map?",
        "Last Player to Leave Wins",
        "Complete the Game Without Taking Damage",
        "Can You Survive Without Food?",
        "Win Without Using Any Weapons",
        "Survive 24 Hours in a Haunted Map",
        "Can You Finish the Game Blindfolded?",
        "One Player vs 100 Enemies",
    ],
)
_ROWS += _group(
    "gaming",
    "Minecraft and sandbox",
    [
        "100 Days of Minecraft Survival",
        "What Happens If You Build a Secret Underground City?",
        "Surviving 100 Nights With Zombies",
        "Noob Builds a Secret Base",
        "The Most Dangerous Minecraft Seed",
        "Can You Escape This Minecraft Prison?",
        "Minecraft But Everything Is Random",
        "What If Villagers Controlled the World?",
        "Survive on a Tiny Island",
        "Minecraft's Funniest Moments",
        "Building the Biggest House in Minecraft",
        "Surviving in a World Without Trees",
        "Minecraft But You Cannot Touch Grass",
        "The Secret Minecraft Village",
        "Building a Hidden Underground Kingdom",
    ],
)
_ROWS += _group(
    "gaming",
    "Gaming story",
    [
        "The Noob Who Became a Gaming Legend",
        "The Last Player Alive",
        "A Gamer Gets Trapped Inside a Video Game",
        "The NPC Who Became Self-Aware",
        "The Secret Life of Video Game Characters",
        "When Game Characters Escape Their World",
        "A Robot Plays Minecraft for the First Time",
        "The World's Most Powerful Gaming Character",
        "What If Video Game Villains Became Heroes?",
        "The Final Boss Has a Secret",
        "The Game Character Who Refused to Die",
        "When an NPC Becomes the Main Character",
        "The Gamer Who Discovered a Hidden World",
        "The Secret Behind the Final Level",
        "A Video Game That Predicts the Future",
    ],
)
_ROWS += _group(
    "gaming",
    "Gaming facts",
    [
        "5 Games That Changed the Gaming Industry",
        "The Most Difficult Video Game Challenges",
        "Noob vs Pro: Who Wins?",
        "Secrets Hidden Inside Popular Games",
        "5 Gaming Easter Eggs You Probably Missed",
        "How Realistic Can Video Games Become?",
        "The Most Expensive Gaming Setups",
        "What Happens When You Reach the Edge of a Game?",
        "The Evolution of Video Game Graphics",
        "5 Gaming Myths Tested",
        "The Most Powerful Video Game Characters",
        "The Rarest Items in Gaming History",
        "5 Hidden Secrets in Minecraft",
        "The Biggest Open-World Games",
        "How Video Games Are Made",
    ],
)

# Draft these before the rest of the bank. The shortened facts line maps to the full title.
PRIORITY_ORDER = [
    "What If Earth Stopped Rotating for 5 Seconds?",
    "What If Animals Could Talk?",
    "The Monkey Who Outsmarted Everyone",
    "What Happens If You Fall Into a Black Hole?",
    "What If Gravity Suddenly Disappeared?",
    "The World's Most Unlucky Robot",
    "5 Strange Facts That Sound Fake but Are True",
    "What If Dinosaurs Returned Today?",
    "The Mystery of the Disappearing Island",
    "What If Your Phone Could Talk?",
]
_PRIORITY = {title: index + 1 for index, title in enumerate(PRIORITY_ORDER)}

TOPIC_CATALOG: list[CatalogTopic] = [
    CatalogTopic(title, series, subcategory, _PRIORITY.get(title, 0))
    for title, series, subcategory in _ROWS
]


def catalog_angle(item: CatalogTopic) -> str:
    note = " Recommended early video." if item.priority else ""
    franchise = ""
    if "minecraft" in item.title.lower():
        franchise = " Naming Minecraft in the script is blocked by the copyright check, so retitle it before drafting."
    return (
        f"{item.subcategory}. An original short that uses \"{item.title}\" as the premise, "
        "then shows one concrete beat and a twist. Do not copy an existing video."
        f"{note}{franchise}"
    )[:1000]


# Catalog ideas are an evergreen backlog, not evidence of demand. They score below the default
# auto-accept threshold (75) so live trends win; automation falls back to them only when research is thin.
CATALOG_BASE_SCORE = 60.0


def catalog_score(item: CatalogTopic) -> tuple[float, dict]:
    total = CATALOG_BASE_SCORE + (max(0, 10 - item.priority) if item.priority else 0)
    feasibility = 6.0 if "minecraft" in item.title.lower() else 13.0
    decision = "hard_to_produce" if feasibility <= 6 else "backlog"
    breakdown = {
        "momentum": 0.0,
        "audience_interest": 18.0,
        "competition": 12.0,
        "originality": 14.0,
        "feasibility": feasibility,
        "total": total,
        "decision": decision,
        "source": "catalog",
        "catalog_title": item.title,
    }
    return total, breakdown


def _sync_channel_defaults(db, channel: Channel) -> None:
    if list(channel.seed_keywords or []) == LEGACY_KEYWORDS:
        channel.seed_keywords = list(DEFAULT_KEYWORDS)
    # Franchise keywords spend YouTube search quota on topics the copyright check then blocks.
    keywords = list(channel.seed_keywords or [])
    if "minecraft survival story" in keywords:
        channel.seed_keywords = ["survival challenge story" if k == "minecraft survival story" else k for k in keywords]
    profile = db.scalars(select(ContentProfile).where(ContentProfile.channel_id == channel.id)).first()
    if profile is not None and list(profile.series or []) == LEGACY_SERIES:
        profile.series = list(DEFAULT_SERIES)
        profile.updated_at = utcnow()


def ensure_topic_catalog(db, channel: Channel | None = None) -> int:
    """Insert any missing catalog topics. Returns how many new rows were added."""

    if channel is None:
        channel = db.scalars(select(Channel).order_by(Channel.created_at.asc())).first()
    if channel is None:
        return 0
    _sync_channel_defaults(db, channel)
    existing = {
        topic.cluster_key: topic
        for topic in db.scalars(select(TopicIdea).where(TopicIdea.channel_id == channel.id)).all()
    }
    now = utcnow()
    added = 0
    for item in TOPIC_CATALOG:
        total, breakdown = catalog_score(item)
        angle = catalog_angle(item)
        current = existing.get(item.cluster_key)
        if current is None:
            status = "accepted" if item.priority else "new"
            db.add(
                TopicIdea(
                    channel_id=channel.id,
                    cluster_key=item.cluster_key,
                    title=item.title,
                    angle=angle,
                    series=item.series,
                    format_hint="short",
                    status=status,
                    source_urls=[],
                    latest_score=total,
                    latest_breakdown=breakdown,
                    first_seen_at=now,
                    last_seen_at=now,
                )
            )
            added += 1
            continue
        previous = current.latest_breakdown or {}
        # Only refresh untouched catalog rows: never overwrite operator edits or research-matched scores.
        untouched = previous.get("source") == "catalog" and current.title == previous.get("catalog_title", current.title)
        if current.status == "new" and untouched:
            current.title = item.title
            current.series = item.series
            current.angle = angle
            current.latest_score = total
            current.latest_breakdown = breakdown
            current.format_hint = "short"
            current.last_seen_at = now
    db.commit()
    return added
