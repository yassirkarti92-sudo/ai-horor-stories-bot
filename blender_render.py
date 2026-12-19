"""Renders the video frames.

Run: blender -b -P blender_render.py -- shots.json frames_dir
shots.json: {"fps": 15, "width": 540, "height": 960,
             "shots": [{"place", "character", "animation", "camera",
                        "effect", "frames"}, ...]}

Nothing is keyframed: for every frame the code sets the pose directly and
renders it, so the same shot always gives the same result.
"""
import json
import math
import os
import random
import sys

import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import catalog  # noqa: E402

BASE = Vector((0.0, -0.8, 0.0))   # where the main character stands
SEAT = Vector((0.0, 0.2, 0.45))   # every place has a seat here (top at z=0.45)
_MATS = {}
TRAIN_EFFECTS = ("train_arrive", "train_here", "doors_close")


# ------------------------------------------------------------ small helpers
def smooth(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def lerp(a, b, k):
    return a + (b - a) * k


def material(color, emit=0.0):
    key = (tuple(color), emit)
    if key in _MATS:
        return _MATS[key]
    m = bpy.data.materials.new(f"m{len(_MATS)}")
    m.use_nodes = True
    bsdf = m.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*color, 1)
    bsdf.inputs["Roughness"].default_value = 0.9
    if emit > 0:
        bsdf.inputs["Emission Color"].default_value = (*color, 1)
        bsdf.inputs["Emission Strength"].default_value = emit
    _MATS[key] = m
    return m


def shape(kind, loc, dims, color, rot=(0, 0, 0), emit=0.0):
    """kind: box (dims = x,y,z size), cyl (dims = radius, height), ball (dims = radius)."""
    if kind == "box":
        bpy.ops.mesh.primitive_cube_add(size=1, location=loc)
        bpy.context.object.scale = dims
    elif kind == "cyl":
        bpy.ops.mesh.primitive_cylinder_add(radius=dims[0], depth=dims[1],
                                            vertices=12, location=loc)
    else:
        bpy.ops.mesh.primitive_uv_sphere_add(radius=dims[0], segments=16,
                                             ring_count=8, location=loc)
    o = bpy.context.object
    o.rotation_euler = rot
    o.data.materials.append(material(color, emit))
    return o


def make_light(kind, loc, energy, color=(1, 1, 1), size=2.0):
    data = bpy.data.lights.new("light", kind)
    data.energy = energy
    data.color = color
    if kind == "AREA":
        data.shape = "RECTANGLE"
        data.size = size
        data.size_y = size
    o = bpy.data.objects.new("light", data)
    o.location = loc
    if kind == "SUN":
        o.rotation_euler = (math.radians(60), 0, 0)   # shines from the camera side
    bpy.context.scene.collection.objects.link(o)
    return o


def fill(lights, strength):
    """Soft light from the camera side so the characters are never pitch black."""
    lights.append((make_light("SUN", (0, -8, 6), strength, (0.75, 0.85, 1.0)), strength))


def clear_scene():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    for d in list(bpy.data.meshes):
        bpy.data.meshes.remove(d)
    for d in list(bpy.data.lights):
        bpy.data.lights.remove(d)


def set_world(color):
    w = bpy.data.worlds.get("world") or bpy.data.worlds.new("world")
    bpy.context.scene.world = w
    w.use_nodes = True
    bg = w.node_tree.nodes["Background"]
    bg.inputs[0].default_value = (*color, 1)
    bg.inputs[1].default_value = 1.0


# ------------------------------------------------------------ places
# Each builder returns {"parts": [...], "lights": [(light, energy)]}.
# "parts" are the loose pieces that fly apart in the tear_apart effect.
def bench(parts, x, y, color):
    parts.append(shape("box", (x, y, 0.45), (2.0, 0.5, 0.08), color))
    parts.append(shape("box", (x - 0.8, y, 0.22), (0.08, 0.45, 0.44), (0.1, 0.1, 0.1)))
    parts.append(shape("box", (x + 0.8, y, 0.22), (0.08, 0.45, 0.44), (0.1, 0.1, 0.1)))


def chair(parts, x, y, color):
    """Seat top at z=0.45."""
    parts.append(shape("box", (x, y, 0.42), (0.5, 0.5, 0.06), color))
    parts.append(shape("box", (x, y, 0.2), (0.4, 0.4, 0.4), (0.1, 0.08, 0.06)))
    parts.append(shape("box", (x, y + 0.23, 0.85), (0.5, 0.05, 0.8), color))


def room_shell(parts, wall, floor, ceil=(0.3, 0.3, 0.3)):
    shape("box", (0, 0, -0.1), (9, 9, 0.2), floor)
    parts.append(shape("box", (0, 4, 1.5), (9, 0.2, 3), wall))
    parts.append(shape("box", (-4.5, 0, 1.5), (0.2, 9, 3), wall))
    parts.append(shape("box", (4.5, 0, 1.5), (0.2, 9, 3), wall))
    parts.append(shape("box", (0, 0, 3.1), (9, 9, 0.2), ceil))


