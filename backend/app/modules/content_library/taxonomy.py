"""Seed taxonomy. Loaded into the categories table once; after that the database is the source of truth."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

MASTER_TAXONOMY = """
1. Gaming & Game-inspired Stories
  - Racing & Vehicle Games
    - Car Racing
      - Street Racing
      - Drag Racing
      - Drift Racing
      - Off-road Racing
      - Rally Racing
      - Formula Racing
      - Mountain Racing
    - Car Adventures
      - Police Chase
      - Car Stunts
      - Monster Trucks
      - Impossible Tracks
      - Car Transformation
      - Car Destruction
    - Motorcycle Games
      - Bike Racing
      - Dirt Bikes
      - Bike Stunts
    - Heavy Vehicles
      - Truck Simulation
      - Bus Simulation
      - Construction Vehicles
      - Tractor Games
    - Flight & Water
      - Airplane Simulation
      - Helicopters
      - Boat Racing
      - Submarine Adventures
  - Action Games
    - Shooters
      - First-person
      - Third-person
      - Sci-fi Shooters
      - Battle Royale
    - Fighting
      - Martial Arts
      - Robot Battles
      - Monster Battles
    - Platformers
      - Obstacle Courses
      - Parkour
      - Side-scrolling
    - Stealth
      - Escape Missions
      - Spy Adventures
  - Survival Games
    - Zombie Survival
    - Island Survival
    - Forest Survival
    - Desert Survival
    - Ocean Survival
    - Space Survival
    - Crafting & Building
  - Sandbox & Open World
    - Minecraft-inspired
      - Block Building
      - Survival Challenges
      - Village Adventures
      - Underground Exploration
    - Open World
      - City Exploration
      - Hidden Locations
      - Adventure Missions
    - Physics Sandbox
      - Destruction Experiments
      - Ragdoll Challenges
  - Simulation Games
    - Life Sims
    - Cozy Sims
    - Farming
    - City Building
    - Business Management
    - Hospital Simulation
    - Restaurant Simulation
    - Airport Management
  - Strategy Games
    - Tower Defense
    - Real-time Strategy
    - Turn-based Strategy
    - Resource Management
    - Kingdom Building
  - Puzzle Games
    - Logic Games
    - Word Games
    - Trivia
    - Match-3
    - Escape Rooms
    - Physics Puzzles
  - Casual Games
    - Endless Runners
    - Idle Games
    - Obstacle Challenges
    - Arcade Games
    - Rhythm Games
  - Sports Games
    - Cricket
    - Football
    - Basketball
    - Tennis
    - Golf
    - Extreme Sports
  - Role-playing & Adventure
    - Fantasy RPG
    - Dungeon Exploration
    - Treasure Hunting
    - Hero Adventures
    - Visual Novels
    - Interactive Fiction
2. AI Comedy & Humor
  - AI Characters
    - Funny Robots
    - AI vs Humans
    - AI Misunderstandings
    - Robot Families
    - AI Assistants Gone Wrong
  - Animal Comedy
    - Talking Animals
    - Funny Pets
    - Wild Animal Comedy
    - Animal Friendships
    - Animal Jobs
  - Talking Objects
    - Talking Food
    - Talking Vehicles
    - Talking Furniture
    - Talking Gadgets
    - Talking Household Objects
  - Everyday Comedy
    - Office Comedy
    - School Comedy
    - Family Comedy
    - Relationship Comedy
    - Shopping Comedy
    - Travel Comedy
  - Comedy Formats
    - Expectation vs Reality
    - Unexpected Endings
    - Absurd Comedy
    - Parody
    - Situational Comedy
    - Silent Comedy
    - Physical Comedy
