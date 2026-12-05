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

**Groups stay groups.** Blender has no groups like Blockbench's, so behind the scenes each group is a bone of a hidden armature, "*name* groups", and every part hangs from its group's bone. You don't need to touch it: the **Strut outliner** shows the model as Blockbench does (see below).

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
   - if a Blender with the add-on is running with no model open, that Blender opens the model;
   - otherwise a new Blender is started, so each model has a Blender of its own (a Blender editing one model is never handed another);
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

**The Strut workspace.** Opening a model switches Blender to the **Strut** workspace: the 3D view, with the Strut sidebar open, and a UV editor on the right showing the model's texture. **Options > Strut Workspace** brings it back. Blender's other workspaces are left as they are.

**The outliner** in the sidebar lists the model as Blockbench does: its groups in their Blockbench colours, its cubes, meshes, armatures and bones, in the model's order, folded as Blockbench had them.

| In the outliner | What it does |
| --- | --- |
| click a group | Selects its pivot, with the move gizmo: moving, turning or scaling it (or G, R, S) moves the group with everything in it, as in Blockbench. In Edit Mode it edits all of the group's meshes and cubes instead. |
| click a cube | Edit Mode with just that cube selected: move, turn or scale it and it stays a cube. |
| click a mesh | Selects it (in Edit Mode: edits it). |
| click a bone | Selects it; in Weight Paint Mode, paints its weights. |
| drag a row onto a group | Puts it (and whatever is picked or selected with it) in that group, last. Hold Shift as you let go to put it after the group instead, Ctrl to put it before. |
| drag a row onto a part | Puts it just after that part, in the same group (Ctrl: just before). The status bar says where it will go. Everything stays where it is in the 3D view, and the new order is sent to Blockbench. |
| Shift+click | Adds to the selection. |
| right-click | What can be done with it: rename, move the group, select or edit its contents, move its pivot (to the 3D cursor or the middle of its contents, leaving everything else where it is), add a group or mesh inside, move it to another group, fold, hide, delete (a group deleted keeps its contents, in the group around it). |
| Ctrl+click | Renames it (cubes keep their Blockbench names). |
| the triangle | Folds or unfolds it. Shift+click folds or unfolds everything in it. |
| the eye | Hides or shows it with everything in it. This is for Blender only; the eye in Blockbench is left as it is. |
| **Cubes**, **Meshes**, **Bones** | Show or hide every part of that kind. |
| the search field | Shows only what matches, and the groups it is in. |
| **+ Group** | Adds a group inside the group picked, at its pivot. |
| **+ Mesh** | Adds a box mesh in the group picked, at its pivot, ready to edit. |
| **To Mesh** | Makes the cubes picked (in Edit Mode: the cubes your selection touches) into one mesh. Corners where they meet are joined, the faces where they touch are removed, and their UVs and textures come along. In Blockbench, the mesh takes the cubes' place. |
| the arrow | Moves what is selected, and the groups and cubes picked, into another group, leaving them where they are. |

What you select in the 3D view is shown in the outliner: its row is highlighted and scrolled to, and the groups it is in are unfolded.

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
- A mesh turned in Blender about more than one axis (mirrored, say) is sent with its turn put into its vertices and a rotation of 0, 0, 0: Blockbench turns meshes in an order of its own, and a mesh with no rotation is drawn the same everywhere. A mesh turned about one axis keeps its rotation.
- Reading the model again (Reload, or a Blockbench save) keeps the very images Blender had, so the UV editor goes on showing the texture the model uses. An image editor left on an old copy of a texture is put back on the model's own, and paint on the copy is carried over.
- Weights go to the bone whose name matches the vertex group, on the armature the mesh's Armature modifier follows.

## How it works

The add-on writes small status files in the system temp folder, under `strut_bridge/`:

- `sessions/`: one file per open model.
- `instances/`: one file per running Blender with the add-on.
- `requests/`: models Blockbench hands to a running Blender, each naming the Blender it is for.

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
blender --background --factory-startup --python tests/outliner.py
blender --background --factory-startup --python tests/textures.py
blender --background --factory-startup --python tests/meshes.py
```

- `roundtrip.py`: every sample model, read and sent back untouched, must equal its file exactly.
- `edits.py`: makes real edits (cubes moved and turned, UVs, deleted faces, a cube that is no longer a box, mesh vertices, weights, bones, texture paint, duplicates) while Blockbench changes the file meanwhile. Each edit must land as Blockbench would have it, and nothing else may change.
- `groups.py`: a group moved in Pose Mode or in Edit Mode carries its cubes, meshes and subgroups, and nothing else moves.
- `tools.py`: the group tools select, isolate and hide what they should, and change nothing that is sent.
- `outliner.py`: the outliner lists the whole model in its order; search, folding and clicking work as in Blockbench; cubes made into one mesh, new groups and meshes, moves between groups and renames are sent as Blockbench would have them.
- `textures.py`: a model read again keeps its images, with nothing taken for paint; paint on an old copy of a texture is carried over and sent.
- `meshes.py`: a mesh is turned as Blockbench turns a mesh, read in where Blockbench draws it, and sent back so Blockbench draws it where Blender has it.
- `bridge.py`: the status files, reading Blockbench's saves, holding them while something is unsent, merging on send, a model handed over by Blockbench (and one left alone while another model is open), and what a reload keeps.

The sample models come from the folder in `STRUT_TEST_MODELS` (see `tests/harness.py`).
