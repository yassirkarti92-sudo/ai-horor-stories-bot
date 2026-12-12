"""The contract between Gemini and Blender.

Every name below must exist in blender_render.py. Gemini may only pick names
from these lists. To add a new place, character, animation, camera move or
effect: build it in blender_render.py, then add its name here.
"""

PLACES = {
    "subway_platform": "empty subway platform at night, a bench and a parked train",
    "apartment": "small apartment room with a bed, a door and a window",
    "night_street": "dark street with a lamp post, a bench and a shop front",
}

CHARACTERS = {
    "mannequin": "you, the main character",
    "shadow": "tall black creature with glowing white eyes, alone in the shot",
    "both": "you in front and the creature right behind you",
}

ANIMATIONS = {
    "stand": "standing still",
    "walk": "walking from left to right",
    "run": "running from left to right",
    "sit": "walking to the seat and sitting down",
    "look_around": "standing and turning the head nervously",
    "shiver": "standing and shaking with fear",
    "turn_around": "slowly turning around to face away from the camera",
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