def build_subway_platform():
    parts, lights, train, lamps = [], [], [], []
    shape("box", (0, -2, -0.1), (16, 12, 0.2), (0.22, 0.22, 0.24))            # floor

    def tpart(obj, kind=""):
        parts.append(obj)
        train.append((obj, obj.location.copy(), kind))

    # train (only shown with the train effects): body, windows, doorway, two doors
    tpart(shape("box", (0, 3.4, 1.9), (14, 2.4, 3.0), (0.25, 0.3, 0.4)))
    for i in range(6):
        tpart(shape("box", (-5.5 + i * 2.2, 2.18, 2.6), (1.4, 0.05, 0.7),
                    (0.6, 0.8, 1.0), emit=0.8))
    tpart(shape("box", (0, 2.17, 1.1), (2.0, 0.04, 2.0), (1.0, 0.85, 0.55), emit=1.5))
    tpart(shape("box", (-0.5, 2.12, 1.1), (1.0, 0.06, 2.0), (0.45, 0.5, 0.55)), "dl")
    tpart(shape("box", (0.5, 2.12, 1.1), (1.0, 0.06, 2.0), (0.45, 0.5, 0.55)), "dr")

    parts.append(shape("box", (0, 3.3, 3.9), (16, 3, 0.3), (0.15, 0.15, 0.17)))  # ceiling
    for x in (-4.5, 4.5):
        parts.append(shape("cyl", (x, 1.4, 1.8), (0.25, 3.6), (0.3, 0.3, 0.32)))
    bench(parts, 0.0, 0.2, (0.85, 0.35, 0.05))

    # departure board hanging from the ceiling
    parts.append(shape("box", (2.5, 1.2, 3.0), (1.6, 0.1, 0.5), (0.05, 0.03, 0.02)))
    parts.append(shape("box", (2.5, 1.14, 3.0), (1.4, 0.03, 0.3), (1.0, 0.35, 0.1), emit=3.0))
    # driver's booth with a paper note taped to the glass
    parts.append(shape("box", (-2.2, 0.9, 1.2), (1.8, 1.2, 2.4), (0.1, 0.1, 0.12)))
    parts.append(shape("box", (-2.2, 0.29, 1.5), (1.4, 0.03, 1.0), (0.4, 0.6, 0.7), emit=0.6))
    parts.append(shape("box", (-2.2, 0.26, 1.5), (0.45, 0.02, 0.6), (1.0, 1.0, 0.95), emit=1.0))

    # two headlights far away in the tunnel (only shown with the headlights effect)
    for x in (-0.7, 0.7):
        lamps.append(shape("ball", (x, 30, 1.2), (0.18,), (1.0, 0.95, 0.8), emit=40.0))

    for x in (-4, 0, 4):
        lights.append((make_light("AREA", (x, -0.5, 3.4), 250, (0.8, 0.9, 1.0), 2.5), 250))
    fill(lights, 1.0)
    set_world((0.01, 0.012, 0.016))
    return {"parts": parts, "lights": lights, "train": train, "lamps": lamps}


def build_apartment():
    parts, lights = [], []
    shape("box", (0, 0, -0.1), (9, 9, 0.2), (0.3, 0.22, 0.15))                 # floor
    parts.append(shape("box", (0, 4, 1.5), (9, 0.2, 3), (0.4, 0.38, 0.35)))      # back wall
    parts.append(shape("box", (-4.5, 0, 1.5), (0.2, 9, 3), (0.4, 0.38, 0.35)))   # left wall
    parts.append(shape("box", (4.5, 0, 1.5), (0.2, 9, 3), (0.4, 0.38, 0.35)))    # right wall
    parts.append(shape("box", (0, 0, 3.1), (9, 9, 0.2), (0.35, 0.33, 0.3)))      # ceiling
    parts.append(shape("box", (0, 1.0, 0.225), (2.0, 1.6, 0.45), (0.5, 0.15, 0.15)))  # bed
    parts.append(shape("box", (-2.5, 3.85, 1.0), (1.0, 0.1, 2.0), (0.12, 0.08, 0.05)))  # door
    parts.append(shape("box", (2.2, 3.85, 1.7), (1.2, 0.05, 1.4), (0.3, 0.4, 0.8), emit=1.0))
    lights.append((make_light("POINT", (0, 0.5, 2.3), 120, (1.0, 0.75, 0.5)), 120))
    fill(lights, 0.8)
    set_world((0.01, 0.01, 0.012))
    return {"parts": parts, "lights": lights}


def build_night_street():
    parts, lights = [], []
    shape("box", (0, 0, -0.1), (30, 30, 0.2), (0.1, 0.1, 0.12))                # road
    parts.append(shape("box", (0, 4.2, 2.0), (12, 1.2, 4.0), (0.3, 0.2, 0.18)))  # shop
    parts.append(shape("box", (-2.0, 3.55, 1.3), (3.0, 0.05, 1.5), (1.0, 0.8, 0.5), emit=1.2))
    parts.append(shape("box", (2.5, 3.55, 1.0), (1.1, 0.05, 2.0), (0.1, 0.07, 0.05)))
    parts.append(shape("cyl", (-3.5, 1.8, 2.3), (0.08, 4.6), (0.1, 0.1, 0.1)))   # lamp post
    parts.append(shape("ball", (-3.5, 1.8, 4.7), (0.25,), (1.0, 0.9, 0.6), emit=8.0))
    bench(parts, 0.0, 0.2, (0.2, 0.15, 0.1))
    lights.append((make_light("POINT", (-3.5, 1.8, 4.5), 900, (1.0, 0.85, 0.55)), 900))
    fill(lights, 0.9)
    set_world((0.008, 0.012, 0.03))
    return {"parts": parts, "lights": lights}


