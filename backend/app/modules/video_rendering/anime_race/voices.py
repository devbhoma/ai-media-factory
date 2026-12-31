"""The spoken lines of a race, acted: every phrase has its own speed, pitch and force."""

from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path

import numpy as np
from scipy.io import wavfile

SR = 48000
# voice, size (throat and pitch together; above 1 is smaller, a child), what the sound goes through
WHO = {
    "raja": ("ur-PK-AsadNeural", .97, "highpass=f=70,equalizer=f=2800:t=q:w=1:g=3,acompressor=threshold=-20dB:ratio=3:attack=5:release=90:makeup=2"),
    "kabir": ("hi-IN-SwaraNeural", 1.07, "highpass=f=130,equalizer=f=3200:t=q:w=1:g=4,acompressor=threshold=-20dB:ratio=4:attack=3:release=70:makeup=3"),
    "caller": ("hi-IN-MadhurNeural", 1.04, "highpass=f=200,lowpass=f=8500,equalizer=f=2600:t=q:w=1:g=4,acompressor=threshold=-22dB:ratio=4:attack=4:release=80:makeup=4,aecho=0.9:0.4:70|140:0.12|0.07"),
    "gps": ("hi-IN-SwaraNeural", 1.0, "highpass=f=300,lowpass=f=6500,equalizer=f=1500:t=q:w=1:g=3"),
    "nani": ("mr-IN-AarohiNeural", .93, "highpass=f=110,equalizer=f=2600:t=q:w=1:g=3,acompressor=threshold=-20dB:ratio=3:attack=5:release=90:makeup=2"),
    "meter": ("mr-IN-ManoharNeural", 1.05, "highpass=f=130,equalizer=f=2200:t=q:w=1:g=4,acompressor=threshold=-20dB:ratio=4:attack=4:release=80:makeup=3"),
    "turbo": ("hi-IN-MadhurNeural", 1.10, "highpass=f=160,lowpass=f=7000,afftfilt=real='hypot(re,im)*cos(0)':imag='hypot(re,im)*sin(0)':win_size=512:overlap=0.75,acompressor=threshold=-20dB:ratio=3:attack=4:release=80:makeup=2"),
    "bhukkad": ("hi-IN-MadhurNeural", .80, "highpass=f=60,equalizer=f=2600:t=q:w=1:g=4,acompressor=threshold=-20dB:ratio=3:attack=5:release=90:makeup=2"),
    "bhoot": ("mr-IN-ManoharNeural", .96, "highpass=f=120,vibrato=f=6.5:d=0.28,equalizer=f=2600:t=q:w=1:g=3,acompressor=threshold=-20dB:ratio=3:attack=5:release=90:makeup=2,aecho=0.9:0.5:90|180:0.22|0.12")}
# how a mood is spoken when a sheet gives only the words: speed %, pitch Hz, force
MOOD = {
    "raja": {"angry": (8, 14, 1.12), "laughing": (5, 14, 1.06), "shocked": (5, 40, 1.18), "happy": (5, 24, 1.12), "determined": (5, 8, 1.05)},
    "kabir": {"angry": (5, 30, 1.1), "laughing": (6, 40, 1.12), "shocked": (-1, 50, 1.12), "happy": (5, 37, 1.14), "determined": (5, 28, 1.08)},
    "nani": {"angry": (4, 10, 1.1), "laughing": (4, 18, 1.08), "shocked": (2, 26, 1.1), "happy": (4, 10, 1.05), "determined": (3, 4, 1.02)},
    "meter": {"angry": (8, 14, 1.12), "laughing": (8, 18, 1.08), "shocked": (6, 34, 1.15), "happy": (8, 14, 1.08), "determined": (7, 6, 1.04)},
    "turbo": {"determined": (4, 6, 1.05), "happy": (6, 20, 1.05), "shocked": (8, 30, 1.1), "angry": (6, 10, 1.1), "laughing": (6, 20, 1.05)},
    "bhukkad": {"happy": (6, 18, 1.1), "laughing": (6, 22, 1.1), "shocked": (4, 34, 1.15), "determined": (4, 8, 1.05), "angry": (6, 12, 1.1)},
    "bhoot": {"happy": (2, 14, 1.05), "shocked": (8, 40, 1.15), "determined": (-4, 4, 1.0), "angry": (6, 20, 1.1), "laughing": (4, 20, 1.05)},
    "caller": {"": (13, 36, 1.08)}, "gps": {"": (2, 0, .95)}}
