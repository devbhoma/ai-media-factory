"""Words that must not appear in titles, stories or scripts.

FRANCHISE_TERMS: other people's characters, franchises, games and brands, in English, Hindi script and
common transliterations. Using them invites copyright claims and misleads viewers, and on a
made-for-kids channel it is also against YouTube's policy on misleading family content.

KIDS_UNSAFE_TERMS: themes not suitable for a made-for-kids channel. Matched only for those channels. A video
check failure blocks publishing, so ambiguous words are listed as phrases ("बम" alone is also a chant, "चाकू" a
kitchen knife, "shoot" a video shoot); Hindi terms also match their longer forms (शराब → शराबी).

Single words that are also everyday words ("frozen lake", "woody forest", "sonic boom")
are listed only in their unambiguous forms, so ordinary stories are not blocked.

Each channel can add its own terms (Channel.blocked_terms) without a code change.
"""

FRANCHISE_TERMS: tuple[str, ...] = (
    # Animation and kids franchises
    "mickey mouse", "minnie mouse", "donald duck", "peppa pig", "tom and jerry", "paw patrol", "cocomelon",
    "spongebob", "bluey", "minions", "pikachu", "pokemon", "pokémon", "doraemon", "nobita", "shinchan",
    "shin-chan", "chhota bheem", "chota bheem", "motu patlu", "oggy", "masha and the bear", "baby shark",
    "disney frozen", "frozen 2", "elsa and anna", "olaf", "lion king", "toy story", "buzz lightyear", "shrek", "pinocchio",
    "barbie", "hello kitty", "teletubbies", "sesame street", "elmo", "dora the explorer", "ben 10", "naruto",
    "goku", "dragon ball", "power rangers", "transformers", "optimus prime", "lego", "hot wheels", "pj masks",
    "gattu batuk", "little singham", "roll no 21", "bal ganesh", "krishna aur balram",
    # Superheroes and film franchises
    "spider-man", "spiderman", "batman", "superman", "iron man", "ironman", "incredible hulk", "thor odinson", "avengers",
    "captain america", "wonder woman", "harry potter", "hogwarts", "star wars", "darth vader", "jedi",
    "marvel", "disney", "pixar", "dreamworks", "krrish", "shaktimaan",
    # Games
    "minecraft", "fortnite", "roblox", "free fire", "pubg", "bgmi", "among us", "mario", "mario kart", "luigi", "sonic the hedgehog",
    "nintendo", "playstation", "xbox", "angry birds", "subway surfers", "temple run", "candy crush",
    "geometry dash", "five nights at freddy", "poppy playtime", "huggy wuggy", "skibidi",
    # Hindi script
    "पिकाचु", "पिकाचू", "पोकेमॉन", "पोकेमोन", "डोरेमोन", "डोरेमॉन", "नोबिता", "शिनचैन", "शिनचान", "छोटा भीम",
    "मोटू पतलू", "ऑगी", "मिकी माउस", "पेप्पा पिग", "टॉम एंड जेरी", "स्पाइडरमैन", "स्पाइडर-मैन", "बैटमैन",
    "सुपरमैन", "आयरन मैन", "एवेंजर्स", "हैरी पॉटर", "मारियो", "माइनक्राफ्ट", "फोर्टनाइट",
    "रोबलॉक्स", "फ्री फायर", "पबजी", "बार्बी", "मिनियंस", "बेन 10", "नारुतो", "गोकू",
    "शक्तिमान", "डिज्नी", "मार्वल", "लेगो", "स्किबिडी", "हग्गी वग्गी",
)

KIDS_UNSAFE_TERMS: tuple[str, ...] = (
    "blood", "bloody", "gore", "kill", "killed", "killing", "murder", "suicide", "self-harm", "gun", "pistol",
    "rifle", "shot him", "shot her", "stab", "knife attack", "bomb blast", "terrorist", "war crime", "torture", "horror",
    "creepy", "demon", "possessed", "drugs", "alcohol", "beer", "wine", "cigarette", "vape",
    "gambling", "casino", "betting", "sexy", "dating", "romance", "prank call", "dangerous challenge",
    "खून", "हत्या", "मार डाला", "मार डालो", "आत्महत्या", "बंदूक", "पिस्तौल", "गोली मार", "चाकू मार", "बम धमाका", "बम विस्फोट",
    "आतंकवादी", "डरावना भूत", "चुड़ैल", "शराब", "सिगरेट", "नशा", "जुआ", "सट्टा", "रोमांस",
)