def build_bedroom():
    parts, lights = [], []
    room_shell(parts, (0.32, 0.3, 0.4), (0.28, 0.2, 0.14))
    parts.append(shape("box", (0, 1.0, 0.225), (2.0, 1.6, 0.45), (0.45, 0.12, 0.15)))   # bed
    parts.append(shape("box", (0, 1.55, 0.52), (0.9, 0.3, 0.12), (0.9, 0.9, 0.9)))      # pillow
    parts.append(shape("box", (0, 1.85, 0.7), (2.1, 0.1, 1.0), (0.15, 0.09, 0.05)))     # headboard
    parts.append(shape("box", (1.5, 1.6, 0.3), (0.5, 0.5, 0.6), (0.2, 0.12, 0.07)))     # nightstand
    parts.append(shape("ball", (1.5, 1.6, 0.72), (0.12,), (1.0, 0.8, 0.5), emit=6.0))   # lamp
    parts.append(shape("box", (-3.4, 3.4, 1.1), (1.4, 0.8, 2.2), (0.18, 0.1, 0.06)))    # wardrobe
    parts.append(shape("box", (2.2, 3.85, 1.7), (1.2, 0.05, 1.4), (0.3, 0.4, 0.8), emit=1.0))
    lights.append((make_light("POINT", (1.5, 1.4, 0.9), 70, (1.0, 0.75, 0.5)), 70))
    fill(lights, 0.7)
    set_world((0.01, 0.01, 0.014))
    return {"parts": parts, "lights": lights}


def build_kitchen():
    parts, lights = [], []
    room_shell(parts, (0.55, 0.55, 0.5), (0.35, 0.35, 0.33), (0.6, 0.6, 0.6))
    parts.append(shape("box", (-1.8, 3.5, 0.45), (4.2, 0.8, 0.9), (0.4, 0.3, 0.2)))     # counter
    parts.append(shape("box", (-1.8, 3.5, 0.92), (4.2, 0.85, 0.05), (0.7, 0.7, 0.7)))   # worktop
    parts.append(shape("box", (-1.8, 3.75, 2.1), (4.2, 0.4, 0.8), (0.4, 0.3, 0.2)))     # cabinets
    parts.append(shape("box", (3.0, 3.5, 1.0), (0.9, 0.8, 2.0), (0.8, 0.8, 0.82)))      # fridge
    parts.append(shape("box", (0, 1.5, 0.72), (1.4, 0.9, 0.06), (0.5, 0.35, 0.2)))      # table
    parts.append(shape("cyl", (0, 1.5, 0.36), (0.06, 0.72), (0.3, 0.2, 0.1)))
    chair(parts, 0.0, 0.2, (0.5, 0.35, 0.2))                                            # at SEAT
    lights.append((make_light("AREA", (0, 1.0, 3.0), 220, (0.85, 1.0, 0.9), 2.0), 220))
    fill(lights, 0.6)
    set_world((0.01, 0.012, 0.01))
    return {"parts": parts, "lights": lights}


def build_living_room():
    parts, lights = [], []
    room_shell(parts, (0.35, 0.3, 0.28), (0.25, 0.17, 0.12))
    parts.append(shape("box", (0, 0.6, 0.225), (2.2, 1.0, 0.45), (0.45, 0.15, 0.12)))   # sofa seat
    parts.append(shape("box", (0, 1.15, 0.75), (2.2, 0.15, 0.6), (0.4, 0.12, 0.1)))     # sofa back
    for x in (-1.2, 1.2):
        parts.append(shape("box", (x, 0.6, 0.35), (0.2, 1.0, 0.7), (0.4, 0.12, 0.1)))   # arms
    parts.append(shape("box", (0, 3.6, 0.3), (2.4, 0.5, 0.6), (0.12, 0.08, 0.05)))      # tv stand
    parts.append(shape("box", (0, 3.85, 1.25), (2.0, 0.1, 1.1), (0.4, 0.6, 1.0), emit=1.5))  # tv
    parts.append(shape("cyl", (-3.2, 3.2, 0.8), (0.05, 1.6), (0.1, 0.1, 0.1)))          # floor lamp
    parts.append(shape("ball", (-3.2, 3.2, 1.7), (0.2,), (1.0, 0.8, 0.5), emit=5.0))
    lights.append((make_light("POINT", (0, 3.0, 1.3), 90, (0.4, 0.6, 1.0)), 90))
    lights.append((make_light("POINT", (-3.2, 3.0, 1.7), 60, (1.0, 0.8, 0.5)), 60))
    fill(lights, 0.6)
    set_world((0.008, 0.01, 0.014))
    return {"parts": parts, "lights": lights}