# (words, speed %, pitch Hz, force, pause after)
LINES = {
    "m0": ("caller", [("और रेस शुरू!", 12, 28, 1, 0)]),
    "m1": ("raja", [("इस रेस में", 6, 0, .95, .0), ("कोई रूल नहीं!", 2, 14, 1.15, 0)]),
    "m2": ("kabir", [("अच्छा?", 5, 22, .95, .06), ("तो ये देखो!", 7, 34, 1.15, 0)]),
    "m3": ("caller", [("कबीर का ज़बरदस्त ड्रिफ्ट!", 16, 24, 1, .02), ("कबीर आगे!", 13, 48, 1.15, 0)]),
    "m4": ("raja", [("अरे!", 3, 40, 1.15, .05), ("ये आगे कैसे निकल गया?", 8, 24, 1.05, 0)]),
    "m5": ("caller", [("आगे पुल टूटा है!", 16, 40, 1.1, 0)]),
    "m6": ("kabir", [("याहू!", -22, 46, 1.2, 0)]),
    "m7": ("caller", [("क्या छलाँग है!", 12, 48, 1.1, 0)]),
    "m8": ("raja", [("ब्रेक! ब्रेक!", 13, 34, 1.15, .02), ("ब्रेक लग जा!", 9, 50, 1.2, 0)]),
    "m9": ("raja", [("कोई...", -12, -6, .8, .18), ("हिलना मत।", -6, -4, .85, 0)]),
    "m10": ("caller", [("अब राजा को कौन बचाएगा?", 9, 26, 1, 0)]),
    "s0": ("raja", [("बीस सेकंड में", 15, 6, 1, .0), ("समोसे लाओ!", 11, 20, 1.15, .10), ("वरना पैसे नहीं!", 15, 2, 1.05, 0)]),
    "s1": ("kabir", [("बीस सेकंड?", 5, 26, .95, .07), ("बहुत हैं!", 3, 36, 1.15, 0)]),
    "s2": ("gps", [("बाएँ मुड़िए।", 3, 0, .9, .25), ("थोड़ा धीरे।", 0, -4, .9, 0)]),
    "s3": ("kabir", [("सामने", 4, 34, 1.1, .02), ("ट्रक!", -6, 44, 1.2, 0)]),
    "s4": ("gps", [("कृपया सिर नीचे कीजिए।", 3, -2, .95, 0)]),
    "s5": ("kabir", [("बच गए!", 6, 44, 1.15, 0)]),
    "s6": ("kabir", [("ये लीजिए,", 8, 28, 1.05, .03), ("गरमा गरम समोसे!", 8, 38, 1.1, 0)]),
    "s7": ("raja", [("हम्म।", -8, -10, .9, .15), ("और चटनी कहाँ है?", 1, 12, 1.1, 0)]),
    "s8": ("kabir", [("चटनी?", -4, 58, 1.1, 0)]),
    "s9": ("gps", [("चटनी की दुकान, बीस किलोमीटर पीछे।", 3, 0, .95, 0)]),
    "desert0": ("caller", [("रेगिस्तान की बाइक रेस!", 12, 28, 1, 0)]),
    "desert1": ("raja", [("मैंने कबीर की बाइक में,", 6, 6, .95, .04), ("मिर्च डाल दी!", 2, 24, 1.15, 0)]),
    "desert2": ("caller", [("आगे गहरी खाई है!", 14, 40, 1.1, 0)]),
    "desert3": ("kabir", [("तो उड़ के जाएँगे!", 5, 36, 1.15, 0)]),
    "desert4": ("kabir", [("याहू!", -22, 46, 1.2, 0)]),
    "desert5": ("caller", [("कबीर उस पार!", 12, 48, 1.15, 0)]),
    "desert6": ("kabir", [("मेरी बाइक तो", 5, 22, 1, .02), ("एकदम ठीक है!", 3, 34, 1.1, 0)]),
    "desert7": ("raja", [("तो फिर मिर्च,", -4, 4, .95, .12), ("किसकी बाइक में डाली?", 4, 22, 1.05, 0)]),
    "desert8": ("caller", [("अपनी बाइक में!", 8, 40, 1.15, 0)]),
    "desert9": ("raja", [("आग! आग!", 8, 44, 1.2, .03), ("पानी! पानी!", 8, 56, 1.2, 0)]),
    "desert10": ("kabir", [("राजा जी,", 0, 22, .95, .08), ("तीखी लगी?", 0, 40, 1.1, 0)]),
    "snow0": ("raja", [("सौ अंडे लाओ!", 6, 16, 1.1, .12), ("एक भी टूटा,", 4, 4, 1, .05), ("तो पैसे नहीं!", 6, 14, 1.1, 0)]),
    "snow1": ("kabir", [("बर्फ़ पर?", 3, 34, .95, .08), ("हो जाएगा!", 4, 34, 1.15, 0)]),
    "snow2": ("gps", [("आगे बहुत फिसलन है।", 4, 0, .95, 0)]),
    "snow3": ("kabir", [("अंडे!", 0, 46, 1.15, .04), ("संभल के!", 2, 42, 1.15, 0)]),
    "snow4": ("gps", [("कृपया पीछे मत देखिए।", 2, -2, .95, 0)]),
    "snow5": ("kabir", [("पीछे क्या है?", 5, 30, 1, .15), ("बर्फ़ का गोला!", 5, 52, 1.2, 0)]),
    "snow6": ("kabir", [("उड़ जा, मेरे ट्रक!", 2, 40, 1.15, 0)]),
    "snow7": ("kabir", [("पूरे सौ अंडे!", 5, 32, 1.1, .05), ("एक भी नहीं टूटा!", 6, 38, 1.15, 0)]),
    "snow8": ("raja", [("शाबाश!", -4, 30, 1.2, 0)]),
    "snow9": ("raja", [("ये क्या था?", -10, 10, 1, 0)]),
    "snow10": ("gps", [("आपका ऑमलेट तैयार है।", 0, 0, .95, 0)]),
    "jungle0": ("caller", [("जंगल की सबसे टेढ़ी रेस!", 12, 28, 1, 0)]),
    "jungle1": ("raja", [("मेरे पास", 6, 4, .95, 0), ("सबसे तेज़ गाड़ी है!", 5, 22, 1.15, 0)]),
    "jungle2": ("kabir", [("और मेरे पास,", 4, 26, 1, .05), ("नक्शा है!", 2, 38, 1.15, 0)]),
    "jungle3": ("gps", [("आपने नक्शा उल्टा पकड़ा है।", 2, 0, .95, 0)]),
    "jungle4": ("kabir", [("उल्टा रास्ता ही", 5, 28, 1.05, 0), ("छोटा है!", 2, 38, 1.15, 0)]),
    "jungle5": ("caller", [("ये तो नदी में कूद गए!", 13, 42, 1.1, 0)]),
    "jungle6": ("raja", [("अरे! अरे!", 6, 40, 1.15, .03), ("मेरी गाड़ी डूब गई!", 6, 34, 1.15, 0)]),
    "jungle7": ("kabir", [("मैं सबसे पहले पहुँच गया!", 6, 38, 1.15, 0)]),
    "jungle8": ("gps", [("बधाई हो।", 0, 2, .95, .25), ("आप वहीं पहुँचे हैं,", 2, 0, .95, .08), ("जहाँ से चले थे।", 0, -4, .95, 0)]),
    "jungle9": ("kabir", [("क्या?", -4, 58, 1.1, 0)]),
    "moon0": ("caller", [("चाँद पर पहली रेस!", 10, 30, 1, 0)]),
    "moon1": ("raja", [("यहाँ का राजा भी,", 5, 6, 1, .05), ("मैं ही हूँ!", 2, 22, 1.15, 0)]),
    "moon2": ("kabir", [("बस,", 4, 24, .95, .05), ("एक छोटी सी छलाँग!", 5, 36, 1.1, 0)]),
    "moon3": ("kabir", [("याहू!", -26, 46, 1.2, 0)]),
    "moon4": ("gps", [("आप बहुत ऊपर आ गए हैं।", 2, 0, .95, 0)]),
    "moon5": ("kabir", [("पर मैं नीचे", -2, 32, 1.05, .05), ("कब आऊँगा?", -2, 40, 1.05, 0)]),
    "moon6": ("gps", [("अगले सोमवार।", 0, -2, .95, 0)]),
    "moon7": ("raja", [("अब तो", 5, 12, 1, 0), ("मैं ही जीतूँगा!", 5, 26, 1.15, 0)]),
    "moon8": ("raja", [("अरे!", 2, 44, 1.2, .05), ("मैं भी ऊपर जा रहा हूँ!", 3, 28, 1.15, 0)]),
    "moon9": ("kabir", [("मैं जीत गया!", 5, 40, 1.15, 0)]),
    "moon10": ("raja", [("कोई मुझे", 2, 20, 1, .03), ("नीचे उतारो!", 2, 40, 1.15, 0)]),
    "moon11": ("gps", [("अगले सोमवार।", 0, -2, .95, 0)])}
