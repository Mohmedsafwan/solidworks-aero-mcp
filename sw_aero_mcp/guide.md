## Mates

Plan the freedom first. Fix or fully mate one base part; then decide for each other part which motions it
keeps. `component_freedom` shows what is left, `list_mates` the mates, `edit_mate` changes one in place.

| Joint | Mates |
|---|---|
| Plate on plate, rigid | `add_mate` coincident, then 2 more: coincident, or parallel/distance |
| Pin or bolt in a hole | concentric + coincident under the head; `lock_rotation=True` if it must not spin |
| Turning joint (hinge, control surface) | `add_hinge_mate`, with min_deg/max_deg for its stops |
| Slide | two coincident mates; travel limited by `add_limit_mate("distance", ...)` |
| Centred in a groove, or about a plane | `add_width_mate`, `add_symmetric_mate` |
| Flange on flange | `add_profile_center_mate` |
| Bolt in a slotted hole | `add_slot_mate` |
| Ball or roller on a face | `add_mate` tangent |
| Two parts that move as one | `add_mate` lock (quick, but tells nothing about how they join) |

Mechanisms: first give each part the mates that leave it only its own motion (a gear: concentric + coincident),
then tie the motions together: `add_gear_mate`, `add_rack_pinion_mate`, `add_screw_mate`, `add_cam_mate`,
`add_linear_coupler_mate`, `add_universal_joint_mate`.

Entities, in the component's own coordinates: a face `'+x'`, `'-z:inner'`, `'#5'` (list_faces index) or
`'@x,y,z'`; `'edge@x,y,z'`; `'vertex@x,y,z'`; `'front'`, `'top'`, `'right'`, `'plane:Name'`, `'axis:Name'`,
`'origin'`. Component `'assembly'` means the assembly's own planes, axes and origin. Planes and origins survive
later changes of a part's shape better than faces do.

- Parallel fixes a direction only; coincident also the position. Two mates that say the same thing over-define.
- A mate that contradicts the others is refused and undone: read which one it fights, do not retry with flip.
- A distance or angle mate returns its `dimension`: `set_dimension` moves the joint, `check_motion` steps it.
- Finish with `component_freedom` (only the parts meant to move are free, no errors) and `check_interference`.

## Surfaces

Order of work:
1. Curves: `add_profile_sketch`, `add_3d_sketch`, `project_curve`, `add_composite_curve`.
2. Large faces first: `add_boundary_surface` or `loft_sections(surface=True)`; `add_extruded_surface`,
   `add_revolved_surface`, `add_swept_surface` for regular ones. Make them larger than needed (`extend_surface`).
3. `trim_surface` them against planes, sketches or each other.
4. `knit_surfaces`, then `inspect_surface`: a watertight body has no open edges.
5. `fillet_surface`, last.
6. Solid: a closed knit becomes one; an open skin takes `thicken_surface`.

- Few curves with few points give fair surfaces; every extra section can add a ripple.
- A four-sided patch with curves both ways: `add_boundary_surface`. A hole with any number of sides:
  `add_fill_surface`. A lip, flange or draft off an edge: `add_ruled_surface`.
- Faces and edges are picked by a point [x, y, z] mm on them; `inspect_surface` lists such points.
- A thicken or offset towards the hollow side must stay below `min_radius_mm` of `inspect_surface`, or it folds.
- Between surface and solid: `cut_with_surface`, `replace_face`, `thicken_cut`, `copy_faces` (offset 0 lifts a
  face off), `add_mid_surface` for a shell model.
- Skins, fabric and plies: `flatten_surface`. A large area change means that the ply needs darts or a split
  (`split_faces`) first.
- Wing skin: `add_wing(surface=True)` -> `add_planar_surface` on root and tip -> `knit_surfaces` (solid), or
  `thicken_surface(side="outside")` for a shell; `trim_surface` with a plane cuts it at a rib or spar.

## Materials and appearances

- `list_materials` filters and ranks: `sort_by="specific_strength_kn_m_kg"` for the lightest tie,
  `"specific_stiffness_mn_m_kg"` for the lightest beam in tension, `minimum={"yield_mpa": 400}` to exclude.
- `set_material` puts it on the part, on single bodies, on configurations or on an assembly's components (that
  changes the part file, so all its instances; save it). Check the mass it returns by hand once.
- `get_materials` shows the parts without a material. They count as 1000 kg/m3 and spoil the mass, the CG and
  `mass_report`.
- Not in the library: `set_material(name, density_kg_m3=...)` for the mass only; `create_material` with datasheet
  or test values when strength matters. Never invent values. A laminate entered as one isotropic material is
  right for mass and only a rough guess for stress and stiffness.
- `set_appearance` changes looks, never mass. A face's colour covers a feature's, that covers a body's, and that
  the part's; in an assembly the component's colour covers them all.

## Shaping, sketches and planes

