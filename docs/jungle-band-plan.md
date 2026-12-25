# धिन चक जंगल बैंड: plan (26 December 2026)

A music show for small children (2–6 years). Five clay animals play in a paper-craft jungle. Only instruments:
no words, no subtitles, no text on screen. Everything is made on this Mac, free.

Status, 26 December 2026: the first five songs and the first long video (5:42) are in the portal. The show is
**paused** and nothing is on YouTube. The owner chose the sounds: **mela** for dance songs, **mitti** for calm ones.
Next: the owner listens to everything and opens the kids channel. The name showed no exact match in a web search;
search YouTube itself once more before the channel opens.

## 1. Rules that never change

- **Own music only.** No known tune, no film song, no folk song unless its age and source are checked. No samples.
- **Own characters only.** Never the costumed babies, songs or names of other channels.
- **Gentle.** Nothing scary, no hitting, no unsafe action a child could copy, no flashing lights.
- **Made for kids.** Every video is declared so. It belongs on a kids channel, not on VibeNova.
- **Each video must be really new:** its own tune, place, dance step and small surprise. YouTube refuses
  money to mass-made, repeated videos.

## 2. The band

| Friend | Plays | Character | Own move |
|---|---|---|---|
| ढोलू हाथी | dholak | leader, starts every song | ears flap on the beat |
| टिपटिप बंदर | tabla | playful, sometimes too fast | tail swings |
| झुनझुन खरगोश | xylophone, manjira | quick and light | high jump |
| भोंपू भालू | tuba | sweet, sleepy, a little late | cheeks blow up |
| सुरीला मोर | bansuri | proud, elegant | opens the fan |

Later guests, one at a time: a frog with a ghatam, a tortoise with a sitar, a parrot with a harmonium.

## 3. One Short (30–40 seconds)

1. **0–2 s:** one friend already plays; no title, no waiting
2. **2–18 s:** the others join one by one, each with a close picture
3. **18–26 s:** the copy-me part: one easy step, only claps and drums
4. **26–35 s:** all together, a small surprise, and an ending that leads back to the start

## 4. First ten songs

| # | Song | Speed | Place | Copy-me step | Surprise |
|---|---|---|---|---|---|
| 1 | जंगल बैंड आया (in the portal) | 120 | jungle stage | clap over the head, spin | confetti |
| 2 | बारिश का डांस (in the portal) | 108 | rain, paper drops, puddles | jump in the puddle | rainbow |
| 3 | छुक-छुक रेल (in the portal) | 90, then 130 | paper train through hills | arms go like wheels | the train stops, भालू still plays |
| 4 | रुको-नाचो (freeze dance) (in the portal) | 124 | playground | freeze when the music stops | who moves? |
| 5 | सो जा चंदा (lullaby) (in the portal) | 66 | night, paper moon | slow sway | the band falls asleep one by one |
| 6 | कौन बजा रहा है? | 112 | behind a paper curtain | point at the friend | wrong animal comes out first |
| 7 | धीरे-धीरे, जल्दी-जल्दी | 80, then 150 | jungle stage | walk, then run on the spot | all fall softly in the grass |
| 8 | समुंदर की लहर | 100 | beach, paper waves | arms like waves | a crab plays manjira |
| 9 | छोटी-बड़ी आवाज़ | 116 | mountain with an echo | tiptoe, then stamp | the mountain answers |
| 10 | जन्मदिन का बैंड (own tune, not "Happy Birthday") | 126 | party with a clay cake | blow the candles | the cake dances |

## 5. Building steps

1. **Engine into the app:** done, `backend/app/modules/video_rendering/jungle_band/`. "Render again" works in the
   portal; tall and wide pictures both work
2. **Song sheet:** done, `jungle_band/songs/*.yaml` (speed, tune, who joins when, dance part). A sheet becomes a
   finished video in the portal with `python -m app.cli jungle-song <name>`
3. **Better sound:** done; mela and mitti chosen, `party` and `khilona` stay available for a special song
4. **Places:** jungle, rain, train, playground, night and dusk are done; beach, mountain, party and curtain come with
   songs 6–10
5. **Dance steps:** done: clap, puddle jump, wheel arms, freeze, sway
6. **Checks:** loudness, clipping, video as long as the music, a note never before its friend arrives. Not automatic:
   whether a tune is beautiful, or too close to a known one. A person listens to every song