def build_bathroom():
    parts, lights = [], []
    room_shell(parts, (0.55, 0.65, 0.65), (0.3, 0.35, 0.35), (0.6, 0.65, 0.65))
    parts.append(shape("box", (-3.0, 2.8, 0.35), (2.4, 1.2, 0.7), (0.9, 0.9, 0.92)))    # tub
    parts.append(shape("box", (0, 0.45, 0.225), (0.5, 0.7, 0.45), (0.9, 0.9, 0.92)))    # toilet (SEAT)
    parts.append(shape("box", (0, 0.85, 0.75), (0.5, 0.2, 0.5), (0.9, 0.9, 0.92)))      # tank
    parts.append(shape("cyl", (2.8, 3.6, 0.45), (0.12, 0.9), (0.85, 0.85, 0.88)))       # sink
    parts.append(shape("box", (2.8, 3.55, 0.92), (0.9, 0.5, 0.12), (0.9, 0.9, 0.92)))
    parts.append(shape("box", (2.8, 3.88, 1.75), (0.9, 0.04, 1.1), (0.7, 0.85, 0.9), emit=0.6))  # mirror
    lights.append((make_light("POINT", (0, 1.0, 2.6), 130, (0.8, 1.0, 1.0)), 130))
    fill(lights, 0.6)
    set_world((0.01, 0.014, 0.014))
    return {"parts": parts, "lights": lights}


def build_hallway():
    parts, lights = [], []
    shape("box", (0, 0, -0.1), (5, 24, 0.2), (0.25, 0.17, 0.12))                        # floor
    parts.append(shape("box", (0, 0, 3.1), (5, 24, 0.2), (0.3, 0.3, 0.3)))              # ceiling
    parts.append(shape("box", (-2.5, 0, 1.5), (0.2, 24, 3), (0.38, 0.34, 0.3)))         # walls
    parts.append(shape("box", (2.5, 0, 1.5), (0.2, 24, 3), (0.38, 0.34, 0.3)))
    parts.append(shape("box", (0, 6.0, 1.5), (5, 0.2, 3), (0.38, 0.34, 0.3)))           # end wall
    parts.append(shape("box", (0, 5.85, 1.0), (1.0, 0.05, 2.0), (0.1, 0.06, 0.04)))     # end door
    for y in (-1.0, 1.5, 3.5):
        for x in (-2.38, 2.38):
            parts.append(shape("box", (x, y, 1.0), (0.05, 0.9, 2.0), (0.13, 0.08, 0.05)))
    chair(parts, 0.0, 0.2, (0.3, 0.2, 0.12))                                            # at SEAT
    for y in (-1.0, 2.0, 5.0):
        lights.append((make_light("POINT", (0, y, 2.7), 90, (1.0, 0.8, 0.5)), 90))
    fill(lights, 0.6)
    set_world((0.008, 0.008, 0.01))
    return {"parts": parts, "lights": lights}


def car(parts, x, y, color):
    """Parked car, length along x."""
    parts.append(shape("box", (x, y, 0.5), (4.2, 1.8, 0.7), color))
    parts.append(shape("box", (x - 0.2, y, 1.05), (2.2, 1.6, 0.5), color))
    parts.append(shape("box", (x - 0.2, y, 1.07), (2.25, 1.65, 0.38), (0.03, 0.04, 0.06)))
    for wx in (-1.3, 1.3):
        for wy in (-0.9, 0.9):
            parts.append(shape("cyl", (x + wx, y + wy, 0.3), (0.3, 0.25), (0.02, 0.02, 0.02),
                               rot=(math.pi / 2, 0, 0)))
    for wy in (-0.55, 0.55):
        parts.append(shape("box", (x + 2.1, y + wy, 0.55), (0.05, 0.3, 0.15),
                           (1.0, 0.9, 0.6), emit=5.0))


def build_road():
    parts, lights = [], []
    shape("box", (0, 0, -0.1), (60, 40, 0.2), (0.03, 0.06, 0.03))                      # grass
    parts.append(shape("box", (0, 3.2, -0.08), (60, 5, 0.2), (0.08, 0.08, 0.09)))      # road
    for x in range(-12, 13, 3):
        parts.append(shape("box", (x, 3.2, 0.03), (1.2, 0.12, 0.02), (0.9, 0.8, 0.3), emit=0.5))
    for x in range(-14, 15, 4):
        parts.append(shape("cyl", (x, 9, 1.5), (0.15, 3.0), (0.08, 0.05, 0.03)))
        parts.append(shape("ball", (x, 9, 3.6), (1.2,), (0.03, 0.08, 0.04)))
    car(parts, -3.5, 3.2, (0.5, 0.05, 0.05))
    bench(parts, 0.0, 0.2, (0.2, 0.15, 0.1))
    parts.append(shape("ball", (6, 14, 9), (1.0,), (0.8, 0.9, 1.0), emit=10.0))          # moon
    lights.append((make_light("POINT", (-3.5, 2.0, 2.5), 300, (1.0, 0.9, 0.7)), 300))
    fill(lights, 0.8)
    set_world((0.006, 0.01, 0.025))
    return {"parts": parts, "lights": lights}