| Wanted | Tool |
|---|---|
| A rib, channel or tube wall from one line | `extrude_thin`, with side "both" for a wall centred on the line |
| A groove, bore or duct along a curve | `add_sweep_cut`; between different outlines `add_loft_cut` |
| A rod, tube, spring or handle along a path in space | `add_3d_sketch` or `add_helix`, then `add_sweep` |
| A thread | `add_cosmetic_thread` for drawings and light models, `add_thread` for a real or printed one |
| Mould draft | `add_draft` before the fillets, then `draft_analysis` |
| Shrinkage | `scale_body`, last in the tree |
| A pocket that fits another body | `add_indent` with clearance, or `cut_offset_pocket` |
| A bent bar or panel | `bend_body`; for sheet metal `convert_to_sheet_metal` or `add_base_flange` |
| Copies at odd places | `add_point_pattern`; along an edge or curve `add_curve_pattern` |
| A change to an imported part | `move_face`, `delete_face`, `replace_face`: it has no dimensions to set |
| A fillet that fails on its edge | `add_face_fillet` between the two faces |
| A fillet with two radii, a conic one, a smooth one for airflow | `blend_edges` |
| Lightening holes, perforation, isogrid, honeycomb | `add_fill_pattern`; holes that change size along a rib: `add_variable_pattern` |
| A hole of several diameters | `add_stepped_hole` |
| The other hand as a part of its own | `mirror_part` |
| How much a tank holds | `internal_volume` with a plane at each opening |

- Sketch from the part, not from copied numbers: `sketch_from_face` (offset for gaskets, lips and lids),
  `sketch_from_edges`, `add_section_sketch`. What is built on them follows later changes.
- `import_dxf`: compare the size that comes back with the drawing. A file without a unit is read in `unit`.
- `bend_body`, `scale_body` and `move_face` work on the finished shape, so the dimensions before them keep their old
  values. Put them late, and say so to the user.
- Planes: `add_mid_plane` for a mirror, `add_angled_plane` for a slanted hole or boss, `add_plane_from` for three points.
- `add_station_planes` puts frames and ribs at their stations: one call for the whole row.
- `add_bounding_box` gives the stock size to cut from; `add_center_of_mass` marks the balance point.

## Editing sketches

Segments go by number ("#0", from `read_sketch`), by an end ("#0:start", "#0:end") or by a point [x, y, z] on them.
- Shape: `trim_sketch`, `extend_sketch`, `split_sketch`, `round_sketch` (radius or chamfer), `offset_sketch`.
- Copies: `mirror_sketch`, `pattern_sketch`, `move_in_sketch` (move, turn, scale, copy). For holes and bosses a pattern of the feature is better.
- Rules: `add_sketch_relation`, `add_sketch_dimension` with its value; `define_sketch` lets SolidWorks do the rest.
  `list_sketch_relations` and `delete_sketch_relation` when something holds a segment that must move.
- A feature refuses the sketch: `check_sketch(sketch, use="extrude")` names open ends, gaps and crossings.
- Frames of a fuselage or a canopy: `add_conic_sketch`; rho 0.4142 is a quarter circle, more is fuller.
- One edit is one step for `undo`. A new sketch is taken back with `delete_feature`.

## Drawings

1. `new_drawing` (views and sheet), then `add_model_view`, `add_projected_view`, `add_section_view`, `add_detail_view`,
   `add_broken_out_section`. `adjust_view` moves, scales and turns them; `align_view` keeps them in line.
2. `add_center_marks` and `add_centerline`, before the dimensions that use them.
3. Dimensions: `insert_model_items` brings those of the model; `add_drawing_dimension` adds what is missing, picked by
   points of the model in mm. `add_chamfer_dimension`, `add_hole_callout`, `add_hole_table` for the rest.
4. `set_tolerance` where a fit or function needs one, not on everything. Fits: hole_fit "H7" with shaft_fit "g6".
   Datums, frames and general tolerances: chapter Tolerances.
5. `arrange_dimensions`, `move_dimension`; `set_dimension_text` for "4x" and "TYP".
6. `add_leader_note`, `add_weld_symbol`, `add_text_table`, `add_revision_table` and `add_revision_cloud`.
7. `save_drawing` as .pdf and look at the picture: overlaps show there and nowhere else.

- Any flat face square on: `add_relative_view`. Two positions of a mechanism: `add_alternate_position` with a configuration.
- Chains and baselines in one call: `add_dimension_series`. Item numbers: `add_balloons`; bolt, washer and nut together `add_stacked_balloon`.
- Notes list: `add_flag_note` beside the place, the text in `add_note`. Changes: `add_revision_symbol`, `add_revision_cloud`.
- Sheet: `change_sheet` (scale, paper, projection, format file), `set_drafting_standard`. Logos and details: `add_block`, made by `save_block`.
- `format_edges` recolours, dashes or hides edges by hand; `hatch_area` marks a zone. A hidden edge comes back only by drawing the view anew.
- A new issue: `replace_view_model` shows the next version in the same views, `compare_drawings` lists what changed.
- One sheet per part or step: `add_sheet`. Points on the sheet are mm from its lower left corner.
- `list_drawing_dimensions` gives the names that `set_tolerance`, `move_dimension` and `delete_drawing_dimension` take.
- What is added after `set_layer` lands on that layer; `set_layer("none")` ends it.