3. Science & Education
  - Space & Astronomy
    - Solar System
      - Sun
      - Earth
      - Moon
      - Mars
      - Jupiter
      - Saturn
      - Other Planets
    - Deep Space
      - Black Holes
      - Galaxies
      - Nebulae
      - Neutron Stars
      - Supernovae
    - Space Exploration
      - Rockets
      - Satellites
      - Space Stations
      - Moon Missions
      - Mars Missions
  - Physics
    - Gravity
    - Motion
    - Energy
    - Electricity
    - Magnetism
    - Light
    - Sound
    - Quantum Physics
  - Chemistry
    - Elements
    - Chemical Reactions
    - Everyday Chemistry
    - Materials
    - Safe Experiments
  - Biology
    - Human Body
      - Brain
      - Heart
      - Digestive System
      - Immune System
      - Senses
    - Plants
      - Growth
      - Photosynthesis
      - Unusual Plants
    - Microorganisms
      - Bacteria
      - Viruses
      - Fungi
    - Evolution
      - Adaptation
      - Natural Selection
      - Extinct Species
  - Earth Science
    - Volcanoes
    - Earthquakes
    - Mountains
    - Weather
    - Climate
    - Geology
    - Natural Resources
  - Mathematics
    - Numbers
    - Geometry
    - Probability
    - Patterns
    - Mental Mathematics
  - Engineering
    - Mechanical
    - Electrical
    - Civil
    - Aerospace
    - Robotics
    - Computer Engineering
4. Mystery & Unexplained
  - Historical Mysteries
    - Lost Civilizations
    - Ancient Structures
    - Missing Artifacts
    - Undeciphered Languages
  - Space Mysteries
    - Extraterrestrial Life
    - Dark Matter
    - Dark Energy
    - Unusual Signals
    - Unknown Planets
  - Ocean Mysteries
    - Deep-sea Creatures
    - Sunken Cities
    - Shipwrecks
    - Unexplored Oceans
  - Detective Fiction
    - Missing Objects
    - Hidden Clues
    - Secret Rooms
    - Unsolved Fictional Cases
  - Unexplained Phenomena
    - Strange Sounds
    - Unusual Lights
    - Mysterious Locations
    - Documented Natural Phenomena
  - Supernatural Fiction
    - Ghost Stories
    - Haunted Houses
    - Urban Legends
    - Mythical Encounters
5. Puzzles & Brain Challenges
  - Logic Puzzles
    - Pattern Recognition
    - Number Sequences
    - Deduction
    - Arrangement Puzzles
  - Visual Puzzles
    - Spot the Difference
    - Hidden Objects
    - Optical Illusions
    - Find the Odd One Out
  - Riddles
    - Funny Riddles
    - Tricky Riddles
    - Mystery Riddles
    - Mathematical Riddles
  - Memory Challenges
    - Picture Memory
    - Sequence Memory
    - Color Memory
  - Interactive Quizzes
    - Guess the Animal
    - Guess the Country
    - Guess the Logo
    - Guess the Sound
    - Guess the Movie
    - General Knowledge
  - Decision Challenges
    - Choose a Door
    - Find the Correct Path
    - Survival Choices
    - Solve the Mystery
6. Future Worlds & Science Fiction
  - Future Cities
    - Floating Cities
    - Underwater Cities
    - Space Cities
    - Underground Cities
    - Smart Cities
  - Future Transportation
    - Flying Cars
    - Hyperloop
    - Autonomous Vehicles
    - Space Travel
    - Teleportation Fiction
  - Future Technology
    - Advanced AI
    - Humanoid Robots
    - Nanotechnology
    - Holograms
    - Brain-computer Interfaces
  - Space Civilizations
    - Mars Colonies
    - Moon Bases
    - Interstellar Travel
    - Alien Societies
    - Space Stations
  - Alternative Futures
    - Cyberpunk
    - Solarpunk
    - Post-apocalyptic Worlds
    - Robot Societies
    - Human-AI Coexistence
  - Future Lifestyle
    - Future Schools
    - Future Homes
    - Future Jobs
    - Future Food
    - Future Hospitals
7. Strange & Amazing Facts
  - Animal Facts
    - Rare Animals
    - Unusual Abilities
    - Animal Intelligence
    - Animal Records
  - Human Facts
    - Brain Facts
    - Body Facts
    - Psychology Facts
    - Human Records
  - Science Facts
    - Strange Physics
    - Unexpected Chemistry
    - Space Facts
    - Microscopic Worlds
  - Geographical Facts
    - Unusual Countries
    - Remote Islands
    - Extreme Locations
    - Hidden Places
  - Historical Facts
    - Strange Traditions
    - Unexpected Discoveries
    - Unusual Inventions
  - Amazing Comparisons
    - Size Comparisons
    - Speed Comparisons
    - Strength Comparisons
    - Distance Comparisons
    - Age Comparisons