def build_city_street():
    parts, lights = [], []
    shape("box", (0, 0, -0.1), (60, 30, 0.2), (0.06, 0.06, 0.07))                       # asphalt
    parts.append(shape("box", (0, 1.2, -0.04), (60, 4.5, 0.1), (0.2, 0.2, 0.22)))       # sidewalk
    for i, x in enumerate(range(-12, 13, 4)):
        h = 6 + (i * 3) % 5
        parts.append(shape("box", (x, 7, h / 2), (3.8, 4, h),
                           (0.12 + 0.03 * (i % 3), 0.1, 0.13 + 0.02 * (i % 2))))
        for j in range(3):
            for k in (-1, 0, 1):
                if (i + j + k) % 2 == 0:
                    parts.append(shape("box", (x + k * 1.1, 4.97, 1.8 + j * 1.8),
                                       (0.5, 0.05, 0.7), (1.0, 0.8, 0.5), emit=1.2))
    parts.append(shape("cyl", (-3.5, 2.4, 2.3), (0.08, 4.6), (0.1, 0.1, 0.1)))          # lamp
    parts.append(shape("ball", (-3.5, 2.4, 4.7), (0.25,), (1.0, 0.9, 0.6), emit=8.0))
    car(parts, 3.5, -3.2, (0.1, 0.15, 0.4))
    car(parts, -6.0, -3.8, (0.35, 0.35, 0.37))
    bench(parts, 0.0, 0.2, (0.2, 0.15, 0.1))
    lights.append((make_light("POINT", (-3.5, 2.4, 4.5), 900, (1.0, 0.85, 0.55)), 900))
    fill(lights, 0.9)
    set_world((0.01, 0.014, 0.03))
    return {"parts": parts, "lights": lights}


PLACE_BUILDERS = {
    "subway_platform": build_subway_platform,
    "apartment": build_apartment,
    "night_street": build_night_street,
    "bedroom": build_bedroom,
    "kitchen": build_kitchen,
    "living_room": build_living_room,
    "bathroom": build_bathroom,
    "hallway": build_hallway,
    "road": build_road,
    "city_street": build_city_street,
}


def build_gates():
    """Two metal gate panels in front of the camera. Returns [(obj, offset_x, side)]."""
    col = (0.15, 0.15, 0.17)
    items = []
    for side in (-1, 1):
        for i in range(7):
            off = -1.2 + i * 0.4
            items.append((shape("cyl", (side * 7 + off, -3.0, 1.1), (0.04, 2.2), col), off, side))
        for z in (0.4, 2.0):
            items.append((shape("box", (side * 7, -3.0, z), (3.0, 0.05, 0.06), col), 0.0, side))
    return items


# ------------------------------------------------------------ characters
G = (0.85, 0.85, 0.88)
K = (0.01, 0.01, 0.01)
CHARS = {
    "mannequin": dict(s=1.0, head=G, top=G, legs=G),
    "shadow": dict(s=1.3, head=K, top=K, legs=K, eyes=((1, 1, 1), 30.0, 0.025)),
    "girl": dict(s=0.9, head=(0.9, 0.7, 0.6), top=(0.8, 0.2, 0.4), legs=(0.9, 0.7, 0.6)),
    "man": dict(s=1.08, head=(0.75, 0.55, 0.4), top=(0.2, 0.3, 0.25), legs=(0.12, 0.12, 0.18)),
    "policeman": dict(s=1.05, head=(0.85, 0.65, 0.5), top=(0.08, 0.12, 0.3),
                      legs=(0.05, 0.07, 0.2)),
    "monster": dict(s=1.45, head=(0.2, 0.3, 0.15), top=(0.15, 0.22, 0.12),
                    legs=(0.12, 0.18, 0.1), arm_len=1.0, torso_w=0.6,
                    eyes=((1, 0.05, 0.05), 25.0, 0.035)),
}

# character name used in catalog -> (hero rig, creature rig)
GROUPS = {
    "mannequin": ("mannequin", None),
    "shadow": (None, "shadow"),
    "both": ("mannequin", "shadow"),
    "girl": ("girl", None),
    "man": ("man", None),
    "policeman": ("policeman", None),
    "monster": (None, "monster"),
    "girl_monster": ("girl", "monster"),
    "man_monster": ("man", "monster"),
    "policeman_monster": ("policeman", "monster"),
}


def pivot(name, loc, parent):
    e = bpy.data.objects.new(name, None)
    e.location = loc
    bpy.context.scene.collection.objects.link(e)
    bpy.context.view_layer.update()
    e.parent = parent
    e.matrix_parent_inverse = parent.matrix_world.inverted()
    return e


def attach(child, parent):
    bpy.context.view_layer.update()
    child.parent = parent
    child.matrix_parent_inverse = parent.matrix_world.inverted()


