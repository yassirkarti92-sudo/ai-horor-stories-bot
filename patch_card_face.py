"""Run once in the repo folder: python patch_card_face.py
Adds faces + the card prop, and speeds up rendering."""
from pathlib import Path


def patch(fname, pairs):
    p = Path(fname)
    s = p.read_text(encoding="utf-8")
    for old, new in pairs:
        if old not in s:
            raise SystemExit(f"{fname}: text not found:\n{old[:80]}")
        s = s.replace(old, new, 1)
    p.write_text(s, encoding="utf-8")
    print("patched", fname)


FACE = '''def face(hp, s, skin):
    dark = (0.02, 0.02, 0.02)
    for x in (-0.055, 0.055):
        attach(shape("ball", (x * s, -0.125 * s, 1.63 * s), (0.028 * s,), (1, 1, 1)), hp)
        attach(shape("ball", (x * s, -0.148 * s, 1.63 * s), (0.014 * s,), dark), hp)
        attach(shape("box", (x * s, -0.135 * s, 1.67 * s),
                     (0.06 * s, 0.015 * s, 0.01 * s), dark), hp)
    attach(shape("ball", (0, -0.15 * s, 1.595 * s), (0.02 * s,), skin), hp)
    attach(shape("box", (0, -0.14 * s, 1.54 * s), (0.07 * s, 0.015 * s, 0.014 * s),
                 (0.25, 0.05, 0.05)), hp)


def build_character(kind):'''

CARD = '''def build_card(text):
    cy, cz = -2.0, 1.4
    shape("box", (0, cy, cz), (1.2, 0.03, 1.6), (0.93, 0.9, 0.8), emit=0.5)
    lines = textwrap.wrap(text, 10) or [text]
    size = min(0.2, 1.0 / (0.62 * max(len(l) for l in lines)), 1.3 / (1.25 * len(lines)))
    bpy.ops.object.text_add(location=(0, cy - 0.025, cz), rotation=(math.pi / 2, 0, 0))
    o = bpy.context.object
    o.data.body = "\\n".join(lines)
    o.data.size = size
    o.data.align_x = "CENTER"
    o.data.align_y = "CENTER"
    o.data.extrude = 0.005
    o.data.materials.append(material((0.4, 0.02, 0.02)))
    make_light("POINT", (0, cy - 1.5, cz + 0.8), 150)


# ------------------------------------------------------------ camera'''

OLD_LOOP = '''        if hero is None:
            pose(beast, anim, t, p, dur, rng)
            focus_rig = beast
        else:
            pose(hero, anim, t, p, dur, rng)
            focus_rig = hero
            if beast:
                if anim in ("walk", "run", "crawl"):
                    pose(beast, anim, t, p, dur, rng, x_shift=-1.6)
                else:
                    pose_creature_behind(beast, t, p)
        bpy.context.view_layer.update()
        c = focus_rig["root"].location
        place_camera(cam, target, cfg["camera"], p, (c.x, c.y, 1.2))
'''
NEW_LOOP = '''        if card:
            place_camera(cam, target, "card", p, (0, 0, 0))
        else:
            if hero is None:
                pose(beast, anim, t, p, dur, rng)
                focus_rig = beast
            else:
                pose(hero, anim, t, p, dur, rng)
                focus_rig = hero
                if beast:
                    if anim in ("walk", "run", "crawl"):
                        pose(beast, anim, t, p, dur, rng, x_shift=-1.6)
                    else:
                        pose_creature_behind(beast, t, p)
            bpy.context.view_layer.update()
            c = focus_rig["root"].location
            place_camera(cam, target, cfg["camera"], p, (c.x, c.y, 1.2))
'''

patch("blender_render.py", [
    ("import sys\n\nimport bpy", "import sys\nimport textwrap\n\nimport bpy"),
    ("def build_character(kind):", FACE),
    ('''            attach(shape("ball", (x * s, -0.13 * s, 1.62 * s), (er * s,), ecol, emit=eemit), hp)
    extras(kind, s, root, hp)''',
     '''            attach(shape("ball", (x * s, -0.13 * s, 1.62 * s), (er * s,), ecol, emit=eemit), hp)
    else:
        face(hp, s, c["head"])
    extras(kind, s, root, hp)'''),
    ("# ------------------------------------------------------------ camera", CARD),
    ("    else:  # static\n        cam.location = (0, -6.5, 1.7)",
     '''    elif mode == "card":
        cam.location = (0, lerp(-5.4, -4.6, p), 1.4)
        target.location = (0, -2.0, 1.4)
    else:  # static
        cam.location = (0, -6.5, 1.7)'''),
    ('    hero_kind, beast_kind = GROUPS[cfg["character"]]\n',
     '''    hero_kind, beast_kind = GROUPS[cfg["character"]]
    card = cfg["card"]
    if card:
        build_card(card)
        hero_kind = beast_kind = None
'''),
    (OLD_LOOP, NEW_LOOP),
])

patch("catalog.py", [
    ('"you, the main character (faceless mannequin)"',
     '"you, the main character (mannequin with a simple face)"'),
    ('        "effect": pick("effect", EFFECTS, ""),\n',
     '        "effect": pick("effect", EFFECTS, ""),\n'
     '        "card": " ".join(str(seg.get("card", "")).split()).upper()[:60],\n'),
])

patch("make_video.py", [
    ('- "sfx": use it on at most 2 segments',
     '- "card": ONLY when the segment says you see or read a card, note, sign or message: '
     'the exact words written on it, UPPERCASE, max 8 simple words, matching the story. '
     'The shot becomes a close-up of that card. Use it at most once in the story. Otherwise "".\n'
     '- "sfx": use it on at most 2 segments'),
    ('"effect": "", "sfx": ""}}]}}', '"effect": "", "card": "", "sfx": ""}}]}}'),
])

# ---- faster rendering
patch("blender_render.py", [
    ("sc.eevee.taa_render_samples = 8", "sc.eevee.taa_render_samples = 2"),
    ('("use_gtao", True)', '("use_gtao", False)'),
])
patch("make_video.py", [
    ("RENDER_FPS = 15 ", "RENDER_FPS = 10 "),
    ("RENDER_W, RENDER_H = 540, 960", "RENDER_W, RENDER_H = 432, 768"),
])
