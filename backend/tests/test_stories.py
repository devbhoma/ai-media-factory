

def test_hindi_premises_are_compared_by_whole_words():
    """Vowel signs used to split Hindi into single letters, so any two Hindi premises looked like duplicates."""
    from app.modules.stories.similarity import PREMISE_DUPLICATE, cosine, premise_vector

    sky = ("चीकू दादी से पूछता है कि आसमान नीला क्यों दिखता है। दादी बताती हैं कि सूरज की रोशनी में सारे रंग "
           "होते हैं और हवा नीले रंग को सबसे ज़्यादा बिखेरती है।")
    sea = ("चीकू दादी से पूछता है कि समुद्र का पानी खारा क्यों होता है। दादी बताती हैं कि बारिश चट्टानों से नमक "
           "घोलकर नदियों के रास्ते समुद्र तक ले जाती है।")
    sky_again = ("चीकू दादी से पूछता है कि आसमान का रंग नीला क्यों होता है। दादी समझाती हैं कि हवा सूरज की रोशनी "
                 "के नीले रंग को चारों ओर बिखेर देती है।")
    assert cosine(premise_vector(sky), premise_vector(sea)) < PREMISE_DUPLICATE
    assert cosine(premise_vector(sky), premise_vector(sky_again)) >= PREMISE_DUPLICATE


def test_hindi_lines_with_letters_from_another_script_are_caught():
    from app.textutil import foreign_letters

    assert foreign_letters("भाई चारों طرف से दुश्मन आ गए") == "طرف"
    assert foreign_letters("WiFi का पासवर्ड, café में") == ""  # English words are fine in Hindi lines
    assert foreign_letters("") == ""