def extras(kind, s, root, hp):
    """Hair, hat, horns... on top of the basic body."""
    def on(parent, *a, **k):
        attach(shape(*a, **k), parent)

    if kind == "girl":
        hair = (0.25, 0.12, 0.05)
        on(hp, "ball", (0, 0.03 * s, 1.64 * s), (0.165 * s,), hair)
        on(hp, "box", (0, 0.1 * s, 1.45 * s), (0.3 * s, 0.08 * s, 0.4 * s), hair)
        on(root, "box", (0, 0, 0.9 * s), (0.55 * s, 0.32 * s, 0.22 * s), (0.8, 0.2, 0.4))
    elif kind == "man":
        on(hp, "box", (0, 0.02 * s, 1.7 * s), (0.3 * s, 0.3 * s, 0.07 * s), (0.08, 0.05, 0.03))
    elif kind == "policeman":
        on(hp, "cyl", (0, 0, 1.73 * s), (0.17 * s, 0.1 * s), (0.04, 0.06, 0.18))
        on(hp, "box", (0, -0.14 * s, 1.68 * s), (0.3 * s, 0.14 * s, 0.03 * s), (0.02, 0.02, 0.02))
        on(root, "box", (0.1 * s, -0.115 * s, 1.3 * s), (0.06 * s, 0.02 * s, 0.06 * s),
           (1.0, 0.8, 0.2), emit=2.0)
        on(root, "box", (0, 0, 0.88 * s), (0.44 * s, 0.24 * s, 0.06 * s), (0.02, 0.02, 0.02))
    elif kind == "monster":
        for sx in (-1, 1):
            on(hp, "cyl", (sx * 0.09 * s, 0, 1.8 * s), (0.025 * s, 0.22 * s),
               (0.8, 0.75, 0.6), rot=(0, sx * 0.3, 0))
        for z in (1.35, 1.15, 0.95):
            on(root, "box", (0, 0.13 * s, z * s), (0.08 * s, 0.14 * s, 0.1 * s),
               (0.3, 0.1, 0.1))


def build_character(kind):
    """A figure made of simple shapes. The front faces the camera (-y)."""
    c = CHARS[kind]
    s = c["s"]
    al = c.get("arm_len", 0.6)
    tw = c.get("torso_w", 0.42)
    root = bpy.data.objects.new("root", None)
    bpy.context.scene.collection.objects.link(root)
    rig = {"root": root, "scale": s, "arm_len": al, "arm_x": (tw / 2 + 0.07) * s}
    torso = shape("box", (0, 0, 1.15 * s), (tw * s, 0.22 * s, 0.6 * s), c["top"])
    head = shape("ball", (0, 0, 1.6 * s), (0.15 * s,), c["head"])
    attach(torso, root)
    hp = pivot("headp", (0, 0, 1.5 * s), root)
    attach(head, hp)
    if c.get("eyes"):
        ecol, eemit, er = c["eyes"]
        for x in (-0.05, 0.05):
            attach(shape("ball", (x * s, -0.13 * s, 1.62 * s), (er * s,), ecol, emit=eemit), hp)
    extras(kind, s, root, hp)
    rig["head"] = hp
    ax = (tw / 2 + 0.07) * s
    for side, sx in (("L", -1), ("R", 1)):
        ap = pivot("arm" + side, (sx * ax, 0, 1.42 * s), root)
        arm = shape("cyl", (sx * ax, 0, (1.42 - al / 2) * s), (0.05 * s, al * s), c["top"])
        attach(arm, ap)
        lp = pivot("leg" + side, (sx * 0.1 * s, 0, 0.85 * s), root)
        leg = shape("cyl", (sx * 0.1 * s, 0, 0.425 * s), (0.07 * s, 0.85 * s), c["legs"])
        attach(leg, lp)
        rig["arm" + side] = ap
        rig["leg" + side] = lp
    return rig


def reset(rig, loc, facing=0.0):
    rig["root"].location = loc
    rig["root"].rotation_euler = (0, 0, facing)
    for k in ("head", "armL", "armR", "legL", "legR"):
        rig[k].rotation_euler = (0, 0, 0)


def swing(rig, t, freq, amp, arm_amp):
    a = math.sin(2 * math.pi * freq * t)
    rig["legL"].rotation_euler[0] = a * amp
    rig["legR"].rotation_euler[0] = -a * amp
    rig["armL"].rotation_euler[0] = -a * arm_amp
    rig["armR"].rotation_euler[0] = a * arm_amp
    rig["root"].location.z += 0.03 * abs(a)