7. **Songs 2–5:** done, in the portal for approval
8. **Kids channel:** the owner opens it; the portal must then be able to publish this show there
9. **Long videos:** the pilot is done, see section 9. `python -m app.cli jungle-concert <name>` makes one from a sheet

## 6. The kids channel

- The owner creates it on YouTube, because it needs their Google account. Audience: "made for kids".
- Comments, the notification bell and personalised ads are off on such videos, so growth and income are slower to see.
- Start with five finished songs, then two or three a week. No daily rush: quality rules decide income.
- Disclosure: YouTube's help page does not ask it for clearly unrealistic animation, but lists generated music that
  is the main focus of a video. Check that page for our calculated music before the first upload.

## 7. How we decide to go on

After ten songs or 30 days on the channel: watch time per view and views from suggested videos first, subscribers
second. If most viewers leave before the copy-me part, change the first ten seconds before making more songs.

## 8. Risks

- **Sound** is the weak point against studios with real musicians. If the owner is not satisfied after step 3, a
  real musician can play our own tunes.
- **A tune can sound like another by chance.** Listen to each one, and watch the copyright check at upload.
- **Until the kids channel is connected** the portal would upload to VibeNova. The show stays paused; "publish all"
  buttons skip paused shows.

## 9. Long videos

Not ten Shorts glued together: a **concert** with a small story, drawn again in wide format.

### Three kinds

| Kind | Length | What it is | When |
|---|---|---|---|
| **A. जंगल का कॉन्सर्ट** (main) | 8–10 min | 6–7 songs, one day in the jungle from morning to night | after ten songs |
| **B. पहचानो कौन?** (game) | 4–6 min | hear an instrument, guess the friend, then see who it is | after song 6 |
| **C. सो जा जंगल** (bedtime) | 15–20 min | slow songs only, the light goes down, no surprises | only if the lullaby does well |

First a **pilot** with the first five songs: done, "जंगल का पहला कॉन्सर्ट", 5:42 with four links and chapters. If parents stay past the third song, make the full one.

### Plan of one concert (kind A, about 9 minutes)

| Time | Part | Song speed |
|---|---|---|
| 0:00 | Straight into the best song, no opening titles | 120 |
| 1:15 | Link: rain starts, everybody runs with a leaf over the head | |
| 1:25 | Rain dance | 108 |
| 2:40 | Link: the paper train arrives | |
| 2:50 | Train song, slow then fast | 90–130 |
| 4:15 | Link: भालू is still asleep in the train | |
| 4:25 | Freeze dance | 124 |
| 5:45 | Link: a guest peeps out, only the ears are seen | |
| 5:55 | Song with the guest | 116 |
| 7:10 | Link: the sun goes down, stars come out on strings | |
| 7:20 | Moon lullaby, the friends fall asleep one by one | 66 |
| 8:50 | Only a small bansuri, then quiet | |

- Each song is a **long version, 70–85 seconds**: the tune comes twice, with other instruments the second time, and
  one more dance part. The Short stays as it is.
- A **link is 6–10 seconds** without words: one small joke that takes the band to the next place.
- Lively and calm songs take turns, and it ends calm, so a child can stop watching without tears.

### What was built (all six done for the pilot)

1. **Long version** in the song sheet (a second list of parts, same tunes)
2. **Wider stage for wide video:** the friends stand side by side; now they fill only the middle of the picture
3. **Links:** walk, run, sleep, peep; three or four moves that all links share
4. **Light of the day:** morning, noon, evening, night on the same stage
5. **Concert sheet:** the list of songs and links. Each part is drawn alone and then joined, so one mistake means
   drawing one part again, and memory stays small
6. **Portal:** a long video belongs to the show like a Short, with chapters, a wide cover and the kids mark. The old
"Long video" button puts Shorts between blurred borders; it is not good enough for this show

Drawing is no problem: the 32-second song took 16 seconds with its sound, so ten minutes of video should take about
five to six minutes. Making it is free.

### Rules

- Same rules as section 1. No song twice in one video, and no two concerts with more than two songs in common:
  YouTube refuses money to repeated content.
- Same loudness from the first to the last minute; the lullaby is softer, never suddenly loud afterwards.
- Videos over 15 minutes (kind C) need a YouTube account confirmed by phone.

### Order and rhythm

1. Songs 2–5 as Shorts, then the pilot (done)
2. Songs 6–10, then kind B and the first full concert
3. Afterwards one concert every two or three weeks, beside two or three Shorts a week. Each Short names the concert
   in its description

Compare after 30 days: watch time per view of the pilot against the Shorts, and at which song people leave.