# Raja's voice reads Urdu letters: the same words, spelled for it
URDU = {
    "इस रेस में": "اس ریس میں", "कोई रूल नहीं!": "کوئی رول نہیں!", "अरे!": "ارے!", "ये आगे कैसे निकल गया?": "یہ آگے کیسے نکل گیا؟",
    "ब्रेक! ब्रेक!": "بریک! بریک!", "ब्रेक लग जा!": "بریک لگ جا!", "कोई...": "کوئی...", "हिलना मत।": "ہلنا مت۔",
    "बीस सेकंड में": "بیس سیکنڈ میں", "समोसे लाओ!": "سموسے لاؤ!", "वरना पैसे नहीं!": "ورنہ پیسے نہیں!", "हम्म।": "ہمم۔", "और चटनी कहाँ है?": "اور چٹنی کہاں ہے؟",
    "मैंने कबीर की बाइक में,": "میں نے کبیر کی بائیک میں،", "मिर्च डाल दी!": "مرچ ڈال دی!", "तो फिर मिर्च,": "تو پھر مرچ،", "किसकी बाइक में डाली?": "کس کی بائیک میں ڈالی؟",
    "आग! आग!": "آگ! آگ!", "पानी! पानी!": "پانی! پانی!", "सौ अंडे लाओ!": "سو انڈے لاؤ!", "एक भी टूटा,": "ایک بھی ٹوٹا،", "तो पैसे नहीं!": "تو پیسے نہیں!",
    "शाबाश!": "شاباش!", "ये क्या था?": "یہ کیا تھا؟", "मेरे पास": "میرے پاس", "सबसे तेज़ गाड़ी है!": "سب سے تیز گاڑی ہے!", "अरे! अरे!": "ارے! ارے!",
    "मेरी गाड़ी डूब गई!": "میری گاڑی ڈوب گئی!", "यहाँ का राजा भी,": "یہاں کا راجا بھی،", "मैं ही हूँ!": "میں ہی ہوں!", "अब तो": "اب تو", "मैं ही जीतूँगा!": "میں ہی جیتوں گا!",
    "मैं भी ऊपर जा रहा हूँ!": "میں بھی اوپر جا رہا ہوں!", "कोई मुझे": "کوئی مجھے", "नीचे उतारो!": "نیچے اتارو!"}


