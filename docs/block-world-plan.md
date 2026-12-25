# ब्लॉक वर्ल्ड स्क्वाड: plan (draft, 25 December 2026)

Our own 3D block show, drawn on this Mac by `video_rendering/block_world`. No picture costs, no game footage,
no Minecraft names, characters or textures.

Status (26 Dec 2026): cast and voices approved, steps 1-5 built. Three test Shorts are in the portal, not published.
The show is still **paused, without a schedule**; the owner decides on publishing. Step 6 (long videos) is not started.
Known gaps: the local model's stories were thin, so the dialogue of all three was rewritten by hand; a prop without its
own block shape uses a similar one (a plate looks like a coin, a sweater like a gift box).

## 1. What makes it different from बंटी का घर

| | बंटी का घर | ब्लॉक वर्ल्ड स्क्वाड |
|---|---|---|
| World | a home, school, family | a magic world with 8 places |
| Story | funny daily life | adventure: a new magic block, big trouble, a funny way out |
| Cast | children and parents | explorers, a stone giant, a baby dragon, a monster, a villain |
| Voices | six base voices with changed pitch | nine other base voices, one per character |

## 2. Cast

| Character | Who | Joke that repeats | Voice |
|---|---|---|---|
| कबीर | explorer, brave, acts before he thinks | holds the map upside down | Brian, young man |
| मिष्टी | inventor, builds anything | every machine blows up once | Ava, quick and bright |
| पत्थर सिंह | gentle stone giant | very slow, arrives when all is over | William, very deep and slow |
| फुस्स | baby dragon | its fire always goes out | Emma, squeaky |
| भुक्खड़ | hungry monster, now a friend | thinks only of food | Hyunsu, deep |
| राजा खटपट | villain, king of glitches | his own tricks hit him | Manohar, echo |
| निंजा नानी (guest) | the strongest of all | sweater first, fight later | Aarohi |
| सेठ सिक्का (guest) | trader | "free", but the box costs a crore | Andrew, fast |
| ममी बाबू (guest) | office worker for 3,000 years | leave never approved | Sagar, echo |

Main group: the first five. राजा खटपट in about every third episode, one guest at a time. A Short uses 3–4 characters.

## 3. Places

Village, playground, haunted castle at night, lava cave, snow, candy land, desert temple, moon.
Later: under water, sky islands, and moving things in the playground (swing, ball, slide).

## 4. Shorts (30–45 s)

1. 0–2 s: the magic block or the trouble is already on screen
2. 2–25 s: each one tries it, each gets something different, it gets worse
3. 25–40 s: turn and punchline; the last picture leads back to the first

First ten ideas:

1. कबीर finds a block that makes everything big, also फुस्स's sneeze
2. The floor is lava, and पत्थर सिंह has only just started walking
3. राजा खटपट turns gravity off, and his own crown flies away
4. भुक्खड़ in candy land: do not eat the house, somebody lives there
5. ममी बाबू asks for leave in the desert temple
6. निंजा नानी against 100 monsters: all get sweaters
7. सेठ सिक्का sells an invisible sword
8. मिष्टी's rocket goes to the moon without मिष्टी
9. Hide and seek in the haunted castle; one player too many
10. Football: पत्थर सिंह as goalkeeper fills the whole goal

## 5. Long videos (8–10 minutes, wide)

One adventure in 5–6 chapters, each in another place, with a cliffhanger before each change.
**First one made: "राजा खटपट का महल: हँसी चोरी हो गई!"**, on the owner's wish before the ten Shorts. राजा खटपट steals
the block that makes the whole world laugh; until it is found nobody can laugh. Eight chapters: village, desert, candy
land, snow, lava, moon (by mistake), castle, playground. It ends with a door to the next story: the half-eaten moon.

- One story sheet: `block_world/stories/raja_khatpat_ka_mahal.yaml`, written by hand
- `python -m app.cli block-story <name>` puts it into the portal and draws it. New words in the sheet and the same
  command again: same video entry, drawn new
- Each chapter is drawn alone, has its own music and its name on the picture for two seconds; YouTube chapters go into
  the description by themselves
- It is shorter than the 8–10 minutes planned here: no filling. Longer only when a story needs it

## 6. Building steps

1. **Cast and voices** into the portal (done; a show may now have 12 members)
2. **Video type "block world"** and template: choosing the show chooses the block engine
3. **Director**: story to places, movements, camera, effects and sounds, from fixed building blocks, with checks
   (everyone visible, nobody inside a wall, the speaker in the picture)
4. **Several places in one video**, sound effects, wide and tall covers, quality check
5. **Three test Shorts from the portal**; the owner decides; only then a schedule
6. **Long videos**: done, see section 5

Stories are written by the local model for now (no Gemini top-up). The weak point will be story quality, not pictures,
so the first ten stories are read by a person before drawing.

## 7. Risks

- YouTube may see mass-made videos as repetitive: a new place, block and joke in each episode, no copies of one plot.
- The look reminds people of Minecraft: never use that name in title, tags or thumbnail as if it were the game.
- The voices are Microsoft's free online voices: no guarantee they stay available. Each character needs a second choice.