8. What If & Hypothetical Scenarios
  - Earth Scenarios
    - No Gravity
    - No Moon
    - Two Suns
    - Earth Stops Rotating
    - Entire Earth Covered in Water
  - Human Scenarios
    - Humans Could Fly
    - Humans Could Breathe Underwater
    - Humans Became Tiny
    - Humans Could Read Minds
    - Humans Never Slept
  - Animal Scenarios
    - Animals Could Talk
    - Dinosaurs Returned
    - Animals Ruled Earth
    - Insects Became Giant
  - Technology Scenarios
    - Internet Disappeared
    - Robots Ran Cities
    - Time Machines Existed
    - Teleportation Became Possible
  - Space Scenarios
    - Life on Mars
    - Alien Contact
    - Earth Had Rings
    - Living Inside a Space Station
  - Alternative History
    - Different Inventions
    - Ancient Modern Technology
    - Alternative Civilizations
9. Funny & Relatable Situations
  - Daily Life
    - Morning Routines
    - Cooking Fails
    - Shopping Fails
    - Cleaning Problems
    - Technology Problems
  - School Life
    - Funny Teachers
    - Homework
    - Exams
    - Classroom Situations
    - School Friends
  - Work Life
    - Office Meetings
    - Funny Bosses
    - Remote Working
    - Job Interviews
    - Workplace Mistakes
  - Family Life
    - Parents and Children
    - Siblings
    - Family Gatherings
    - Funny Grandparents
  - Social Situations
    - Awkward Moments
    - Misunderstandings
    - Friendship
    - Public Transport
    - Unexpected Encounters
10. Animals & Wildlife
  - Domestic Animals
    - Dogs
      - Funny Dogs
      - Dog Adventures
      - Dog Friendships
    - Cats
      - Funny Cats
      - Cat Adventures
      - Curious Cats
    - Birds
    - Rabbits
    - Farm Animals
  - Wild Animals
    - Big Cats
    - Elephants
    - Bears
    - Wolves
    - Monkeys
    - Reptiles
  - Marine Animals
    - Sharks
    - Whales
    - Dolphins
    - Octopuses
    - Deep-sea Creatures
  - Prehistoric Animals
    - Dinosaurs
    - Mammoths
    - Ancient Marine Reptiles
    - Extinct Birds
  - Animal Stories
    - Animal Friendships
    - Animal Rescue Fiction
    - Animal Adventures
    - Animal Families
    - Animal Heroes
  - Insects
    - Ant Colonies
    - Bees
    - Butterflies
    - Spiders
    - Unusual Insects
11. Fantasy & Adventure
  - Magical Worlds
    - Magic Schools
    - Enchanted Forests
    - Hidden Kingdoms
    - Magical Objects
  - Mythical Creatures
    - Dragons
    - Unicorns
    - Giants
    - Fairies
    - Phoenixes
  - Hero Adventures
    - Young Heroes
    - Unexpected Heroes
    - Team Adventures
    - Superpowers
  - Exploration
    - Lost Islands
    - Secret Caves
    - Ancient Temples
    - Hidden Treasure
  - Fantasy Kingdoms
    - Medieval Worlds
    - Sky Kingdoms
    - Underwater Kingdoms
    - Animal Kingdoms
  - Magical Journeys
    - Portals
    - Time Travel
    - Parallel Universes
    - Dream Worlds
12. Technology & Artificial Intelligence
  - Artificial Intelligence
    - AI Assistants
    - AI Agents
    - Generative AI
    - Machine Learning
    - Computer Vision
  - Robotics
    - Industrial Robots
    - Humanoid Robots
    - Home Robots
    - Space Robots
    - Animal Robots
  - Computers
    - Computer History
    - Processors
    - Operating Systems
    - Programming
    - Internet
  - Gadgets
    - Smartphones
    - Wearables
    - Smart Homes
    - Drones
    - Future Gadgets
  - Cybersecurity Education
    - Online Safety
    - Privacy
    - Password Security
    - Digital Scams Awareness
  - Emerging Technology
    - Quantum Computing
    - Virtual Reality
    - Augmented Reality
    - 3D Printing
    - Blockchain