def parts(text: str) -> list[str]:
    """The phrases of a line; "|" is a short pause."""
    return [one.strip() for one in text.split("|") if one.strip()]


def acted(line: dict) -> list[tuple]:
    """The phrases of a sheet's line, spoken in its mood. A long "याहू" is a cry, and a question goes up."""

    moods = MOOD[line["who"]]
    rate, pitch, force = moods.get(line.get("mood") or "", next(iter(moods.values())))
    said, out = parts(line["text"]), []
    for i, one in enumerate(said):
        last = i == len(said) - 1
        up = (8 if one.endswith("?") else 0) + (6 if last and len(said) > 1 and one.endswith("!") else 0)
        cry = one.startswith("याहू")
        if line.get("sing"):  # proud and wrong: long notes that jump up and down
            out.append((one, -24, (46, -8, 62, 14)[i % 4], 1.15, 0 if last else .04))
            continue
        out.append((one, -22 if cry else rate, 46 if cry else pitch + up, 1.2 if cry else force, 0 if last else line.get("pause", .07)))
    return out


def of(race: str | dict) -> dict:
    """The lines of one race, in order. `race` is the name of a hand-made race, or a sheet (director.py)."""

    if isinstance(race, dict):
        from app.modules.video_rendering.anime_race import director

        return {key: (line["who"], acted(line)) for key, line in director.spoken(race)}
    return {key: line for key, line in LINES.items() if key.rstrip("0123456789") == {"mountain": "m", "samosa": "s"}.get(race, race)}


