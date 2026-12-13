"""Render the built head (blender/out/hiro_head.blend) for comparing with Michel's images. It changes no part.

Run headless from the proof's folder, after `npm run parts`:
    C:/hiro/tools/blender-5.3.0/blender.exe --background blender/out/hiro_head.blend --python blender/render_views.py -- front three_quarter

It writes blender/out/render_<view>.png. The front view is drawn flat (orthographic) at the scale of Michel's front
image (REF below), so the render lies over that image pixel for pixel; `compare.py` puts the two side by side.
"""

import math
import os
import sys

import bpy
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")

# Michel's front image (hiro.png, 1536 x 1024): pixels per unit, and the pixel where the head's centre sits.
REF = dict(width=1536, height=1024, px_per_unit=104.0, centre_x=765.5, centre_y=470.0)


def look_at(obj, target):
    direction = Vector(target) - obj.location
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def area_light(name, location, target, size, power, colour=(1, 1, 1)):
    data = bpy.data.lights.new(name, "AREA")
    data.shape = "RECTANGLE"
    data.size, data.size_y = size
    data.energy = power
    data.color = colour
    ob = bpy.data.objects.new(name, data)
    ob.location = location
    bpy.context.scene.collection.objects.link(ob)
    look_at(ob, target)
    return ob


def studio():
    scene = bpy.context.scene
    world = bpy.data.worlds.new("studio")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.0, 0.0, 0.0, 1)
    scene.world = world
    # Soft boxes in front of the head: a big one above, one from each side, a small one below.
    area_light("key", (-5.5, -10, 6.5), (0, 0, 0.5), (8, 5), 2200)
    area_light("fill", (7.5, -9, 1.0), (0, 0, 0), (4, 7), 700)
    area_light("low", (0, -8, -6.5), (0, 0, -1), (9, 2), 350)
    area_light("top", (0, -3, 8.5), (0, 0, 1), (10, 3), 900)


def face_on_screen():
    """A plain lit face on the screen, only for these renders: the page draws the real one."""
    mat = bpy.data.materials.get("screen_display")
    if not mat:
        return
    nt = mat.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    uv = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(uv.outputs["UV"], sep.inputs["Vector"])

    def blob(cx, cy, rx, ry):
        # 1 inside an ellipse at (cx, cy), 0 outside
        dx = nt.nodes.new("ShaderNodeMath"); dx.operation = "SUBTRACT"; dx.inputs[1].default_value = cx
        dy = nt.nodes.new("ShaderNodeMath"); dy.operation = "SUBTRACT"; dy.inputs[1].default_value = cy
        nt.links.new(sep.outputs["X"], dx.inputs[0]); nt.links.new(sep.outputs["Y"], dy.inputs[0])
        sx = nt.nodes.new("ShaderNodeMath"); sx.operation = "DIVIDE"; sx.inputs[1].default_value = rx
        sy = nt.nodes.new("ShaderNodeMath"); sy.operation = "DIVIDE"; sy.inputs[1].default_value = ry
        nt.links.new(dx.outputs[0], sx.inputs[0]); nt.links.new(dy.outputs[0], sy.inputs[0])
        px = nt.nodes.new("ShaderNodeMath"); px.operation = "POWER"; px.inputs[1].default_value = 4
        py = nt.nodes.new("ShaderNodeMath"); py.operation = "POWER"; py.inputs[1].default_value = 4
        ax = nt.nodes.new("ShaderNodeMath"); ax.operation = "ABSOLUTE"
        ay = nt.nodes.new("ShaderNodeMath"); ay.operation = "ABSOLUTE"
        nt.links.new(sx.outputs[0], ax.inputs[0]); nt.links.new(sy.outputs[0], ay.inputs[0])
        nt.links.new(ax.outputs[0], px.inputs[0]); nt.links.new(ay.outputs[0], py.inputs[0])
        add = nt.nodes.new("ShaderNodeMath"); add.operation = "ADD"
        nt.links.new(px.outputs[0], add.inputs[0]); nt.links.new(py.outputs[0], add.inputs[1])
        lt = nt.nodes.new("ShaderNodeMath"); lt.operation = "LESS_THAN"; lt.inputs[1].default_value = 1.0
        nt.links.new(add.outputs[0], lt.inputs[0])
        return lt

    left, right = blob(0.27, 0.42, 0.12, 0.16), blob(0.73, 0.42, 0.12, 0.16)  # glTF's V runs top-down
    both = nt.nodes.new("ShaderNodeMath"); both.operation = "MAXIMUM"
    nt.links.new(left.outputs[0], both.inputs[0]); nt.links.new(right.outputs[0], both.inputs[1])
    bsdf.inputs["Emission Color"].default_value = (1.0, 0.55, 0.0, 1.0)
    nt.links.new(both.outputs[0], bsdf.inputs["Emission Strength"])
    # Strength 0 or 1 from the mask, lifted a little.
    mul = nt.nodes.new("ShaderNodeMath"); mul.operation = "MULTIPLY"; mul.inputs[1].default_value = 4.0
    nt.links.new(both.outputs[0], mul.inputs[0])
    nt.links.new(mul.outputs[0], bsdf.inputs["Emission Strength"])


def camera(name):
    data = bpy.data.cameras.new(name)
    ob = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def set_view(view):
    scene = bpy.context.scene
    r = REF
    cam = camera("cam_" + view)
    if view == "front":
        scene.render.resolution_x, scene.render.resolution_y = r["width"], r["height"]
        cam.data.type = "ORTHO"
        cam.data.ortho_scale = r["width"] / r["px_per_unit"]
        x = (r["width"] / 2 - r["centre_x"]) / r["px_per_unit"]
        z = (r["centre_y"] - r["height"] / 2) / r["px_per_unit"]
        cam.location = (x, -30, z)
        cam.rotation_euler = (math.radians(90), 0, 0)
    else:
        scene.render.resolution_x, scene.render.resolution_y = 1447, 1087
        cam.data.type = "PERSP"
        cam.data.lens = 85
        yaw, pitch, dist = {
            "three_quarter": (22, 6, 26),  # from the viewer's right, a little above, as Michel's full view
            "side": (90, 0, 26),
        }[view]
        y, p = math.radians(yaw), math.radians(pitch)
        cam.location = (dist * math.sin(y) * math.cos(p), -dist * math.cos(y) * math.cos(p), dist * math.sin(p))
        look_at(cam, (0, 0, 0.15))
    scene.camera = cam


def main():
    views = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else ["front"]
    scene = bpy.context.scene
    studio()
    face_on_screen()
    engines = [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items]
    scene.render.engine = "BLENDER_EEVEE" if "BLENDER_EEVEE" in engines else "BLENDER_EEVEE_NEXT"
    scene.render.image_settings.file_format = "PNG"
    scene.render.film_transparent = False
    scene.view_settings.view_transform = "Standard"
    try:
        scene.eevee.taa_render_samples = 32
        scene.eevee.use_raytracing = True
    except AttributeError:
        pass
    for view in views:
        set_view(view)
        scene.render.filepath = os.path.join(OUT, f"render_{view}.png")
        bpy.ops.render.render(write_still=True)
        print("HIRO: rendered", scene.render.filepath)


main()