13. History & Civilizations
  - Ancient History
    - Ancient India
    - Ancient Egypt
    - Ancient Greece
    - Ancient Rome
    - Ancient China
    - Mesopotamia
  - Medieval History
    - Castles
    - Kingdoms
    - Trade Routes
    - Medieval Daily Life
  - Modern History
    - Industrial Revolution
    - Scientific Revolution
    - Transportation History
    - Communication History
  - Historical Figures
    - Scientists
    - Inventors
    - Explorers
    - Artists
    - Leaders
  - Historical Lifestyle
    - Ancient Food
    - Ancient Clothing
    - Ancient Homes
    - Ancient Education
14. Geography & Travel
  - Countries
    - Asia
    - Europe
    - Africa
    - North America
    - South America
    - Oceania
  - Natural Wonders
    - Mountains
    - Waterfalls
    - Deserts
    - Forests
    - Caves
    - Islands
  - Cities
    - Historic Cities
    - Modern Cities
    - Unusual Cities
    - Abandoned Cities
  - Travel Adventures
    - Road Trips
    - Train Journeys
    - Island Exploration
    - Mountain Adventures
  - World Cultures
    - Festivals
    - Traditional Food
    - Architecture
    - Languages
    - Customs
15. Nature & Environment
  - Ecosystems
    - Rainforests
    - Deserts
    - Grasslands
    - Wetlands
    - Coral Reefs
  - Weather
    - Rain
    - Snow
    - Thunderstorms
    - Clouds
    - Rainbows
    - Extreme Weather
  - Natural Phenomena
    - Auroras
    - Geysers
    - Bioluminescence
    - Eclipses
    - Tides
  - Environmental Education
    - Renewable Energy
    - Recycling
    - Conservation
    - Water Resources
    - Sustainable Living
  - Plant Worlds
    - Giant Trees
    - Carnivorous Plants
    - Rare Flowers
    - Medicinal Plant Education
16. Food & Cooking
  - World Food
    - Indian
    - Italian
    - Chinese
    - Japanese
    - Mexican
    - Middle Eastern
  - Food Stories
    - Talking Food
    - Food Adventures
    - Food Origins
    - Funny Cooking
  - Cooking
    - Quick Recipes
    - Traditional Recipes
    - Desserts
    - Street Food
    - Creative Cooking
  - Food Science
    - Taste
    - Food Chemistry
    - Food Preservation
    - Fermentation
  - Food Comparisons
    - Small vs Giant Food
    - Traditional vs Modern
    - Unusual Food Combinations
17. Sports & Fitness
  - Team Sports
    - Cricket
    - Football
    - Basketball
    - Volleyball
    - Hockey
  - Individual Sports
    - Tennis
    - Swimming
    - Running
    - Cycling
    - Gymnastics
  - Motorsports
    - Formula Racing
    - Rally Racing
    - Motorcycle Racing
    - Kart Racing
  - Sports Stories
    - Underdog Stories
    - Teamwork
    - Comebacks
    - Funny Sports Moments
  - Fitness Education
    - Exercise Science
    - Mobility
    - Healthy Habits
    - Sports Recovery
18. Motivation & Life Lessons
  - Personal Growth
    - Discipline
    - Confidence
    - Consistency
    - Time Management
    - Learning
  - Inspirational Stories
    - Never Give Up
    - Small Beginnings
    - Overcoming Challenges
    - Unexpected Success
  - Moral Stories
    - Honesty
    - Kindness
    - Patience
    - Responsibility
    - Respect
  - Life Skills
    - Communication
    - Problem Solving
    - Decision Making
    - Teamwork
  - Emotional Intelligence
    - Empathy
    - Friendship
    - Managing Emotions
    - Self-awareness
19. Psychology & Human Behavior
  - Cognitive Psychology
    - Memory
    - Attention
    - Perception
    - Decision Making
    - Cognitive Biases
  - Social Psychology
    - Friendship
    - Group Behavior
    - Social Influence
    - Communication
  - Behavioral Science
    - Habits
    - Motivation
    - Procrastination
    - Learning Patterns
  - Emotions
    - Happiness
    - Fear
    - Curiosity
    - Surprise
    - Empathy
  - Psychology Experiments
    - Perception Demonstrations
    - Memory Demonstrations
    - Behavioral Explanations
