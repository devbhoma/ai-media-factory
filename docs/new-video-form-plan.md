# New video page: less typing

Status: **built on 26 Dec 2026, all three steps.** The text below is the plan as approved; differences are at the end.

Goal: choose a show, click one idea, click one button. Typing is always possible and never required.

## Today

- The idea must be typed, or picked from a plain list of accepted ideas. On 26 Dec, Bunty had 4 and ब्लॉक वर्ल्ड 2;
  Gaming and both Bhakti shows had none, so there everything is typed.
- The app can already write ideas for a show, but only from the show's own page.
- Every look and every option is always open, although the show already decides the look.
- "Regenerate" exists only on the story page.

## The new page

```
Show      [ बंटी का घर ▾ ]                     look: this show's look (change)

Idea      [ ✨ Suggest ideas ]   [ Write my own ]
          Hint (optional): [ exams, funnier…            ]
          ( ) मम्मी की शॉपिंग लिस्ट      Botu takes "fresh" to mean "still alive"…
          (•) बोटू का 'सच' वाला कैमरा    Bunty hides his gaming score…
          [ ↻ 5 different ideas ]

Title          [ बोटू का 'सच' वाला कैमरा            ]  ↻  ↶
What happens   [ Bunty hides his gaming score, but… ]  ↻  ↶

[ Write the script, I will check it ]   [ Make the complete video ]
▸ More options (look, compare several stories, must-have details)
```

| Part | What it does |
|---|---|
| Suggest ideas | Shows the show's saved unused ideas at once, then five new ones. Clicking one fills Title and What happens |
| Fill from a few words | Type "Bunty exam mobile" and click ✨: the app writes a proper title and description from it |
| ↻ next to a box | Rewrites only that box and leaves the other alone |
| ↶ | Brings back the previous text, so nothing typed is lost |
| Write my own | Two empty boxes, no AI needed |
| Two buttons | Stop at the script (default), or go on to a finished video. Nothing is ever published by itself |

The chosen idea already says what happens, so the app writes **one** story from it and goes straight to the script.
Today it writes three and waits. "Compare several stories" in More options keeps the old way.

## Regenerate at each later step

| Step | Button |
|---|---|
| Story | New story, with an optional hint (exists on the story page; add it here) |
| Script | Write the script again, with an optional hint. The old script is kept until the new one is ready |
| YouTube title, description, tags | ↻ for each on the publish panel, only before upload. The app cannot edit videos already on YouTube |

## Rules

- Suggestions are not saved until used, so unused ones do not fill the idea lists.
- Same checks as today: safety, and "too close to an existing idea".
- Hindi shows get Hindi titles **and** descriptions, with no emoji in titles.
- Made on local AI. One request at a time, with a clear "Writing ideas…" state. Typing works while it runs.
- धिन चक जंगल बैंड songs are built from music sheets, not from this form. The page says so instead of starting a
  video in the wrong style.

## Measured on 26 Dec, gemma4:12b on this Mac

- Five new ideas for ब्लॉक वर्ल्ड: 34 seconds. This is why saved ideas are shown first.
- One full script: 4–8 minutes (from local-ai-plan.md).
- Quality: ideas are usable, not all strong. Bunty's descriptions came back in English and block-world titles had
  emoji; the rules above fix both. Lines in local scripts have needed rewriting by hand, so "stop at the script"
  stays the default.

## Build order

1. **The form:** suggestions, auto-fill, ↻ and ↶ per box, own text, two buttons, options folded away.
2. **Regenerate later:** story and script on the progress page, YouTube text on the publish panel.
3. **Ideas always ready:** when a show has fewer than three unused ideas, write five more in the background while
   nothing is rendering. Suggestions then appear at once.

Technical: a new `POST /api/new-video/suggest` (show, hint, current text, which box) returning text only, sharing the
prompt and checks of `generate_topics`; `NewVideoBody` gains `description`. No database change for steps 1 and 2.

Done when: an idea becomes a started video in three clicks with no typing; typed text is never overwritten without
↶; tests cover each button and a failed AI reply; the page is checked on a phone and a computer.

## As built

- ↻ on a box asks for three versions at once, so the next clicks show the others without waiting.
- "Suggest ideas" gives new ideas; the show's saved ideas are listed as soon as the show is chosen.
- Script again: the old script stays until the new one is saved, and the new one always waits for you. New story: a
  draft script is put aside at once. Neither works on an approved script.
- Ideas kept ready: checked every 20 minutes, one show at a time, only on this Mac's own AI and only while nothing is
  being written or rendered. A show that got no usable ideas is left alone for six hours (or until a restart).
- When a render is using the Mac, the page says so after a minute instead of waiting.
- Measured with gemma4:12b: five ideas 34-51 s, title 12-14 s, story text 19 s, both from a few words 21 s, YouTube text
  about 10 s each, one story 72 s, one script 4.5 minutes.
