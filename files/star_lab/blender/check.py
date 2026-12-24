"""Synthetic OBJ and CPU Cycles round trip in a disposable working directory."""
from pathlib import Path
import bpy

bpy.ops.wm.read_factory_settings(use_empty=True)
mesh = Path.cwd() / 'fixture.obj'
mesh.write_text('v -1 -1 0\nv 1 -1 0\nv 0 1 0\nf 1 2 3\n', encoding='ascii')
bpy.ops.wm.obj_import(filepath=str(mesh), forward_axis='NEGATIVE_Y', up_axis='Z')
obj, = bpy.context.selected_objects
data = obj.data
if (len(data.vertices), len(data.polygons)) != (3, 1) or abs(data.polygons[0].area - 2) > 1e-5:
    raise RuntimeError('Unexpected mesh topology or area')
mat = bpy.data.materials.new('white')
mat.use_nodes = True
nodes = mat.node_tree.nodes
emission = nodes.new('ShaderNodeEmission')
mat.node_tree.links.new(emission.outputs[0], nodes.get('Material Output').inputs['Surface'])
data.materials.append(mat)
bpy.ops.object.camera_add(location=(0, 0, 4))
scene = bpy.context.scene
scene.camera = bpy.context.object
scene.camera.data.type = 'ORTHO'
scene.camera.data.ortho_scale = 4
scene.render.engine = 'CYCLES'
scene.cycles.device = 'CPU'
scene.cycles.samples = 2
scene.cycles.use_denoising = False
scene.render.resolution_x = scene.render.resolution_y = 64
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = 'PNG'
scene.render.filepath = str(Path.cwd() / 'fixture.png')
bpy.ops.render.render(write_still=True)
image = bpy.data.images.load(scene.render.filepath)
red = image.pixels[:][::4]
bright = sum(v > 0.25 for v in red)
if tuple(image.size) != (64, 64) or not 400 < bright < 650 or red[0] > 0.05 or red[2080] < 0.25:
    raise RuntimeError(f'Unexpected triangle coverage: {bright}')
print(f'Blender {bpy.app.version_string}: vertices=3 faces=1 area=2 Cycles CPU bright={bright}/4096')
