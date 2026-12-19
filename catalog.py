"""The contract between Gemini and Blender.

Every name below must exist in blender_render.py. Gemini may only pick names
from these lists. To add a new place, character, animation, camera move or
effect: build it in blender_render.py, then add its name here.
"""

PLACES = {
    "subway_platform": "empty subway platform at night, a bench, a departure board and a driver's booth with a note on the glass",
    "apartment": "small apartment room with a bed, a door and a window",
    "night_street": "dark street with a lamp post, a bench and a shop front",
    "bedroom": "home bedroom at night: bed, nightstand lamp, wardrobe, window",
    "kitchen": "home kitchen: counter, cabinets, fridge, table and a chair",
    "living_room": "home living room: sofa and a glowing TV",
    "bathroom": "home bathroom: bathtub, sink, mirror and a toilet",
    "hallway": "long home hallway with many closed doors and a door at the end",
    "road": "empty country road at night with fields, trees, a parked red car and a bench",
    "city_street": "city street at night with tall buildings, lit windows, parked cars, a lamp post and a bench",
}

CHARACTERS = {
    "mannequin": "you, the main character (faceless mannequin)",
    "shadow": "tall black creature with glowing white eyes, alone in the shot",
    "both": "you in front and the black creature right behind you",
    "girl": "a young woman with long hair and a dress, alone in the shot",
    "man": "an ordinary man in a green jacket, alone in the shot",
    "policeman": "a policeman with a cap and a badge, alone in the shot",
    "monster": "huge green monster with long arms, horns and glowing red eyes, alone in the shot",
    "girl_monster": "the girl in front and the monster right behind her",
    "man_monster": "the man in front and the monster right behind him",
    "policeman_monster": "the policeman in front and the monster right behind him",
}

ANIMATIONS = {
    "stand": "standing still",
    "walk": "walking from left to right",
    "run": "running from left to right",
    "sit": "walking to the seat and sitting down",
    "look_around": "standing and turning the head nervously",
    "shiver": "standing and shaking with fear",
    "turn_around": "slowly turning around to face away from the camera",
    "wave": "standing and waving with the right arm",
    "hands_up": "standing with both hands up, surrendering or terrified",
    "point": "standing and pointing forward with the right arm",
    "crouch": "crouching down to hide",
    "crawl": "crawling on the floor from left to right",
    "collapse": "falling backward onto the floor",
    "phone": "standing and holding a glowing phone in the right hand",
}

CAMERAS = {
    "static": "fixed wide shot",
    "push_in": "slow move toward the character",
    "pull_out": "slow move away from the character",
    "pan_left": "camera turns slowly to the left",
    "pan_right": "camera turns slowly to the right",
    "low_angle": "camera near the floor looking up",
    "follow": "camera follows the character",
}

EFFECTS = {
    "": "no effect",
    "lights_out": "all lights flicker and go out",
    "tear_apart": "the whole place is torn apart and flies away",
    "shake": "the camera shakes",
    "gates_close": "metal gates slam shut in front of you (subway_platform)",
    "headlights": "two train headlights come closer from the dark tunnel (subway_platform)",
    "train_arrive": "a train glides in, stops and its doors open (subway_platform)",
    "train_here": "a train stands with its doors open (subway_platform)",
    "doors_close": "the open train doors slowly close (subway_platform)",
}


def describe(options):
    return "; ".join(f"{k or 'empty'} = {v}" for k, v in options.items())


def clean_shot(seg, default_place=None):
    """Return a shot dict where every value is guaranteed to exist."""
    def pick(name, options, default):
        v = str(seg.get(name, default)).strip().lower()
        return v if v in options else default

    return {
        "place": pick("place", PLACES, default_place or next(iter(PLACES))),
        "character": pick("character", CHARACTERS, "mannequin"),
        "animation": pick("animation", ANIMATIONS, "stand"),
        "camera": pick("camera", CAMERAS, "static"),
        "effect": pick("effect", EFFECTS, ""),
    }