def pose(rig, anim, t, p, dur, rng, x_shift=0.0):
    """Set the pose of one character at time t (seconds) / progress p (0..1)."""
    root = rig["root"]
    s = rig["scale"]
    if anim in ("walk", "run", "crawl"):
        speed = {"walk": 1.3, "run": 3.2, "crawl": 0.6}[anim]
        x = -speed * dur / 2 + speed * t + x_shift
        reset(rig, Vector((x, BASE.y, 0)), math.pi / 2)
        if anim == "walk":
            swing(rig, t, 1.0, 0.6, 0.5)
        elif anim == "run":
            swing(rig, t, 1.8, 0.95, 0.9)
        else:
            root.rotation_euler = (1.3, 0, math.pi / 2)
            root.location.z = 0.3 * s
            swing(rig, t, 0.8, 0.7, 0.7)
        return
    reset(rig, BASE + Vector((x_shift, 0, 0)))
    if anim == "sit":
        k = smooth(p / 0.45)
        root.location = Vector((lerp(BASE.x, SEAT.x, k), lerp(BASE.y, SEAT.y, k),
                                lerp(0.0, SEAT.z + 0.12 - 0.85 * s, k)))
        rig["legL"].rotation_euler[0] = -math.pi / 2 * k
        rig["legR"].rotation_euler[0] = -math.pi / 2 * k
    elif anim == "look_around":
        rig["head"].rotation_euler[2] = 0.9 * math.sin(2 * math.pi * t / 2.5)
    elif anim == "shiver":
        root.location += Vector((rng.uniform(-0.02, 0.02), 0, rng.uniform(0, 0.015)))
        rig["armL"].rotation_euler[0] = rng.uniform(-0.15, 0.15)
        rig["armR"].rotation_euler[0] = rng.uniform(-0.15, 0.15)
    elif anim == "turn_around":
        root.rotation_euler[2] = math.pi * smooth(p)
    elif anim == "wave":
        rig["armR"].rotation_euler[0] = -2.6 + 0.3 * math.sin(8 * t)
        rig["armL"].rotation_euler[0] = 0.05 * math.sin(t * 2)
    elif anim == "hands_up":
        rig["armL"].rotation_euler[0] = -2.8
        rig["armR"].rotation_euler[0] = -2.8
        root.location += Vector((rng.uniform(-0.01, 0.01), 0, 0))
    elif anim == "point":
        rig["armR"].rotation_euler[0] = -math.pi / 2
    elif anim == "phone":
        rig["armR"].rotation_euler[0] = -1.3
        rig["head"].rotation_euler[0] = 0.3
        rig["armL"].rotation_euler[0] = 0.05 * math.sin(t * 2)
    elif anim == "crouch":
        k = smooth(p / 0.3)
        root.location.z = -0.85 * s * (1 - math.cos(0.9 * k))
        rig["legL"].rotation_euler[0] = -0.9 * k
        rig["legR"].rotation_euler[0] = -0.9 * k
        rig["armL"].rotation_euler[0] = -0.6 * k
        rig["armR"].rotation_euler[0] = -0.6 * k
    elif anim == "collapse":
        k = smooth(p / 0.4)
        root.rotation_euler[0] = -math.pi / 2 * k
        root.location.z = 0.12 * k
    else:  # stand
        rig["armL"].rotation_euler[0] = 0.05 * math.sin(t * 2)
        rig["armR"].rotation_euler[0] = -0.05 * math.sin(t * 2)


def pose_creature_behind(rig, t, p):
    """The creature walks slowly up behind the main character and stops."""
    k = smooth(p / 0.7)
    reset(rig, Vector((BASE.x, lerp(1.9, BASE.y + 0.8, k), 0)))
    if k < 1:
        swing(rig, t, 0.6, 0.4, 0.2)


# ------------------------------------------------------------ camera
def make_camera(width, height):
    cam_data = bpy.data.cameras.new("cam")
    cam_data.lens = 40
    cam = bpy.data.objects.new("cam", cam_data)
    target = bpy.data.objects.new("target", None)
    for o in (cam, target):
        bpy.context.scene.collection.objects.link(o)
    c = cam.constraints.new("TRACK_TO")
    c.target = target
    c.track_axis = "TRACK_NEGATIVE_Z"
    c.up_axis = "UP_Y"
    bpy.context.scene.camera = cam
    return cam, target


def place_camera(cam, target, mode, p, focus):
    """focus: point the camera cares about (x, y, z of the chest)."""
    f = Vector(focus)
    if mode == "push_in":
        cam.location = (0, f.y - lerp(7.0, 3.8, p), 1.7)
        target.location = f
    elif mode == "pull_out":
        cam.location = (0, f.y - lerp(3.8, 7.0, p), 1.7)
        target.location = f
    elif mode == "pan_left":
        cam.location = (0, -6.5, 1.7)
        target.location = (lerp(1.5, -1.5, p), 0, 1.2)
    elif mode == "pan_right":
        cam.location = (0, -6.5, 1.7)
        target.location = (lerp(-1.5, 1.5, p), 0, 1.2)
    elif mode == "low_angle":
        cam.location = (0, -5.0, 0.35)
        target.location = (f.x, f.y, 1.6)
    elif mode == "follow":
        cam.location = (f.x, -5.5, 1.6)
        target.location = f
    else:  # static
        cam.location = (0, -6.5, 1.7)
        target.location = (0, 0, 1.2)


# ------------------------------------------------------------ effects
def prepare_effect(effect, place, rng):
    """Remember where every loose piece starts and where it will fly."""
    if effect != "tear_apart":
        return []
    items = []
    for o in place["parts"]:
        out = Vector((o.location.x, o.location.y, 0.0))
        if out.length < 0.01:
            out = Vector((rng.uniform(-1, 1), rng.uniform(-1, 1), 0))
        out.normalize()
        out = out * rng.uniform(6, 14) + Vector((0, 0, rng.uniform(2, 8)))
        spin = Vector((rng.uniform(-3, 3), rng.uniform(-3, 3), rng.uniform(-3, 3)))
        items.append((o, o.location.copy(), out, spin))
    return items


