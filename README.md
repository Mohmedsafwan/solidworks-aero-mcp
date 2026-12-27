# solidworks-aero-mcp

<!-- mcp-name: io.github.Mohmedsafwan/solidworks-aero-mcp -->

An MCP server that lets Claude, or any other MCP client, design aircraft and general mechanical parts in
**your own running SolidWorks**: airfoils, wings, fuselages, surfaces, assemblies, sheet metal, materials,
drawings with tolerances, and first-order aircraft and strength sizing.

It serves **453 tools**: 370 of its own, plus 83 from
[solidworks-mcp](https://github.com/hjbaard/SolidWorks-MCP) by Henk Jan Baard (MIT), which it builds on.
You only need to register this one server.

<p align="center">
  <img src="https://raw.githubusercontent.com/Mohmedsafwan/solidworks-aero-mcp/main/docs/images/uav.png" width="70%" alt="Grey and orange fixed-wing UAV with propeller, landing gear and tail, modelled in SolidWorks">
</p>
<p align="center">
  <img src="https://raw.githubusercontent.com/Mohmedsafwan/solidworks-aero-mcp/main/docs/images/uav_exploded.png" width="48%" alt="Exploded view of the UAV: wings, spar, fuselage, motor, landing gear and tail surfaces">
  <img src="https://raw.githubusercontent.com/Mohmedsafwan/solidworks-aero-mcp/main/docs/images/uav_front.png" width="48%" alt="The UAV from low at the front, showing its landing gear and wing underside">
</p>
<p align="center"><em>Demo: a UAV with a 1.8 m span, modelled, assembled and exploded in SolidWorks 2025 with these tools.</em></p>

- Works on SolidWorks' **active** document, in millimetres and degrees.
- Modelling calls return the measured volume, mass and bounding box, so the agent can check its own work.
- Failures come back as `{"ok": false, "error": ...}` and the part is left as it was.
- `modelling_guide(topic)` gives the agent the working method, in 29 chapters from mates and surfaces to checks before release.

## Requirements

- Windows with SolidWorks installed and running (developed on SolidWorks 2025 SP4.1; other versions are untested)
- [uv](https://docs.astral.sh/uv/), which also fetches Python if you don't have 3.11 or newer

## Install

Claude Code:

```powershell
claude mcp add sw-aero --scope user -- uvx sw-aero-mcp
```

Claude Desktop (`claude_desktop_config.json`) and other MCP clients:

```json
{
  "mcpServers": {
    "sw-aero": {
      "command": "uvx",
      "args": ["sw-aero-mcp"]
    }
  }
}
```

Start SolidWorks, then ask for something like:

> Make a NACA 2412 wing: 200 mm root chord, 100 mm tip chord, 500 mm semi-span, 5° leading-edge sweep and
> 2° washout. Then give me its MAC and wetted area.

Your custom materials and weldment profiles are kept in the `sw-aero-mcp` folder in your home folder, so updates leave
them alone. Set the environment variable `SW_AERO_HOME` to use another folder.

## Tools

### Its own (370)

| Area | Tools |
|---|---|
| Airfoils and wings | `airfoil_info`, `add_airfoil_sketch`, `loft_sections`, `add_wing` |
| Fuselage | `add_fuselage`, `add_nose_cone` (nose shapes: conical, ogive, elliptical, parabolic, power, Von Karman, LV-Haack) |
| Aero sizing | `atmosphere`, `flight_performance`, `tail_volumes`, `mac`, `wetted_area`, `area_distribution` |
| Sizing by formulas (no FEA, no CFD) | `frame_analysis`, `beam_check`, `column_check`, `panel_check`, `fastener_check`, `lug_check`, `fatigue_life`, `mount_check`, `pressure_check`, `wall_heat`, `thermal_growth`, `laminate_check`, `bearing_life`, `duct_flow`, `airfoil_pressure`, `buoyancy`, `cutting_data` (tube frames and trusses, beams, struts, skin panels, joints, fatigue, laminates, pressure, heat, ducts) |
| Checks on the model | `section_properties`, `bending_check`, `draft_analysis`, `thickness_analysis`, `simulation_status` |
| Surfaces | `list_surface_bodies`, `add_planar_surface`, `knit_surfaces`, `thicken_surface`, `offset_surface`, `add_extruded_surface`, `add_revolved_surface`, `add_swept_surface`, `add_fill_surface`, `extend_surface`, `delete_face`, `add_boundary_surface`, `trim_surface`, `untrim_surface`, `add_ruled_surface`, `add_mid_surface`, `fillet_surface`, `flatten_surface`, `copy_faces`, `inspect_surface`, `cut_with_surface`, `thicken_cut`, `replace_face` |
| Shaping solids | `add_sweep`, `add_spur_gear`, `add_draft`, `add_dome`, `scale_body`, `wrap_sketch`, `add_sweep_cut`, `add_loft_cut`, `add_point_pattern`, `add_curve_pattern`, `move_face`, `add_face_fillet`, `add_vertex_chamfer`, `revolve_sketch`, `extrude_thin`, `bend_body`, `add_indent`, `convert_to_sheet_metal`, `add_cosmetic_thread`, `blend_edges`, `add_fill_pattern`, `add_variable_pattern`, `add_stepped_hole`, `add_tab_and_slot`, `add_station_planes`, `internal_volume`, `slice_model`, `delete_hole`, `add_cam` (also isogrid, honeycomb and perforation patterns) |
| Bodies and derived parts | `pattern_bodies`, `mirror_bodies`, `save_body`, `rename_body`, `show_bodies`, `move_copy_body`, `delete_body`, `split_faces`, `project_curve`, `add_composite_curve`, `insert_part`, `mirror_part`, `simplify_part`, `save_bodies`, `freeze_features`, `add_live_section`, `add_mate_reference` |
| Sketches, curves and planes | `add_profile_sketch`, `add_3d_sketch`, `sketch_from_face`, `sketch_from_edges`, `add_section_sketch`, `add_polygon_sketch`, `add_ellipse_sketch`, `add_slot_sketch`, `add_equation_curve`, `add_curve_from_points`, `add_variable_helix`, `import_dxf`, `add_sketch_picture`, `add_plane_from`, `add_mid_plane`, `add_angled_plane`, `add_center_of_mass`, `add_bounding_box`, `add_axis`, `add_reference_point`, `add_coordinate_system`, `add_helix` |
| Editing sketches | `offset_sketch`, `trim_sketch`, `extend_sketch`, `split_sketch`, `round_sketch`, `mirror_sketch`, `pattern_sketch`, `move_in_sketch`, `set_construction`, `add_sketch_relation`, `list_sketch_relations`, `delete_sketch_relation`, `add_sketch_dimension`, `define_sketch`, `check_sketch`, `add_conic_sketch`, `move_sketch_to_plane` |
| Mates | `add_mate`, `add_limit_mate`, `add_width_mate`, `add_symmetric_mate`, `add_profile_center_mate`, `add_slot_mate`, `add_hinge_mate`, `add_gear_mate`, `add_rack_pinion_mate`, `add_screw_mate`, `add_cam_mate`, `add_linear_coupler_mate`, `add_universal_joint_mate`, `list_mates`, `edit_mate`, `fix_component`, `component_freedom` |
| Assemblies | `pattern_components`, `mirror_component`, `explode`, `mass_report`, `pack_and_go`, `component_tree`, `show_components`, `suppress_components`, `set_component_configuration`, `rename_component`, `make_independent`, `make_virtual`, `form_subassembly`, `dissolve_subassembly`, `set_flexible`, `show_exploded`, `exclude_from_bom`, `new_part_in_assembly`, `pattern_with_feature`, `cut_assembly`, `add_belt`, `add_explode_lines`, `set_envelope`, `find_components`, `assembly_report`, `isolate_components`, `set_lightweight`, `make_speedpak`, `save_assembly_as_part`, `export_bom` |
| Standard parts and libraries | `search_library`, `library_sizes`, `make_standard_part`, `insert_library_feature` (bolts, nuts, bearings and more from the SolidWorks Toolbox on your computer) |
| Materials and appearances | `list_materials`, `material_info`, `set_material`, `create_material`, `get_materials`, `remove_material`, `list_appearances`, `set_appearance`, `list_applied_appearances`, `remove_appearances` |
| Configurations, properties, studies | `list_configurations`, `add_configuration`, `activate_configuration`, `delete_configuration`, `set_dimension_in_configurations`, `suppress_in_configurations`, `make_variants`, `get_custom_properties`, `set_custom_properties`, `delete_custom_property`, `design_study`, `check_limits`, `override_mass`, `save_template`, `run_macro`, `selection_set`, `design_binder`, `find_where_used`, `next_part_number` |
| Sheet metal, frames and tubes | `add_base_flange`, `add_hem`, `flat_blank_length`, `make_weldment_profile`, `add_structural_member`, `add_end_caps`, `add_gusset`, `cut_list`, `add_edge_flange`, `add_miter_flange`, `add_lofted_bend`, `add_forming_tool`, `add_cross_break`, `add_sheet_gusset`, `break_sheet_corners`, `flat_pattern`, `sheet_gauge`, `trim_members`, `add_weld_bead`, `tube_notch`, `tube_bend_table` (`flat_pattern` unfolds by calculation and writes the DXF) |
| Moulds | `check_undercuts`, `split_mould` |
| Drawings: sheets, views, dimensions | `new_drawing`, `open_drawing`, `list_drawing_views`, `insert_model_items`, `add_section_view`, `add_detail_view`, `add_note`, `add_bom_table`, `save_drawing`, `close_drawing`, `add_model_view`, `add_projected_view`, `adjust_view`, `align_view`, `delete_view`, `add_broken_out_section`, `add_sheet`, `rename_sheet`, `delete_sheet`, `set_layer`, `add_drawing_dimension`, `add_chamfer_dimension`, `list_drawing_dimensions`, `set_dimension_text`, `set_tolerance`, `move_dimension`, `arrange_dimensions`, `delete_drawing_dimension` |
| Drawings: symbols, tables, notes | `add_auxiliary_view`, `crop_view`, `add_surface_finish`, `add_hole_callout`, `add_revision_table`, `add_break`, `add_ordinate_dimensions`, `add_balloons`, `fill_title_block`, `add_center_marks`, `add_centerline`, `add_hole_table`, `add_leader_note`, `add_weld_symbol`, `add_text_table`, `add_revision_cloud`, `add_relative_view`, `add_alternate_position`, `replace_view_model`, `add_dimension_series`, `add_revision_symbol`, `add_flag_note`, `add_stacked_balloon`, `add_dowel_symbol`, `add_fabrication_table`, `hatch_area`, `format_edges`, `save_block`, `add_block`, `set_drafting_standard`, `change_sheet` |
| Tolerances (GD&T) | `add_datum`, `add_gtol`, `add_datum_target`, `add_general_tolerance_note`, `add_part_datum`, `add_part_dimension`, `add_part_gtol`, `auto_tolerance_part`, `insert_part_tolerances`, `list_gdt`, `edit_gtol`, `delete_gdt`, `check_gdt`, `iso_fit`, `general_tolerance`, `tolerance_stack`, `position_tolerance`, `check_position` (on drawings and on the part; ISO 286 fits, ISO 2768, stack-ups) |
| Checks before release | `check_document`, `check_clearance`, `check_hole_alignment`, `check_symmetry`, `check_machining`, `edge_deviation`, `repair_import`, `compare_parts`, `compare_drawings`, `inspection_sheet`, `check_measurements`, `estimate_cost` |
| Pictures, movement, other formats | `set_display`, `list_lights`, `set_light`, `picture_on_face`, `animate`, `trace_path`, `annotation_views`, `export_3d`, `import_file` (turntable GIFs, 3D PDF, eDrawings, glb) |
| History, measuring, document | `undo`, `roll_back`, `rename_feature`, `rename_dimension`, `rename_configuration`, `group_features`, `ungroup_features`, `add_comment`, `feature_info`, `whats_wrong`, `rebuild_times`, `check_geometry`, `document_info`, `list_references`, `set_units`, `save_copy`, `convert_files`, `measure`, `get_inertia`, `get_selection`, `highlight`, `section_screenshot`, `set_view`, `save_view`, `display_state`, `close_part`, `modelling_guide` |

### From solidworks-mcp (83)

| Area | Tools |
|---|---|
| Solids | `new_part`, `add_box`, `add_disc`, `add_cylinder`, `add_cone`, `add_extruded_profile`, `add_extruded_spline`, `add_extruded_slot`, `add_extruded_profile_on_plane`, `add_extruded_profile_on_face`, `add_boss_on_face`, `add_revolved_profile`, `add_swept_pipe`, `add_swept_profile`, `add_lofted_solid` |
| Cuts & holes | `add_hole`, `add_hole_on_face`, `add_counterbore_hole`, `add_hole_wizard`, `add_thread`, `cut_profile`, `cut_profile_on_face`, `cut_profile_through_plane`, `cut_offset_pocket`, `cut_slot` |
| Sketches & planes | `add_sketch`, `read_sketch`, `extrude_sketch`, `cut_sketch`, `add_plane` |
| Details & patterns | `add_fillet`, `add_full_round`, `add_chamfer`, `add_shell`, `add_rib`, `add_text_on_face`, `add_linear_pattern`, `add_circular_pattern`, `add_mirror` |
| Bodies | `list_bodies`, `combine_bodies`, `split_body` |
| Dimensions & history | `set_dimension`, `list_dimensions`, `set_equation`, `set_equations`, `list_equations`, `delete_equation`, `list_features`, `delete_feature`, `suppress_feature`, `reorder_feature`, `rebuild` |
| Measure & check | `get_mass_properties`, `get_bounding_box`, `list_faces`, `list_edges`, `check_printability`, `slice_mesh`, `compare_with_mesh`, `screenshot` |
| Assembly | `new_assembly`, `insert_component`, `list_components`, `replace_component`, `delete_component`, `set_component_transform`, `delete_mate`, `suppress_mate`, `check_interference`, `measure_distance`, `check_motion`, `swept_region`, `get_assembly_bounding_box` |
| Documents | `get_status`, `list_documents`, `activate_document`, `open_part`, `save_part`, `open_assembly`, `save_assembly`, `export`, `make_drawing` |

Where both servers had a tool for the same job, only one is offered
([`base_tools.py`](https://github.com/Mohmedsafwan/solidworks-aero-mcp/blob/main/sw_aero_mcp/base_tools.py) says which and why).

**Airfoils** are NACA 4-digit (`2412`), standard 5-digit (`23012`), or a Selig or Lednicer `.dat` file, for example
from the UIUC database. Span runs along +Z, chord along +X and thickness along +Y; twist is nose-up positive about
the quarter chord.

### Example: hollow wing skin

```python
add_wing(root_airfoil="2412", root_chord_mm=200, semi_span_mm=500, tip_chord_mm=100,
         sweep_le_deg=5, tip_twist_deg=-2, surface=True, name="Skin")
add_planar_surface("Skin_root");  add_planar_surface("Skin_tip")
knit_surfaces()                                           # a solid wing
# or: thicken_surface(0.5, body="Skin", side="outside")   # a 0.5 mm shell
```

## Known limits

- Sheet metal: SolidWorks' own Flatten did nothing through the API on the test computer, so `flat_pattern` unfolds the sheet by
  calculation (planes and cylindrical bends; beads and louvres stay as they are). Jog, sketched bend, closed corner, unfold and
  fold are refused through the API.
- Also refused or not usable through the API, so not offered: swept flange, lip and groove, mounting boss, snap hook, vent, deform,
  solid sweep cut, path mate, copy with mates, sketch and curve driven component patterns, sensors (`check_limits` instead) and
  decals (`picture_on_face` instead).
- `make_standard_part` reads the Toolbox data of your own SolidWorks installation. Without a Toolbox there is none; it holds no
  AN or NAS hardware.
- `split_mould` needs a flat loop of edges at the parting height.
- `import_file` passes CATIA, NX, Creo, Inventor, Solid Edge, JT and Rhino files on to SolidWorks; those are untested.
- `run_macro` runs whatever the macro does, with your rights: use only macros you know.
- `undo`: SolidWorks keeps no step for some changes (names, equations, new sketches, ...); the tool then says so and changes nothing.
- A thicken that goes inward fails where the wall is thicker than the airfoil's trailing edge. Use
  `side="outside"` or a thinner wall.
- `trim_surface` picks its pieces on screen, so the view turns for a moment and is then put back.
- SolidWorks calls a part held by a limit mate "fully defined"; `component_freedom` lists it under
  `moves_within_limits` instead.
- FEA is not included. `simulation_status` only reports whether the SOLIDWORKS Simulation add-in is available.
- `solidworks-mcp` is pinned to 0.22.0, because this server uses its internals.

The sizing and strength tools are first-order hand calculations for early design. They do not replace proper analysis,
testing or certification.

## Development

```powershell
git clone https://github.com/Mohmedsafwan/solidworks-aero-mcp
cd solidworks-aero-mcp
uv sync --extra dev
uv run python -m pytest
```

The tests need no SolidWorks. The scripts in `tests/live` run against a running SolidWorks, one at a time
(`uv run python tests/live/t1_wing.py`); they open new documents, save to `%TEMP%\sw_aero_test` and close only what they
opened. When you are working in SolidWorks, start a second one and set `SW_AERO_PID` to its process id: the tests then use
only that one. The weldment scripts also need `square_tube_20x2` and `round_tube_16x1.5`, made once with `make_weldment_profile`.
`t21` to `t41` cover the tools group by group (`t21` alone needs 7 GB: run its sections in parts); the older ones are a mix of tests and experiments, and some stop at tools
that have changed since.

## Listed on Glama

[![solidworks-aero-mcp MCP server](https://glama.ai/mcp/servers/Mohmedsafwan/solidworks-aero-mcp/badges/score.svg)](https://glama.ai/mcp/servers/Mohmedsafwan/solidworks-aero-mcp)

On [its Glama page](https://glama.ai/mcp/servers/Mohmedsafwan/solidworks-aero-mcp) you can browse the tools and see the quality score before installing. Using the tools needs
SolidWorks on your own computer.

## Credits and license

Built on [solidworks-mcp](https://github.com/hjbaard/SolidWorks-MCP) by Henk Jan Baard, installed as a dependency
(MIT). This project is released under the [MIT License](https://github.com/Mohmedsafwan/solidworks-aero-mcp/blob/main/LICENSE).

SOLIDWORKS is a registered trademark of Dassault Systèmes. This project is not affiliated with or endorsed by
Dassault Systèmes.
