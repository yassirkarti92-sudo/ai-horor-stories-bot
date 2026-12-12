"""Speed test: renders a tiny animated scene and prints seconds per frame.
Run with: blender -b -P blender_test.py
"""
import time
import bpy

FRAMES = 30
W, H = 540, 960

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

# render settings: CPU, very low quality, flat look
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 16
scene.cycles.use_denoising = False
scene.render.resolution_x = W
scene.render.resolution_y = H
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.frame_start = 1
scene.frame_end = FRAMES

# dark background
world = bpy.data.worlds.new("w")
scene.world = world
world.use_nodes = True
world.node_tree.nodes["Background"].inputs[0].default_value = (0.02, 0.02, 0.03, 1)

# ground
bpy.ops.mesh.primitive_plane_add(size=20, location=(0, 0, 0))

# "mannequin": a box body and a sphere head, both move
bpy.ops.mesh.primitive_cube_add(size=1, location=(-2, 0, 1))
body = bpy.context.object
body.scale = (0.5, 0.3, 1.0)
bpy.ops.mesh.primitive_uv_sphere_add(radius=0.3, location=(-2, 0, 2.3))
head = bpy.context.object

for f, x in ((1, -2.0), (FRAMES, 2.0)):
    body.location.x = x
    head.location.x = x
    body.keyframe_insert("location", frame=f)
    head.keyframe_insert("location", frame=f)

# light and camera
bpy.ops.object.light_add(type="SUN", location=(3, -3, 6))
bpy.context.object.data.energy = 3
bpy.ops.object.camera_add(location=(0, -8, 2), rotation=(1.45, 0, 0))
scene.camera = bpy.context.object

# render and time every frame
times = []
for f in range(1, FRAMES + 1):
    scene.frame_set(f)
    scene.render.filepath = f"/tmp/frames/f{f:03d}.png"
    t0 = time.time()
    bpy.ops.render.render(write_still=True)
    times.append(time.time() - t0)
    print(f"frame {f}: {times[-1]:.2f}s", flush=True)

avg = sum(times) / len(times)
print("=" * 40)
print(f"average: {avg:.2f} s per frame")
print(f"30 s video at 15 fps (450 frames): {avg * 450 / 60:.0f} minutes")
print(f"98 s video at 15 fps (1470 frames): {avg * 1470 / 60:.0f} minutes")