def pcm(ffmpeg: str, path: Path, chain: str = "anull"):
    done = subprocess.run([ffmpeg, "-v", "error", "-i", str(path), "-af", chain, "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                          capture_output=True, check=True, timeout=120)
    return np.frombuffer(done.stdout, np.float32).astype(float)


def trim(x):
    """Without the silence around it; soft first and last letters stay."""
    w = int(.01 * SR)
    level = np.sqrt(np.convolve(x ** 2, np.ones(w) / w, "same"))
    loud = np.flatnonzero(level > level.max() * .008)
    return x[max(0, loud[0] - int(.03 * SR)): loud[-1] + int(.07 * SR)]


async def _phrase(gate, ffmpeg: str, clip: Path, who: str, phrase: tuple, urdu: dict):
    import edge_tts

    text, rate, pitch, force, gap = phrase
    name, size, _ = WHO[who]
    async with gate:
        for wait in (2, 6, 20, None):  # the service drops single lines now and then
            try:
                await edge_tts.Communicate(urdu[text] if name.startswith("ur-") else text, name, rate=f"{rate:+d}%", pitch=f"{pitch:+d}Hz").save(str(clip))
                break
            except Exception:
                if wait is None:
                    raise
                await asyncio.sleep(wait)
    x = trim(pcm(ffmpeg, clip, f"aresample=48000,asetrate={int(48000 * size)},aresample=48000,atempo={1 / size:.4f}"))
    return np.concatenate([x / (np.sqrt(np.mean(x ** 2)) + 1e-9) * .12 * force, np.zeros(int(gap * SR))])


async def _lines(ffmpeg: str, race: str | dict, folder: Path) -> dict:
    wanted, urdu = of(race), {**URDU, **(race.get("urdu", {}) if isinstance(race, dict) else {})}
    gate, out = asyncio.Semaphore(6), {}
    made = await asyncio.gather(*[asyncio.gather(*[_phrase(gate, ffmpeg, folder / f"{key}-{n}.mp3", who, one, urdu) for n, one in enumerate(phrases)])
                                  for key, (who, phrases) in wanted.items()])
    for (key, (who, phrases)), parts in zip(wanted.items(), made):
        x, dry = np.concatenate(parts), folder / f"{key}-dry.wav"
        wavfile.write(dry, SR, np.concatenate([x, np.zeros(int(.22 * SR))]).astype(np.float32))
        y = pcm(ffmpeg, dry, WHO[who][2])
        wavfile.write(folder / f"{key}.wav", SR, (y / np.abs(y).max() * .85).astype(np.float32))
        frame = SR // 30
        level = [float(np.sqrt(np.mean(x[i:i + frame] ** 2))) for i in range(0, len(x), frame)]
        out[key] = {"who": who, "text": " ".join(one[0] for one in phrases), "seconds": round(len(x) / SR, 2),
                    "mouth": [round(min(1, one / max(level) * 1.25), 2) for one in level]}
    return out


def make(ffmpeg: str, race: str | dict, folder: Path) -> dict:
    """Writes one WAV per line of this race into `folder`. Returns who says what, how long it takes and the mouth for every frame."""

    folder.mkdir(parents=True, exist_ok=True)
    return asyncio.run(_lines(ffmpeg, race, folder))


def words(race: str | dict) -> list[str]:
    return [" ".join(one[0] for one in phrases) for _, phrases in of(race).values()]