def apply_subway(effect, p, place):
    """Train, doors and tunnel headlights: only visible with their own effects."""
    train = place.get("train")
    if train is None:
        return
    show = effect in TRAIN_EFFECTS
    if effect == "train_arrive":
        off = 25.0 * (1 - smooth(p / 0.55))
        open_k = smooth((p - 0.65) / 0.25)
    elif effect == "train_here":
        off, open_k = 0.0, 1.0
    else:  # doors_close
        off, open_k = 0.0, 1 - smooth((p - 0.3) / 0.4)
    for o, base, kind in train:
        o.hide_render = not show
        if not show:
            continue
        o.location = base + Vector((off, 0, 0))
        if kind == "dl":
            o.location.x -= open_k
        elif kind == "dr":
            o.location.x += open_k
    lamps = place.get("lamps", [])
    for o in lamps:
        o.hide_render = effect != "headlights"
        if effect == "headlights":
            o.location.y = lerp(30.0, 5.0, smooth(p))


def apply_effect(effect, p, place, items, cam, rng):
    apply_subway(effect, p, place)
    if effect == "lights_out":
        for light, base in place["lights"]:
            if p < 0.3:
                k = 1.0
            elif p < 0.6:
                k = rng.choice((0.0, 0.2, 1.0))   # flicker
            else:
                k = 0.0
            light.data.energy = base * k
    elif effect == "tear_apart":
        k = smooth(p) ** 2
        for o, start, out, spin in items:
            o.location = start + out * k
            o.rotation_euler = (spin.x * k, spin.y * k, spin.z * k)
    elif effect == "shake":
        cam.location += Vector((rng.uniform(-0.08, 0.08), 0, rng.uniform(-0.08, 0.08)))
    elif effect == "gates_close":
        k = smooth(p / 0.12)                       # slams shut fast
        for o, off, side in place.get("gates", []):
            o.location.x = side * lerp(7.0, 1.5, k) + off


# ------------------------------------------------------------ rendering
def setup_render(fps, width, height):
    sc = bpy.context.scene
    try:
        sc.render.engine = "BLENDER_EEVEE"
    except TypeError:                       # Blender 4.2 and newer
        sc.render.engine = "BLENDER_EEVEE_NEXT"
    sc.eevee.taa_render_samples = 8
    for name, value in (("use_gtao", True), ("use_ssr", False),
                        ("shadow_cube_size", "512")):
        if hasattr(sc.eevee, name):         # only exist in some versions
            setattr(sc.eevee, name, value)
    sc.render.resolution_x = width
    sc.render.resolution_y = height
    sc.render.resolution_percentage = 100
    sc.render.fps = fps
    sc.render.image_settings.file_format = "PNG"
    sc.view_settings.view_transform = "Standard"


def render_shot(shot, index, first_frame, fps, frames_dir, width, height):
    clear_scene()
    cfg = catalog.clean_shot(shot)
    place = PLACE_BUILDERS[cfg["place"]]()
    place["gates"] = build_gates() if cfg["effect"] == "gates_close" else []
    cam, target = make_camera(width, height)
    rng = random.Random(index)
    n = int(shot["frames"])
    dur = n / fps
    hero_kind, beast_kind = GROUPS[cfg["character"]]
    hero = build_character(hero_kind) if hero_kind else None
    beast = build_character(beast_kind) if beast_kind else None
    anim = cfg["animation"]
    if hero is not None and anim == "phone":      # small glowing phone in the right hand
        s = hero["scale"]
        attach(shape("box", (hero["arm_x"], -0.06 * s, (1.42 - hero["arm_len"]) * s),
                     (0.09 * s, 0.02 * s, 0.16 * s), (0.5, 0.8, 1.0), emit=4.0),
               hero["armR"])
    items = prepare_effect(cfg["effect"], place, rng)

    for i in range(n):
        t = i / fps
        p = i / max(1, n - 1)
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
        apply_effect(cfg["effect"], p, place, items, cam, rng)
        bpy.context.scene.render.filepath = os.path.join(
            frames_dir, f"f{first_frame + i:05d}.png")
        bpy.ops.render.render(write_still=True)
    return first_frame + n


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    with open(args[0], encoding="utf-8") as f:
        job = json.load(f)
    frames_dir = args[1]
    os.makedirs(frames_dir, exist_ok=True)
    fps, w, h = job["fps"], job["width"], job["height"]
    bpy.ops.wm.read_factory_settings(use_empty=True)
    setup_render(fps, w, h)
    frame = 1
    for i, shot in enumerate(job["shots"]):
        print(f"shot {i + 1}/{len(job['shots'])}: {shot}", flush=True)
        frame = render_shot(shot, i, frame, fps, frames_dir, w, h)
    print(f"rendered {frame - 1} frames", flush=True)


main()
