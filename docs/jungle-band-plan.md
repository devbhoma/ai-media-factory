# धिन चक जंगल बैंड: plan (26 December 2026)

A music show for small children (2–6 years). Five clay animals play in a paper-craft jungle. Only instruments:
no words, no subtitles, no text on screen. Everything is made on this Mac, free.

Status: the owner approved the look and the music of the test video on 26 December 2026. The show is in the portal,
**paused**, with its five characters and the test video. Nothing is on YouTube. The name showed no exact match in a
web search; search YouTube itself once more before the channel opens.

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
| 1 | जंगल बैंड आया (done) | 120 | jungle stage | clap over the head, spin | confetti |
| 2 | बारिश का डांस | 108 | rain, paper drops, puddles | jump in the puddle | rainbow |
| 3 | छुक-छुक रेल | 90, then 130 | paper train through hills | arms go like wheels | the train stops, भालू still plays |
| 4 | रुको-नाचो (freeze dance) | 124 | playground | freeze when the music stops | who moves? |
| 5 | सो जा चंदा (lullaby) | 66 | night, paper moon | slow sway | the band falls asleep one by one |
| 6 | कौन बजा रहा है? | 112 | behind a paper curtain | point at the friend | wrong animal comes out first |
| 7 | धीरे-धीरे, जल्दी-जल्दी | 80, then 150 | jungle stage | walk, then run on the spot | all fall softly in the grass |
| 8 | समुंदर की लहर | 100 | beach, paper waves | arms like waves | a crab plays manjira |
| 9 | छोटी-बड़ी आवाज़ | 116 | mountain with an echo | tiptoe, then stamp | the mountain answers |
| 10 | जन्मदिन का बैंड (own tune, not "Happy Birthday") | 126 | party with a clay cake | blow the candles | the cake dances |

## 5. Building steps

1. **Engine into the app:** move the test code (now only in `storage/local-ai-test/jungle-band/`, which git does not
   keep) into `backend/app/modules/video_rendering/`, with tests, as the video type "jungle band"
2. **Song sheet:** one small file per song (speed, tune, who joins when, place, step, surprise), so a new song needs
   no new code
3. **Better sound:** three or four mixes of the same tune for the owner to choose from; rounder tuba, softer
   xylophone, more air in the bansuri
4. **Places:** rain, train, night first; then the others
5. **Dance steps:** puddle jump, wheel arms, freeze, sway
6. **Checks:** loudness, no clipping, hands on the beat, no text, no new tune too close to an older one of ours
7. **Songs 2–5** into the portal for approval, one at a time
8. **Kids channel:** the owner opens it; the portal must then be able to publish this show there
9. **Long video:** after about ten good songs, one 8–12 minute wide video with short links between songs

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
- **"Render again" does not work** for the test video until step 1 is done.