20. Business & Money Education
  - Business Stories
    - Startup Stories
    - Company Origins
    - Innovation Stories
    - Business Lessons
  - Entrepreneurship
    - Business Ideas
    - Product Development
    - Marketing
    - Customer Experience
  - Financial Education
    - Saving
    - Budgeting
    - Compound Interest
    - Inflation
    - Banking Basics
  - Economics
    - Supply and Demand
    - Trade
    - Currencies
    - Global Markets
  - Career Education
    - Job Skills
    - Interviews
    - Career Growth
    - Productivity
21. Horror & Suspense Fiction
  - Atmospheric Horror
    - Haunted Locations
    - Dark Forests
    - Abandoned Buildings
    - Mysterious Sounds
  - Science Fiction Horror
    - Unknown Planets
    - Mysterious Robots
    - Space Stations
  - Monster Fiction
    - Shadow Creatures
    - Mythical Monsters
    - Unknown Creatures
  - Psychological Suspense
    - Strange Dreams
    - Time Loops
    - Parallel Worlds
    - Unreliable Reality
  - Short Thrillers
    - Unexpected Twists
    - Secret Messages
    - Mysterious Visitors
22. Mythology & Folklore
  - World Mythology
    - Indian Mythology
    - Greek Mythology
    - Norse Mythology
    - Egyptian Mythology
    - Japanese Mythology
  - Folklore
    - Indian Folktales
    - European Folktales
    - African Folktales
    - Asian Folktales
  - Legendary Creatures
    - Dragons
    - Sea Monsters
    - Forest Spirits
    - Legendary Birds
  - Traditional Stories
    - Fables
    - Legends
    - Parables
    - Folk Heroes
23. Machines & Engineering
  - Vehicles
    - Cars
    - Trains
    - Aircraft
    - Ships
    - Spacecraft
  - Heavy Machinery
    - Excavators
    - Cranes
    - Bulldozers
    - Mining Machines
    - Agricultural Machines
  - Infrastructure
    - Bridges
    - Tunnels
    - Dams
    - Skyscrapers
    - Railways
  - Manufacturing
    - Factory Automation
    - Assembly Lines
    - Robotic Manufacturing
    - Recycling Plants
  - Engineering Stories
    - Impossible Machines
    - Creative Inventions
    - Engineering Challenges
    - How Machines Work
24. Creative & Satisfying Content
  - Visual Satisfaction
    - Perfect Loops
    - Color Sorting
    - Pattern Formation
    - Symmetry
  - Physics Animation
    - Marble Runs
    - Domino Chains
    - Fluid Simulation
    - Particle Animation
  - Transformations
    - Object Transformation
    - Before and After
    - Shape Morphing
    - Color Transformation
  - Creative Art
    - Digital Art
    - Drawing
    - Pixel Art
    - Sculpture
    - Animated Art
  - Miniature Worlds
    - Tiny Cities
    - Miniature Factories
    - Tiny Kitchens
    - Miniature Landscapes
25. Comparisons & Rankings
  - Size Comparisons
    - Animals
    - Planets
    - Buildings
    - Vehicles
    - Machines
  - Speed Comparisons
    - Animals
    - Cars
    - Aircraft
    - Trains
    - Spacecraft
  - Strength Comparisons
    - Animals
    - Machines
    - Materials
    - Fictional Characters
  - Evolution Comparisons
    - Cars Over Time
    - Technology Over Time
    - Cities Over Time
    - Gaming Over Time
  - Extreme Comparisons
    - Smallest vs Largest
    - Oldest vs Newest
    - Cheapest vs Most Expensive
26. Inventions & Discoveries
  - Historical Inventions
    - Wheel
    - Printing
    - Electricity
    - Telephone
    - Computers
  - Accidental Discoveries
    - Scientific Discoveries
    - Food Discoveries
    - Material Discoveries
  - Modern Inventions
    - Robotics
    - Renewable Energy
    - Space Technology
    - Medical Technology
  - Fictional Inventions
    - Flying Shoes
    - Smart Clothing
    - Impossible Vehicles
    - Magical Machines
