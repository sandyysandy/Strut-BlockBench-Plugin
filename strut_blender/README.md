# Strut Bridge for Blender

Work on a Strut or Blockbench model (`.bbmodel`) in Blender, then carry on in Blockbench. You can go back and forth as often as you like.

Blender is optional. Anyone who works only in Blockbench never needs this, and is never asked about it.

## What it does

The `.bbmodel` stays the only copy of the model. Blender reads it, and when you send, Blender writes your changes into it.

You can change these in Blender:

- meshes: vertices, faces, UVs, which texture each face uses
- cubes: move, turn or resize them, change their UVs, delete their faces
- groups: move and turn them, rename them, re-parent them, add new ones
- the armature: bones and the weights painted on them
- textures: paint them in Blender

Everything else in the file stays as Blockbench left it: animations, physics, scenes, Strut's settings and anything the add-on doesn't know.

**Cubes stay cubes.** In Blender, the cubes of a group are one mesh object, and each corner knows which cube it belongs to. When you send, each cube is read back as a box.

- A cube you moved, turned or scaled as a whole stays a cube, and its pivot moves with it.
- Only a cube that is no longer a box (for example, one corner pulled out) becomes a mesh. The report names each one.
- **Select Whole Cubes**, in the Strut panel in Edit Mode, grows the selection to whole cubes.

**Groups are bones.** Each model has one armature, "*name* groups", whose bones are the model's groups, in Blockbench's hierarchy. Every cube object, mesh and armature hangs from its group's bone, so the Outliner shows the model as Blockbench does, and a group behaves as it does in Blockbench:

- In **Pose Mode** on that armature, moving, turning or scaling a group's bone (G, R, S) carries everything in the group with it: its cubes, its meshes and its subgroups. Alt+G and Alt+R undo a move.
- In **Edit Mode** on it, you move the group's bone alone (its pivot); select its children too (Shift+G > Children) to move them with it.
- Rename a bone to rename the group; parent it to another bone to move the group in the hierarchy; add a bone to add a group.

The model's parts are in three collections, **cubes**, **meshes** and **rig**, which you can show or hide at once.

**Blockbench's own changes are kept.** Say you change something in Blockbench while the model is open in Blender. When you then send from Blender, only what you changed in Blender is written over the file; Blockbench's changes since are merged in. A `.bak` copy of the file from before each send is kept beside it.

## Installing

The easy way is from Blockbench, with Strut Toolkit:

- **File > Edit in Blender** installs the add-on into Blender the first time, then opens the model there.
- **Tools > Install Blender Add-on** installs or updates it on its own.

By hand: in Blender, go to Edit > Preferences > Get Extensions, choose Install from Disk, and pick `strut_bridge-<version>.zip` (see Building below).

You need Blender 4.2 or newer; it is tested on 5.2.

## Going back and forth

**From Blockbench**

1. Choose **File > Edit in Blender**. Blockbench saves the model, then:
   - if a Blender has the model open, that Blender picks up the save on its own;
   - if a Blender with the add-on is running, that Blender opens the model;
   - otherwise a new Blender starts on it.
2. When Blender sends, Blockbench reads the model again by itself, keeping the camera and the mode.
   - If the project has unsaved changes in Blockbench, it asks first.

**In Blender**

The **Strut** tab in the 3D view's sidebar (press N) shows the model and whether it is in step with its file.

| Button | What it does |
| --- | --- |
| **Send to Blockbench** | Writes your changes into the file. The report lists anything worth knowing, such as cubes that became meshes, faces with more than four corners being split, or vertices weighted to more than four bones. |
| **Reload** | Reads the file again and drops what you have not sent. It keeps your modifiers, what is hidden or selected, and anything you parented to the model (lights, references). |
| **Check** | Shows what a send would do, without writing anything. |
| **Open in Blockbench** | Opens the file with the program set for `.bbmodel` files. |

Under the buttons, **Cubes**, **Meshes** and **Groups** show or hide every part of that kind. With a part selected, the panel names the group it is in, with a button that selects that group.

The **Groups** section lists the model's groups as Blockbench does:

| In the list | What it does |
| --- | --- |
| a group's name | Selects the group, in Pose Mode, ready to move. Shift+click adds it to the selection. Ctrl+click selects the parts in it instead. |
| the triangle | Folds or unfolds its subgroups. Shift+click folds all of them. |
| the eye | Hides or shows the group with everything in it. This is for Blender only; the eye in Blockbench is left as it is. |
| **Move Groups** | Pose Mode on the groups' armature. |
| **Contents** | Selects everything in the selected groups, their subgroups' parts too. |
| **Isolate** | Shows only the selected groups (Blender's Local View, which changes nothing in the model). **Show All** goes back. |

You can also open a model with File > Import > Blockbench Model (.bbmodel).

Under **Automatically** in the panel:

- **Read Blockbench's saves** (on): when Blockbench saves and nothing in Blender is unsent, Blender reads the file again at once. If something is unsent, the panel tells you instead, and Send merges both.
- **Send when saving the .blend** (on): Ctrl+S in Blender also sends.
- **Send when leaving Edit Mode** (off): a live link. Each time you leave Edit, Weight Paint or Texture Paint Mode, Blender sends.

## Good to know

- Blender units are Blockbench pixels ÷ 16, so a block is one metre. The model faces -Y, which is Blender's front view.
- Only cube faces that have a texture appear in Blender. Deleting a cube's face in Blender sets that face to no texture.
- Blockbench mesh faces have three or four corners. A larger face is split into triangles when sent.
- Modifiers (other than the Armature) are applied in what is sent, and stay in Blender.
- A painted texture is written into the model as a PNG when you send.
- Weights go to the bone whose name matches the vertex group, on the armature the mesh's Armature modifier follows.

## How it works

The add-on writes small status files in the system temp folder, under `strut_bridge/`:

- `sessions/`: one file per open model.
- `instances/`: one file per running Blender with the add-on.
- `requests/`: models Blockbench hands to a running Blender.

Each side watches the model file's time. Blender records the time of its own writes in the session file, which is how Blockbench tells Blender's saves from its own.

## Building and testing

These commands run from `strut_blender/`.

To build the extension zip into `dist/`:

```
blender --command extension build --source-dir strut_bridge --output-dir dist
```

The Blockbench plugin embeds the add-on when it builds: `npm test` and `npm run build` in `strut_toolkit/src` run `scripts/embedBlenderAddon.mjs`.

To run the tests, in Blender with no UI:

```
blender --background --factory-startup --python tests/roundtrip.py
blender --background --factory-startup --python tests/edits.py
blender --background --factory-startup --python tests/bridge.py
blender --background --factory-startup --python tests/groups.py
blender --background --factory-startup --python tests/tools.py
```

- `roundtrip.py`: every sample model, read and sent back untouched, must equal its file exactly.
- `edits.py`: makes real edits (cubes moved and turned, UVs, deleted faces, a cube that is no longer a box, mesh vertices, weights, bones, texture paint, duplicates) while Blockbench changes the file meanwhile. Each edit must land as Blockbench would have it, and nothing else may change.
- `groups.py`: a group moved in Pose Mode or in Edit Mode carries its cubes, meshes and subgroups, and nothing else moves.
- `tools.py`: the panel's group tools select, isolate and hide what they should, and change nothing that is sent.
- `bridge.py`: the status files, reading Blockbench's saves, holding them while something is unsent, merging on send, a model handed over by Blockbench, and what a reload keeps.

The sample models come from the folder in `STRUT_TEST_MODELS` (see `tests/harness.py`).
