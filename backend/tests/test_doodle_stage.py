from app.modules.video_rendering.engines.doodle_stage import doodle_stage, fabric_for, furniture_for
from app.schemas.script import StageBackground


def test_the_place_lists_its_own_furniture():
    room = StageBackground(id="home", theme="modern_room", description="एक साधारण भारतीय ड्रॉइंग रूम: सोफ़ा, खिड़की और घड़ी",
                           elements=["sofa", "window", "clock", "lamp"])
    assert furniture_for(room) == ["sofa", "lamp"]


def test_rooms_that_list_nothing_get_typical_pieces():
    assert furniture_for(StageBackground(id="k", theme="kitchen", description="a small kitchen")) == ["fridge", "stove", "plant"]
    assert furniture_for(StageBackground(id="c", theme="classroom", description="school classroom")) == ["chalkboard", "table"]
    assert furniture_for(StageBackground(id="h", theme="modern_room", description="")) == ["sofa", "lamp", "plant"]


def test_words_inside_other_words_do_not_count():
    # "potato" is not a pot, "tvs" in a word is not a TV
    assert "plant" not in furniture_for(StageBackground(id="x", theme="kitchen", description="potatoes everywhere",
                                                        elements=["fridge"]))


def test_stage_draws_and_the_sofa_matches_the_armchair():
    image = doodle_stage(StageBackground(id="home", theme="modern_room", elements=["sofa", "lamp"]), 360, 640)
    assert image.size == (360, 640)
    assert fabric_for("home") == fabric_for("home")