27. Original Cartoon Series
  - Animal Characters
    - Animal School
    - Animal City
    - Animal Detectives
    - Animal Racing
  - Robot Characters
    - Robot Family
    - Robot School
    - Robot Adventures
    - Robot Workshop
  - Vehicle Characters
    - Talking Cars
    - Truck Adventures
    - Train Friends
    - Airplane Adventures
  - Human Characters
    - Funny Neighbors
    - Adventure Friends
    - Young Inventors
    - Superhero Team
  - Fantasy Characters
    - Little Dragons
    - Friendly Monsters
    - Magical Friends
    - Space Explorers
28. Interactive & Audience Participation
  - Choose Your Adventure
    - Choose a Path
    - Choose a Vehicle
    - Choose a Power
    - Choose an Ending
  - Guessing Games
    - Guess the Character
    - Guess the Object
    - Guess the Ending
    - Guess the Shadow
  - Audience Challenges
    - Solve in 10 Seconds
    - Find the Mistake
    - Predict What Happens
    - Choose the Winner
  - Episodic Stories
    - Cliffhanger Stories
    - Multiple Endings
    - Audience-selected Adventures
29. Experiments & Simulations
  - Physics Simulations
    - Gravity
    - Collision
    - Friction
    - Fluid Dynamics
    - Balance
  - Vehicle Simulations
    - Obstacle Tracks
    - Hill Climbing
    - Vehicle Comparisons
    - Bridge Crossing
  - World Simulations
    - City Growth
    - Population Growth
    - Ecosystems
    - Planet Evolution
  - Hypothetical Experiments
    - Giant Objects
    - Tiny Worlds
    - Extreme Environments
    - Impossible Physics
  - Educational Demonstrations
    - Simple Machines
    - Energy Transfer
    - Magnetism
    - Light and Sound
30. Entertainment & Pop Culture
  - Entertainment Education
    - Movie-making
    - Animation History
    - Music History
    - Gaming History
  - Original Parodies
    - Superhero Parody
    - Science Fiction Parody
    - Gaming Parody
    - Everyday Life Parody
  - Behind the Scenes
    - Animation Creation
    - Visual Effects
    - Sound Design
    - Character Design
  - Internet Culture
    - Meme Explanations
    - Internet Trends
    - Viral Formats
    - Digital Culture
31. Lifestyle & Productivity
  - Daily Habits
    - Morning Habits
    - Evening Habits
    - Organization
    - Planning
  - Home & Living
    - Smart Homes
    - Home Organization
    - Creative Spaces
    - Minimalism
  - Learning
    - Study Techniques
    - Language Learning
    - Skill Development
    - Reading
  - Digital Productivity
    - Automation
    - Useful Tools
    - Time Saving
    - Digital Organization
32. Emotional & Heartwarming Stories
  - Friendship
    - Unexpected Friendship
    - Long-distance Friendship
    - Animal Friendship
  - Family
    - Family Reunions
    - Parent-child Stories
    - Sibling Stories
  - Kindness
    - Helping Strangers
    - Acts of Kindness
    - Community Stories
  - Hope & Courage
    - Second Chances
    - Overcoming Fear
    - Finding Courage
  - Silent Storytelling
    - Visual Emotional Stories
    - Music-led Stories
    - Wordless Adventures
33. Mini Documentaries
  - Science Documentaries
    - Space
    - Wildlife
    - Ocean
    - Human Body
  - Technology Documentaries
    - Computers
    - Robotics
    - Engineering
    - Transportation
  - History Documentaries
    - Civilizations
    - Inventions
    - Historical Places
  - Nature Documentaries
    - Forests
    - Mountains
    - Deserts
    - Marine Life
  - How It Works
    - Factories
    - Airports
    - Power Plants
    - Communication Networks
34. Disasters & Survival Education
  - Natural Disasters
    - Floods
    - Earthquakes
    - Volcanoes
    - Cyclones
    - Tsunamis
  - Survival Education
    - Wilderness Safety
    - Emergency Preparedness
    - Weather Safety
    - Navigation Basics
  - Rescue Stories
    - Mountain Rescue Fiction
    - Ocean Rescue Fiction
    - Animal Rescue Fiction
  - Engineering Safety
    - Building Safety
    - Vehicle Safety
    - Disaster-resistant Infrastructure
35. Language & Communication
  - English Learning
    - Vocabulary
    - Grammar
    - Pronunciation
    - Common Conversations
  - Language Facts
    - Word Origins
    - Unusual Words
    - Language History
  - Communication Skills
    - Public Speaking
    - Storytelling
    - Active Listening
  - Language Challenges
    - Word Puzzles
    - Guess the Meaning
    - Tongue Twisters
