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
