# solidworks-aero-mcp

<!-- mcp-name: io.github.Mohmedsafwan/solidworks-aero-mcp -->

An MCP server that lets Claude, or any other MCP client, design aircraft and general mechanical parts in
**your own running SolidWorks**: airfoils, wings, fuselages, surfaces, assemblies, materials, drawings and
first-order aircraft sizing.

It serves **208 tools**: 125 of its own, plus 83 from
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

## Requirements

- Windows with SolidWorks installed and running (developed on SolidWorks 2025 SP4.1; other versions are untested)
- [uv](https://docs.astral.sh/uv/) and Python 3.11 or newer

## Install

```powershell
git clone https://github.com/Mohmedsafwan/solidworks-aero-mcp
cd solidworks-aero-mcp
uv sync
```

Register it with Claude Code, from inside that folder:

```powershell
claude mcp add sw-aero --scope user -- uv --directory "$PWD" run sw-aero-mcp
```

Or add it to another client's MCP configuration, such as Claude Desktop's `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "sw-aero": {
      "command": "uv",
      "args": ["--directory", "C:\\path\\to\\solidworks-aero-mcp", "run", "sw-aero-mcp"]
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

Its own 125 tools:

| Area | Tools |
|---|---|
| Airfoils and wings | `airfoil_info`, `add_airfoil_sketch`, `loft_sections`, `add_wing` |
| Fuselage | `add_fuselage`, `add_nose_cone` (conical, ogive, elliptical, parabolic, power, Von Karman, LV-Haack) |
| Aero sizing | `atmosphere`, `flight_performance`, `tail_volumes`, `mac`, `wetted_area`, `area_distribution` |
| Structural checks | `section_properties`, `bending_check`, `thickness_analysis`, `draft_analysis`, `simulation_status` |
| Surfaces: create | `add_boundary_surface`, `add_fill_surface`, `add_ruled_surface`, `add_swept_surface`, `add_revolved_surface`, `add_extruded_surface`, `add_planar_surface`, `add_mid_surface` |
| Surfaces: edit | `trim_surface`, `untrim_surface`, `extend_surface`, `offset_surface`, `knit_surfaces`, `fillet_surface`, `thicken_surface`, `thicken_cut`, `cut_with_surface`, `replace_face`, `copy_faces`, `delete_face`, `split_faces`, `flatten_surface`, `inspect_surface`, `list_surface_bodies` |
| Curves and reference geometry | `add_profile_sketch`, `add_3d_sketch`, `project_curve`, `add_composite_curve`, `add_helix`, `add_axis`, `add_reference_point`, `add_coordinate_system` |
| Mates | `add_mate`, `add_limit_mate`, `add_width_mate`, `add_symmetric_mate`, `add_profile_center_mate`, `add_slot_mate`, `add_hinge_mate`, `add_gear_mate`, `add_rack_pinion_mate`, `add_screw_mate`, `add_cam_mate`, `add_linear_coupler_mate`, `add_universal_joint_mate`, `list_mates`, `edit_mate` |
| Assemblies | `component_freedom`, `fix_component`, `pattern_components`, `mirror_component`, `explode`, `mass_report`, `export_bom`, `pack_and_go` |
| Materials and appearances | `list_materials`, `material_info`, `create_material`, `set_material`, `get_materials`, `remove_material`, `list_appearances`, `set_appearance`, `list_applied_appearances`, `remove_appearances` |
| Configurations | `list_configurations`, `add_configuration`, `activate_configuration`, `delete_configuration`, `set_dimension_in_configurations`, `suppress_in_configurations`, `make_variants` |
| Drawings: sheets and views | `new_drawing`, `open_drawing`, `save_drawing`, `close_drawing`, `list_drawing_views`, `add_section_view`, `add_detail_view`, `add_auxiliary_view`, `crop_view`, `add_break` |
| Drawings: annotations | `insert_model_items`, `add_ordinate_dimensions`, `add_note`, `add_datum`, `add_gtol`, `add_surface_finish`, `add_hole_callout`, `add_bom_table`, `add_balloons`, `add_revision_table`, `fill_title_block` |
| Sheet metal | `add_base_flange`, `add_hem`, `flat_blank_length` |
| Weldments | `make_weldment_profile`, `add_structural_member`, `add_end_caps`, `add_gusset`, `cut_list` |
| Bodies, properties, help | `move_copy_body`, `delete_body`, `get_custom_properties`, `set_custom_properties`, `delete_custom_property`, `close_part`, `modelling_guide` |

From [solidworks-mcp](https://github.com/hjbaard/SolidWorks-MCP) by Henk Jan Baard come the other 83, the general part
and assembly tools:

| Area | Tools |
|---|---|
| Documents | `get_status`, `new_part`, `open_part`, `save_part`, `new_assembly`, `open_assembly`, `save_assembly`, `list_documents`, `activate_document`, `rebuild` |
| Solids | `add_box`, `add_disc`, `add_cylinder`, `add_cone`, `add_extruded_profile`, `add_extruded_spline`, `add_extruded_slot`, `add_extruded_profile_on_plane`, `add_extruded_profile_on_face`, `add_revolved_profile`, `add_swept_pipe`, `add_swept_profile`, `add_lofted_solid`, `add_boss_on_face`, `add_text_on_face`, `add_rib`, `add_shell` |
| Holes, threads and cuts | `add_hole`, `add_counterbore_hole`, `add_hole_on_face`, `add_hole_wizard`, `add_thread`, `cut_profile`, `cut_profile_on_face`, `cut_profile_through_plane`, `cut_offset_pocket`, `cut_slot` |
| Sketches and planes | `add_plane`, `add_sketch`, `read_sketch`, `extrude_sketch`, `cut_sketch` |
| Fillets, chamfers and patterns | `add_fillet`, `add_full_round`, `add_chamfer`, `add_linear_pattern`, `add_circular_pattern`, `add_mirror` |
| Bodies | `list_bodies`, `combine_bodies`, `split_body` |
| Features, dimensions and equations | `list_features`, `delete_feature`, `suppress_feature`, `reorder_feature`, `list_dimensions`, `set_dimension`, `set_equation`, `set_equations`, `list_equations`, `delete_equation` |
| Assemblies | `insert_component`, `list_components`, `replace_component`, `delete_component`, `set_component_transform`, `delete_mate`, `suppress_mate`, `check_interference`, `check_motion`, `swept_region`, `measure_distance`, `get_assembly_bounding_box` |
| Measuring and checking | `get_mass_properties`, `get_bounding_box`, `list_faces`, `list_edges`, `check_printability`, `slice_mesh`, `compare_with_mesh` |
| Output | `export` (STEP, STL, IGES, Parasolid, 3MF), `screenshot`, `make_drawing` |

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

- Sheet metal: there is no flat pattern, flat-pattern DXF export or edge flange. `flat_blank_length` calculates the
  developed length instead.
- Weldments: there is no trim/extend and no weld bead. Start T-joint members at the other member's face.
- A thicken that goes inward fails where the wall is thicker than the airfoil's trailing edge. Use
  `side="outside"` or a thinner wall.
- `trim_surface` picks its pieces on screen, so the view turns for a moment and is then put back.
- SolidWorks calls a part held by a limit mate "fully defined"; `component_freedom` lists it under
  `moves_within_limits` instead.
- FEA is not included. `simulation_status` only reports whether the SOLIDWORKS Simulation add-in is available.
- `solidworks-mcp` is pinned to 0.22.0, because this server uses its internals.

The sizing and strength tools are first-order hand calculations for early design. They do not replace proper analysis,
testing or certification.

## Tests

```powershell
uv sync --extra dev
uv run python -m pytest
```

These need no SolidWorks. The scripts in `tests/live` run against a running SolidWorks, one at a time
(`uv run python tests/live/t1_wing.py`); they open new documents and save to `%TEMP%\sw_aero_test`. The weldment
scripts also need `square_tube_20x2` and `round_tube_16x1.5`, made once with `make_weldment_profile`.
`t21` to `t24` cover the mates, surfaces, materials and merged server; the older ones are a mix of tests and
experiments, and some stop at tools that have changed since.

## Credits and license

Built on [solidworks-mcp](https://github.com/hjbaard/SolidWorks-MCP) by Henk Jan Baard, installed as a dependency
(MIT). This project is released under the [MIT License](https://github.com/Mohmedsafwan/solidworks-aero-mcp/blob/main/LICENSE).

SOLIDWORKS is a registered trademark of Dassault Systèmes. This project is not affiliated with or endorsed by
Dassault Systèmes.