"""

# Root number -> (content_type, is_evergreen, legacy series used by older prompts and fallbacks).
ROOT_META: dict[int, tuple[str, bool, str]] = {
    1: ("entertainment", False, "gaming"),
    2: ("entertainment", False, "ai_comedy"),
    3: ("education", True, "science_facts"),
    4: ("mixed", True, "mystery"),
    5: ("interactive", True, "puzzles"),
    6: ("fiction", True, "future"),
    7: ("factual", True, "strange_facts"),
    8: ("education", True, "what_if"),
    9: ("entertainment", False, "funny_situations"),
    10: ("education", True, "science_facts"),
    11: ("fiction", True, "future"),
    12: ("education", False, "science_facts"),
    13: ("education", True, "science_facts"),
    14: ("education", True, "strange_facts"),
    15: ("education", True, "science_facts"),
    16: ("entertainment", True, "funny_situations"),
    17: ("entertainment", False, "funny_situations"),
    18: ("fiction", True, "funny_situations"),
    19: ("education", True, "science_facts"),
    20: ("education", True, "strange_facts"),
    21: ("fiction", True, "mystery"),
    22: ("fiction", True, "mystery"),
    23: ("education", True, "science_facts"),
    24: ("entertainment", True, "puzzles"),
    25: ("factual", True, "strange_facts"),
    26: ("education", True, "strange_facts"),
    27: ("fiction", True, "ai_comedy"),
    28: ("interactive", True, "puzzles"),
    29: ("education", True, "what_if"),
    30: ("entertainment", False, "funny_situations"),
    31: ("education", True, "strange_facts"),
    32: ("fiction", True, "funny_situations"),
    33: ("factual", True, "science_facts"),
    34: ("education", True, "science_facts"),
    35: ("education", True, "puzzles"),
}

# Older topics only carry a series. Each maps to the root it came from.
SERIES_ROOT: dict[str, int] = {
    "gaming": 1,
    "ai_comedy": 2,
    "science_facts": 3,
    "mystery": 4,
    "puzzles": 5,
    "future": 6,
    "strange_facts": 7,
    "what_if": 8,
    "funny_situations": 9,
}

_SLUG = re.compile(r"[^a-z0-9]+")
_ROOT = re.compile(r"^(\d+)\.\s+(.+)$")


def slugify(name: str) -> str:
    return _SLUG.sub("-", name.lower()).strip("-")[:80] or "category"


@dataclass
class SeedNode:
    name: str
    slug: str
    depth: int
    sort_order: int
    root_number: int
    children: list["SeedNode"] = field(default_factory=list)


def parse_taxonomy(text: str = MASTER_TAXONOMY) -> list[SeedNode]:
    roots: list[SeedNode] = []
    stack: list[SeedNode] = []
    for raw in text.splitlines():
        if not raw.strip():
            continue
        root = _ROOT.match(raw.strip())
        if root and not raw.startswith(" "):
            number = int(root.group(1))
            name = root.group(2).strip()
            node = SeedNode(name, slugify(name), 0, number, number)
            roots.append(node)
            stack = [node]
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        depth = indent // 2
        name = raw.strip().removeprefix("- ").strip()
        while len(stack) > depth:
            stack.pop()
        parent = stack[-1]
        node = SeedNode(
            name,
            f"{parent.slug}/{slugify(name)}",
            depth,
            len(parent.children) + 1,
            parent.root_number,
        )
        parent.children.append(node)
        stack.append(node)
    return roots


def walk(nodes: list[SeedNode]):
    for node in nodes:
        yield node
        yield from walk(node.children)


ROOT_SLUGS: dict[int, str] = {node.root_number: node.slug for node in parse_taxonomy()}
_SLUG_ROOT = {slug: number for number, slug in ROOT_SLUGS.items()}


def series_for_root(root_slug: str | None, default: str = "what_if") -> str:
    number = _SLUG_ROOT.get(root_slug or "")
    return ROOT_META[number][2] if number else default


def root_slug_for_series(series: str | None) -> str | None:
    number = SERIES_ROOT.get(series or "")
    return ROOT_SLUGS.get(number) if number else None