## Tolerances (GD&T, fits, stack-ups)

Tolerance what the part must do, not every edge. Ask what touches what, what turns, what seals and what a screw must
pass; those faces get tolerances, everything else the general note.

Order of work
1. Datums from the assembly: A the face the part rests on (3 points), B the one that aligns it (2), C the one that stops
   it (1). A bore or shaft the part turns on is a better A than a face. Large, reachable, made early; not a rough edge.
2. Form and orientation of the datums first: A flatness, B perpendicularity to A, C perpendicularity to A | B.
3. Sizes and fits (`iso_fit`), then positions, profiles, runouts from those datums, then `add_general_tolerance_note`.
4. `check_gdt`, and look at the picture (`save_drawing` as .pdf, `screenshot` for a part).

Which characteristic
| The function | Take | Datums |
|---|---|---|
| a face seals or carries | flatness | none |
| a face stands square / level / at an angle | perpendicularity / parallelism / angularity | yes |
| holes for screws, pins, dowels | position, diameter=True, mmc for clearance holes | A, B, C |
| threaded or press-fit holes | position with projected_mm = thickness of the other part | A, B, C |
| a free shape, a casting, a skin | profile_surface | A, B, C or none |
| a shaft turns in bearings | runout, total_runout | the bearing seats, 'A-B' |
| a round fit, alone | circularity, cylindricity | none |
| the axis of a pin or hole is straight | straightness on its size dimension, diameter=True | none |
Concentricity and symmetry left ASME Y14.5 in 2018: position or runout says the same and can be measured.
On one feature each step is tighter than the one before: position > orientation > form. A form tolerance as wide as the size says
nothing (rule #1 of ASME; in ISO only with the envelope sign (E)). ASME and ISO differ there: name the standard on the sheet.

Modifiers
- mmc (M): the tolerance grows as the hole gets larger. For clearance, where only assembly counts. Not for alignment,
  press fits or bearings. lmc (L): for the least wall. 'B(M)' lets a datum of size shift too.
- projected_mm (P): where a stud or screw stands out of the hole. free_state: thin and soft parts, measured unclamped.
- `position_tolerance`: floating (clearance holes in both parts) T = H - F; fixed (thread in one) 2T = H - F.
- `check_position` judges a measured hole: 2 x the root of dx2 + dy2 against the tolerance and its bonus.

Fits (hole basis): H7/g6 slides, H8/f7 runs with oil, H7/h6 locates by hand, H7/k6 light push, H7/n6 firm, H7/p6 press,
H7/s6 shrink, H11/c11 loose. A dowel: m6 pin, H7 in one part, F7 or a slot in the other.

Stack-ups: `tolerance_stack` from one side of the gap round to the other, each size once, those that fill the gap negative.
Worst case for safety and small numbers; statistical from about four sizes on, in series production. The sizes with the
largest share are the ones to tighten, or take a shorter chain.

What a process holds, roughly: 3D print 0.2-0.3, laser 0.1-0.2, bending 0.3-0.5 and 1 degree, milling and turning 0.05-0.1,
with care 0.02, reaming H7, grinding 0.005-0.01. Below that it costs; ask before going there.

On a drawing
- `add_gtol` puts the frame, `add_datum` the letter; on an edge that is the face.
- The frame's leader to an edge speaks of the surface, `dimension=` of the axis or
  middle plane. Position goes under the hole's dimension ('4x' by set_dimension_text) with the distances to the datums
  basic: `set_tolerance` kind "basic".
- `second=` is a lower line: composite for a pattern (place wide, spacing tight), composite=False for two frames of one
  characteristic. Datum targets (`add_datum_target` A1, A2, A3) for castings and sheet parts. all_around, between for profiles.
- `list_gdt` names the symbols; `edit_gtol` changes, `delete_gdt` removes them.

On the part (DimXpert, for model-based definition)
`set_units` 'mmgs' first: new parts count in inches here, and the frames show that unit.
1. `add_part_datum` A, B, C by a point on each face. 2. `add_part_dimension` on each hole or shaft: size with plus or fit;
equal holes count as one pattern. 3. `add_part_gtol`; mmc works only after the size. A datum must be there before a frame
names it. 4. `check_gdt` tells how many faces have a tolerance.
- `auto_tolerance_part` does the whole part from its datum faces: a start, to be gone over for function.
- In the drawing: `insert_part_tolerances`. Change them on the part, not on the sheet.
- Free state and tangent plane can only be drawn on a drawing.

## Changing and checking a model

- Someone else's part: `document_info`, `list_features`, `feature_info` on what you mean to change, `whats_wrong`. Only
  then `set_dimension` or an edit.
- Insert something earlier in the history: `roll_back(feature)`, build, `roll_back()` to the end, `whats_wrong`.
- Names help the next reader: `rename_feature`, `rename_dimension` ("thickness", not "D1"), `group_features`, `add_comment`.
- `undo` takes back the last changes, also a person's own; `delete_feature` is safer where a feature has a name. Undo
  knows nothing of names, folders and suppression: reverse those with their own tool.
- The person points: `get_selection`. You point: `highlight`. To look inside: `section_screenshot`.
- What must not change by accident: `freeze_features`. Limits that later changes must keep (mass, size): `check_limits`.
- Old issue against new: `compare_parts` gives the material added and taken away.
- `measure` between two points; `check_geometry` after an import and before an export; `rebuild_times` when it is slow.

Assembly structure:
- What a large assembly is made of: `assembly_report`; `find_components` by name, property, material, size or place.
- `isolate_components` to work on a few; `set_lightweight`, `make_speedpak` and `save_assembly_as_part` when it gets slow.
- `component_tree` first. `form_subassembly` groups what moves as one; `set_flexible` lets its inner joints move;
  `dissolve_subassembly` brings the parts back up. Mates across the border can fail: `whats_wrong` after each.
- A part that differs between two places: `set_component_configuration` for a size of the same part, `make_independent`
  for one that goes its own way.
- `suppress_components` takes parts out of mass, mates and checks; `show_components` only hides them.
- `rename_component(rename_file=True)` changes the file on disk. Other assemblies and drawings that use it lose it:
  ask the user first.

## Sheet metal

1. Channel, angle, hat: `add_base_flange(points, thickness, radius, closed=False, depth_mm=...)`. The sheet lies to the right of the
   way the points run: go round a channel down, across and up from the left, and the points are its inside face.
   A flat plate: closed=True with its outline (the sheet lies below z = 0).
2. Holes with `add_hole_on_face`, cut-outs with `cut_profile_on_face`, on the finished shape.
3. Walls: `add_edge_flange` with a point on each edge; round several edges with mitred corners `add_miter_flange`.
   A safe or stiff edge: `add_hem` on an edge from `list_edges`. Stiffer: `add_cross_break`, `add_sheet_gusset`,
   `add_forming_tool` (beads, louvres, lightening holes with a flange).
4. A tray or cover: a solid block of the outside size, then `convert_to_sheet_metal` with the edges that become bends.

The blank
- `flat_blank_length` with the same points, radius and k_factor gives its length; `add_base_flange` returns the same number.
  K is about 0.44 for air bending with R near T, 0.33 for a sharp bend, 0.5 for a large radius; the shop's own value is better.
- Where a hole goes in the blank: `flat_blank_length` of the points from the edge up to that hole.
- `flat_pattern(path.dxf)` unfolds the bent part by calculation, also an imported one: outline, holes and bend lines, with the bend table.
  Compare its size with `flat_blank_length` once. It lays out planes and cylindrical bends; beads and louvres stay as they are.
- Two open sketches joined by bends, such as a square-to-round duct half: `add_lofted_bend`.
- Cutting file of a flat part (DXF 1:1): `new_drawing(part, model_dimensions=False)`, `delete_view` all but the first,
  `adjust_view(view, scale=[1, 1])`, `save_drawing("plate.dxf")`. It holds the outline, the holes and a centre mark in each hole.

Gauge numbers: `sheet_gauge` (they differ for aluminium and steel).
Rules of thumb: inside radius at least T (aluminium 6061-T6 3 T); a flange at least 4 T + R high; holes at least 2 T + R away from
a bend and not smaller than T; one thickness and one radius for the whole part; 0.3-0.5 mm and 1 degree per bend.

## Frames and weldments

1. The profile: `make_weldment_profile("square_tube", [20, 2])`, also round_tube, rect_tube, angle, flat_bar, round_bar; or an installed one:
   `search_library(kind="profiles")`, then `library_sizes`.
2. The centre lines: `add_3d_sketch(spline=False)` for one chain through space, closed by repeating the first point;
   `add_profile_sketch` for several separate lines in a plane, such as the legs.
3. `add_structural_member(sketch, profile path)`: corners within one sketch are mitred.
4. A member of another sketch is not trimmed by itself: `trim_members`, for round tubes with coped=True.
5. Equal members: model one side, then `mirror_bodies` or `pattern_bodies`. The cut list counts them together.
6. `add_end_caps` closes open ends. `add_gusset` takes a point on each of the two faces that meet in the corner.
7. `set_material`, then `cut_list(path)` as CSV. Lengths go to the tip of the mitre: that is what is sawn.

- Hand check: section area x length of the centre lines. Mitres change nothing in it.
- Weld beads: `add_weld_bead` as a light mark with its length, `add_weld_symbol` on the drawing. Leave 1-2 mm of play where something must fit in, welding pulls.
- Holes, plates and feet come after the members, as bodies of their own (merge=False) if they are cut separately.
- Loads: `frame_analysis` on the same sketch of centre lines, chapter Strength.
- In the workshop: `tube_notch` prints the paper pattern for a fish mouth, `tube_bend_table` gives the bender's figures.
- Plates that find their place by themselves: `add_tab_and_slot`.

## Variants, equations and properties

One part in several sizes:
1. Names first: `rename_dimension` ("length", "thickness") and `rename_feature`; the tables below read by them.
2. What must follow, follows: `set_equation('"x@Sketch2" = "length@Sketch1" / 2')` keeps a hole centred. Change one size and look
   whether all of it moves along before you make variants.
3. `make_variants([{"name": "Long", "dimensions": {"length@Sketch1": 120}, "suppress": ["Hole"], "properties": {"PartNo": "P-120"}}])`:
   one configuration each, with its mass, volume and box in return. Compare each with a hand calculation.
4. `activate_configuration` to look at one; in an assembly `set_component_configuration` picks the size.

- Give in a variant only what an equation does not drive. Later changes for some of them: `set_dimension_in_configurations`,
  `suppress_in_configurations`.
- A few sizes of one thing: variants. Something with other features and its own drawing: a file of its own (`save_copy`).
- Data lives in the part file, not in the drawing: `set_custom_properties({"PartNo": "P-120", "Finish": "anodised"})`. Parts lists and
  title blocks (`fill_title_block`) read it from there. Properties of a variant go before those of the file.
- The lightest one that still fits: `design_study` tries every combination and ranks them.
- A range test: `set_equations` with the smallest and the largest value; `failing_features` names what breaks.

## Building an assembly

1. Parts first, each with `set_material` and `set_custom_properties` (PartNo, Description), saved and closed.
2. `new_assembly`; the first `insert_component` is the base and stands fixed. Parts drawn in place, in the assembly's own coordinates,
   go in at 0, 0, 0 and fit at once.
3. Each other part: insert it near its place, then mates (chapter Mates). A pin or screw: concentric with lock_rotation, then coincident.
4. Bolts in a hole pattern: `pattern_with_feature`, which follows the holes. Other equal parts: `pattern_components`; the copies are fixed and independent of each other. The other side: `mirror_component`,
   with opposite_hand=True where a left-hand part is needed.
5. `component_freedom`: only what must move is free. `check_interference`: nothing overlaps; `measure_distance` for the clearances;
   `check_motion` for what moves; `check_clearance` for what comes too close, `check_hole_alignment` for bolts that would not go in.
6. `get_materials` (no part without), then `mass_report`; add up the masses by hand once.

Hand-over
- `export_bom(path)` as CSV with quantities, properties, material and mass; `exclude_from_bom` for dummies.
- `explode([{"components": [...], "direction": "z", "distance_mm": 50}])`, `screenshot`, and `show_exploded(False)` back again.
- Assembly drawing: `new_drawing(assembly, model_dimensions=False)`, `add_bom_table(view)` with its balloons, `save_drawing` as .pdf.
- `pack_and_go(folder, prefix)` copies the assembly with all its files; the copies refer to each other, not to the originals.

More
- Bolts, nuts, bearings, O-rings: chapter Standard parts. A part drawn to fit in place: `new_part_in_assembly`. Drilled together: `cut_assembly`.
- Belts and chains: `add_belt` gives the length. A keep-out zone: `set_envelope`.
- A bought engine or a weighed part: `override_mass` in its file. `save_bodies` turns a part of several bodies into an assembly.

Above some 20 parts: sub-assemblies by what is put together first (`form_subassembly`), each checked on its own.

## Standard parts and libraries

1. `search_library("iso 4762")`: bolts, nuts, washers, pins, keys, bearings, O-rings, retaining rings, gears of the installed SolidWorks Toolbox.
2. `library_sizes(item)`, then `library_sizes(item, size)` for lengths and choices. Inch items take inches.
3. `make_standard_part(item, size, path, length)` writes an ordinary part file; `insert_component` and mates put it in place.
- Threads there are drawn plain, as they should be: a hundred real threads make an assembly slow.
- Other kinds: `search_library(kind="features")` with `insert_library_feature` (slots, keyways), "forming tools" with `add_forming_tool`,
  "profiles" with `add_structural_member`, "templates" and "sheet formats".
- No Toolbox on this computer, or an aircraft standard it lacks (AN, NAS): model the part once with a design table (`make_variants`).
- Numbers for own parts: `next_part_number`; who uses a file: `find_where_used`.

## Checks before release

1. The file: `check_document` (units, standard, properties, material, names, sketches), `whats_wrong`, `check_geometry`.
2. The part: `check_machining` or `check_undercuts` or chapter Sheet metal, `thickness_analysis`, `check_symmetry` where both sides must match,
   `edge_deviation` for skins that must run smoothly into each other.
3. The assembly: `check_interference`, `check_clearance`, `check_hole_alignment`, `get_materials`, `mass_report`.
4. Against the last issue: `compare_parts`, `compare_drawings`.
5. The measuring list: `inspection_sheet` numbers the drawing and writes the CSV; when it comes back filled in, `check_measurements` judges it.
- An imported part: `repair_import` first.
- What it costs: `estimate_cost` with the shop's hourly rate and the price of the metal. Good to compare two designs, not as an offer.

## Boxes and enclosures

Base and lid from one body, so that they fit:
1. Outside: `add_box`, `add_fillet` on the z edges. Size = contents + clearance + 2 walls.
2. Hollow and closed: `add_shell(wall, "none")`.
3. Joint: `add_plane("front", offset_mm=...)`, `split_body(plane)`, `rename_body`, and `save_body` for each half: a file of its own that
   still follows this master. Change sizes in the master.
4. Lip on the base: `sketch_from_face(point on the rim, offset_mm=-1.3)`, then `extrude_thin(sketch, 2, 1.1, side="other")`.
   With a 2.4 wall: 1.3 stays outside, a lip 1.1 thick and 2 high.
5. Groove in the lid: `cut_offset_pocket` on its joint face with rim_mm=1.15 and depth_mm=2.2: 0.15 play at the side, 0.2 at the end.
6. Inside: screw posts and board supports with `add_boss_on_face`, a pilot hole in each with `add_hole_on_face`.
7. Openings: `cut_profile_on_face` as deep as the wall; vents as one slot and `add_linear_pattern`. A label: `add_text_on_face`.
8. Both halves in an assembly at 0, 0, 0: `check_interference` must find nothing; `section_screenshot` shows the joint.

- The base's joint face looks along the split, the lid's looks back: '+z' there, '-z' here.
- Walls: printed 2-2.4 mm, moulded 1.5-2.5. Play in the joint: printed 0.2-0.3 mm on each side, moulded 0.1.
- Connectors: opening = plug + 0.5 mm all round; look how far the plug reaches in through the wall.
- Screw posts: outside 2-2.5 x the screw, pilot hole for self-tapping screws in plastic about 0.8-0.85 x. Not in the corner of the fillet.

## Moulded and cast parts

1. Decide the pull direction and where the mould parts. Everything is judged from there.
2. Outside with draft from the start: `add_extruded_profile(..., draft_deg=2)`; on a finished shape `add_draft`.
3. Fillets that shape the outside, then `add_shell` with the open side: one wall everywhere, rounded inside too.
4. Ribs (`add_rib`) 0.5-0.6 x the wall, bosses with a hole, small fillets last.
5. `draft_analysis(pull, 1)`: "vertical" and "insufficient" need draft. "negative" is right for the inside, which the core forms from the
   other side; on the outside it is an undercut.
6. `thickness_analysis(min)`: a low value along a sharp edge is the edge, not the wall. Thick spots sink: hollow them out.

The mould, in the same part
0. `check_undercuts(pull)`: nothing may be trapped.
1. `scale_body(1.005, "origin")` for shrinkage: about 0.5 % ABS and PC, 1-2.5 % PP, PE and PA, 0.6 % die-cast
   aluminium, 1.3 % sand-cast. Ask the maker.
2. A flat parting line: `split_mould(height_mm)` makes both halves at once, holes shut off. Otherwise by hand, steps 3 to 5:
   the block around it: `add_extruded_profile(..., merge=False)`, its lower face on the parting plane.
3. `combine_bodies("subtract", block, [part])`: the cavity block and, apart from it, the core that filled the part.
4. The core's plate: a plane below, `add_extruded_profile_on_plane(..., merge=False)`, `combine_bodies("add", plate, [core])`.
5. `save_body` for each half. By hand: block minus the scaled part = both bodies together.

- Draft: 1 degree per side at least, 2-3 for textures, 3-5 for sand casting. Wall: plastic 1.5-3 mm, die casting 1.5-3, sand 4-6.
- Holes and hooks across the pull need slides: move them, or open them from below.
- An open side of the part must lie flat on the parting plane; other parting surfaces need `add_ruled_surface` and `cut_with_surface`.

## Machined parts (milled and turned)

Milled
- Start from stock: `add_bounding_box` gives its size. Model as it is cut: outside, pockets, holes, broken edges last.
- Pockets: `cut_profile(..., corner_radii_mm=r)`. r a little more than the cutter's; the cutter's length allows a depth of about
  6-8 x r. No sharp inside corners: where a square part must go in, give the corners a relief hole.
- `add_hole_wizard("tapped", "M5", ...)`: thread 1.5-2 x D deep, drilled 2-3 threads deeper. From more than one side means more
  than one clamping: count the sides.
- `add_chamfer(0.5, "+z:outline")` breaks the edges; or say so once in a note.
- Walls from 1 mm in metal, 2 mm in plastic; the same few radii and hole sizes throughout.

Turned
- One half section: `add_revolved_profile(points, axis_mm=[[0, 0], [100, 0]], corner_radii_mm=[...])`, one radius per point, 0 for a
  sharp one. Check: pi x (r1^2 l1 + r2^2 l2 + ...).
- The radius in a shoulder is smaller than that of the bearing or gear that sits against it.
- Keyway: `add_slot_sketch(start, end, width, plane="front", offset_mm=shaft radius)`, `cut_sketch(depth_mm=...)`. In the bore:
  `cut_profile` with a rectangle from the centre up to the keyway's top. Sizes from DIN 6885 or ANSI B17.1, by shaft diameter.
- `add_cosmetic_thread` on the shaft's edge for the drawing; `add_thread` only when the thread is printed.
- Tolerances: `iso_fit` on seats and bores, runout to the bearing seats, a finish where something turns or seals (`add_surface_finish`).

## Gears, cams and springs

Spur gears
- `add_spur_gear(module, teeth, width, bore, backlash_mm=...)` in a new part, true involute. Module m: pitch diameter m z,
  tip m (z + 2), root m (z - 2.5). Ratio = z2 / z1. The same m and pressure angle for both.
- Choose: z from 18 up (fewer are undercut and weaker), width 8-12 m, no common divisor of z1 and z2 for even wear.
  Printed: m from 1 up, backlash 0.15-0.2 mm; steel about 0.05 m.
- Hub: `add_boss_on_face` on '+z', then the bore through both with `add_hole_on_face`; make the gear without a bore then.
- Pair: centres m (z1 + z2) / 2 apart, the second along +x. A tooth space of the first lies on +x, so the second needs a tooth
  on -x: with an odd number of teeth it has one, with an even number turn it by 180 / z2 (`set_component_transform`, rz_deg).
  `check_interference` finds nothing when it is right.
- Then concentric and coincident mates on the shafts, and `add_gear_mate(a, bore, b, bore, z1, z2)` last: it holds the angle they
  have now. An angle mate on one of them (from 90 degrees) drives both: `check_motion`.
- Rack: a bar with its top m above the pitch line; cut one trapezoid with corners at +-(pi m / 4 + 0.364 y), y from -1.25 m to above
  the top; `add_linear_pattern` with step pi m. The gear's centre is m z / 2 above the pitch line, a tooth in a space.
  `add_rack_pinion_mate` with the pitch diameter.
- Not offered: helical, bevel, worm and internal gears. A supplier's STEP does it.

Cams: one closed outline without corners (`add_extruded_slot`, `add_extruded_spline`), a flat or round follower that can only slide,
`add_cam_mate`. Lift = the change of the distance from the shaft to the outline.

Springs
- `add_helix(diameter, pitch, turns)`, then `add_sweep(helix, diameter_mm=wire)`. The diameter is that of the wire's centre;
  outside = that + wire.
- Closed ends: `add_variable_helix([[0, 1.1 d, D], [2.2 d, 1.1 d, D], [h1, p, D], [h2, p, D], ...])`, the same closed end on top. A pitch
  below the wire diameter makes the coils cut into each other.
- Volume = wire area x `length_mm` of the helix. Rate k = G d^4 / (8 D^3 n), n the working coils, G 79 GPa for spring steel.

## Pipes, tubes and ducts

1. The centre line, corner points only: `add_3d_sketch(points, spline=False, bend_radius_mm=...)`. A bend that does not fit between two
   corners is refused. `length_mm` is the length to cut.
2. `add_sweep(path, diameter_mm=outside, wall_mm=...)`. Check: wall area x length. A hose or cable: spline=True.
3. Ends: a flange with `add_revolved_profile` about the pipe's axis, from the bore's radius outwards, so the pipe stays open; that end
   must lie in the Front plane, so start the pipe there. Its holes:
   one with `add_hole_on_face` as deep as the flange, then `add_point_pattern` (`add_circular_pattern` turns about z only).
4. In an assembly draw the pipe in the assembly's coordinates and insert it at 0, 0, 0; `check_interference` along its way.

- Bend radius to the centre line: 2-3 x the outside diameter for metal tube, straight 1.5-2 x between bends. The same radius everywhere is
  one tool. Hoses: the maker's smallest radius.
- Another section, a handle or a rail: `add_sweep(path, profile_sketch=...)`; the profile starts at the path's first point, square to it.
- Ducts: `add_lofted_solid` from one outline to the other, round or polygon, then `add_shell(wall, ["-z", "+z"])` opens both ends.
  Keep the area about the same all the way; where it gets wider, each wall at most some 7 degrees off the axis.
- A duct through a solid block: the same path with `add_sweep_cut`; between different outlines `add_loft_cut`.

## Strength and stiffness by hand

Hand calculations for sizing, not a simulation: they know the shape only by the numbers you give. Say that with every result, and never
call a part safe on them alone.

| Question | Tool |
|---|---|
| A beam with any supports and loads | `beam_check`; from a drawn section `bending_check` |
| A welded tube frame, an engine mount, a truss | `frame_analysis` on the sketch of its centre lines |
| Does a strut or pushrod buckle | `column_check` |
| A skin panel: pressure, buckling, drumming | `panel_check` |
| Bolt and rivet patterns, a lug with its pin | `fastener_check`, `lug_check` |
| Repeated loads | `fatigue_life`; at a hole stress_concentration is about 3 |
| Equipment that shakes or falls | `mount_check` |
| A tube or tank under pressure | `pressure_check` |
| Heat through a wall, growth with temperature | `wall_heat`, `thermal_growth` |
| A composite laminate | `laminate_check` |
| Bearings, cams | `bearing_life`, `add_cam` |
| Pressure lost in a line, lift of a section, a float in the water | `duct_flow`, `airfoil_pressure`, `buoyancy` |

- material is a name from `list_materials` or numbers; many library materials lack a yield strength: ask for the datasheet value.
- Margin 0 = just at the limit, 1 = twice as strong as needed, below 0 = fails. Loads are the user's: limit or ultimate, ask which.
- First a simple case you can check in your head, then the real one.

By drawn section

1. The section: a closed sketch, or an end face of the finished part (`list_faces` index) -> `section_properties`: area, second moments,
   centroid.
2. `material_info` for yield strength and Young's modulus.
3. `bending_check(sketch, length, force, "tip" | "uniform", yield_mpa=, youngs_gpa=)` for a beam held at one end: moment, stress, margin
   (0 = just yields; 1 = twice as strong as needed), deflection. bending_axis: the section's axis it bends about.

Other cases from the same numbers (F the total load, L the length, E I the stiffness; stress = moment x c / I)
| Case | Largest moment | Deflection |
|---|---|---|
| held at one end, load at the tip | F L | F L^3 / 3 E I |
| held at one end, spread load | F L / 2 | F L^3 / 8 E I |
| on two supports, load in the middle | F L / 4 | F L^3 / 48 E I |
| on two supports, spread load | F L / 8 | 5 F L^3 / 384 E I |
| both ends clamped, load in the middle | F L / 8 | F L^3 / 192 E I |
Load in the middle of two supports = `bending_check` "tip" with half the length and half the force.
- Pull: F / A. Shaft in torsion: T r / J, J = `polar_mm4`, for round shafts and tubes only. Thin pipe under pressure: p r / t.
- A hole in a pulled plate: stress x 3 at its edge. Sharp inside corners likewise: round them.
- Too weak or too soft: height counts with its cube, thickness once. Put material far from the centre line, close open sections.
- Safety on yield: 1.5-2 for known loads, 3-4 for shocks, uncertain loads or printed parts across the layers. Ask the user for the load; do
  not make one up.

## Pictures and presentation

- `set_appearance` first: few colours, one per function; `list_appearances` for metal, glass, wood. Material and mass stay as they are.
- `screenshot(path, view=...)`, or from_dir=[-1, 1, 1] for the side that shows most; zoom_mm for a detail. from_dir points from the model to
  the eye. Look at the file before you send it.
- Inside: `section_screenshot(path, "right", offset_mm)` cuts only the picture. Or a see-through cover:
  `display_state("Glass", create=True)`, then `set_appearance(components=["cover-1"], transparency=0.8, this_display_state=True)`.
- A display state keeps hidden parts (`show_components`) and such looks; a new one starts as a copy of the current one. Go back with
  `display_state(first name)`: closed, see-through and open from one assembly.
- How it goes together: `explode`, steps along the way each part is put in, large to small; `screenshot`; `show_exploded(False)`.
- The same view again later: `set_view`, `save_view("Mine")`, `set_view("Mine")`.
- The look of the window: `set_display` (style, perspective, background), `set_light`. A logo or markings: `picture_on_face`.
- Movement: `animate(path.gif)` as a turntable, an explode or a joint through its range; `trace_path` for the way a wheel or a rod end goes.
- For people without SolidWorks: `export_3d` as 3D PDF, eDrawings or .glb for a browser or AR.
- A set that explains a thing: whole from in front, whole from behind, cut open, exploded, one detail. A drawing (.pdf) when sizes matter.
- Printing a presentation model: `export` as 3MF with quality "fine".

## Files and hand-over

| For | Format |
|---|---|
| Another CAD system, a machine shop | STEP; Parasolid (.x_t) where both sides use its kernel |
| 3D printing | 3MF, else STL, quality "fine" |
| Laser, water jet, plasma | DXF 1:1 from `flat_pattern`, chapter Sheet metal |
| Someone without CAD | `export_3d`: 3D PDF, eDrawings, .glb |
| Someone who reads sizes | drawing as .pdf |
| Someone who goes on with it in SolidWorks | `pack_and_go` |

Out
1. `rebuild`, `whats_wrong`, `check_geometry`; material and properties set; `save_part`.
2. `export(path)` for one, `convert_files(files or folder, "step", folder)` for many.
3. Open the STEP again once: `open_part` must give the same volume and as many bodies. Then close it without saving.
4. STEP carries no history and no sizes to check against: send the .pdf along when tolerances matter.

In
- `open_part` for STEP, IGES, Parasolid; `open_assembly` when the file holds several parts. Then `check_geometry`, box and volume:
  a factor of 25.4 or 1000 is a wrong unit.
- `import_file` for ACIS, IFC and meshes; `repair_import` closes gaps. A mesh to rebuild: `slice_model` or `slice_mesh` gives its sections.
- Changes without history: `move_face` (longer, thicker), `delete_face` (a hole or fillet away), then normal features on top.
- Files that belong together: `list_references` shows what an assembly or drawing needs and what is missing.
- A trial: `save_copy` first, it leaves you in the original. Never rename or move part files in the Explorer: take
  `rename_component` or `pack_and_go`.
- House rules in every new file: `save_template`. A calculation or a specification kept in the model: `design_binder`.
- One folder per project, number and name in the file name, no "final2": versions go into a property "Revision".
