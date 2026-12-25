"""SolidWorks material databases (.sldmat, XML): read, search, compare and write. No SolidWorks needed."""

import os
import xml.etree.ElementTree as ET
from xml.sax.saxutils import quoteattr

# tag in the file -> (our name, factor from SI to our unit)
PROPERTIES = {
    "DENS": ("density_kg_m3", 1.0), "EX": ("youngs_gpa", 1e-9), "NUXY": ("poisson", 1.0),
    "GXY": ("shear_gpa", 1e-9), "SIGXT": ("tensile_mpa", 1e-6), "SIGXC": ("compressive_mpa", 1e-6),
    "SIGYLD": ("yield_mpa", 1e-6), "ALPX": ("expansion_per_k", 1.0), "KX": ("conductivity_w_mk", 1.0),
    "C": ("specific_heat_j_kgk", 1.0),
}
LABELS = {
    "DENS": "Mass density", "EX": "Elastic modulus", "NUXY": "Poisson's ratio", "GXY": "Shear modulus",
    "SIGXT": "Tensile strength", "SIGXC": "Compressive strength", "SIGYLD": "Yield strength",
    "ALPX": "Thermal expansion coefficient", "KX": "Thermal conductivity", "C": "Specific heat",
}
NAMES = {ours: (tag, factor) for tag, (ours, factor) in PROPERTIES.items()}
DERIVED = ("specific_strength_kn_m_kg", "specific_stiffness_mn_m_kg")
NAMESPACE = "http://www.solidworks.com/sldmaterials"


def derived(props: dict) -> dict:
    """Strength and stiffness per weight, the figures that rank a flying structure's materials."""
    out, rho = {}, props.get("density_kg_m3")
    if rho:
        if props.get("yield_mpa"):
            out["specific_strength_kn_m_kg"] = round(props["yield_mpa"] * 1e3 / rho, 3)
        if props.get("youngs_gpa"):
            out["specific_stiffness_mn_m_kg"] = round(props["youngs_gpa"] * 1e3 / rho, 3)
    return out


def _local(tag) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def parse(data: bytes, database: str = "") -> list:
    """Every material of a .sldmat as {name, category, database, <properties>, appearance}."""
    out = []
    for group in ET.fromstring(data).iter():
        if _local(group.tag) != "classification":
            continue
        for mat in group:
            if _local(mat.tag) != "material":
                continue
            entry = {"name": mat.get("name", ""), "category": group.get("name", ""), "database": database}
            for node in mat.iter():
                tag = _local(node.tag)
                if tag in PROPERTIES and node.get("value") is not None:
                    ours, factor = PROPERTIES[tag]
                    try:
                        entry[ours] = float(f"{float(node.get('value')) * factor:.6g}")
                    except ValueError:
                        pass
                elif tag == "pwshader2" and node.get("path"):
                    entry["appearance"] = node.get("path")
            out.append({**entry, **derived(entry)})
    return out


def load(path: str) -> list:
    with open(path, "rb") as f:
        return parse(f.read(), path)


def search(materials: list, text: str = "", category: str = "", minimum: dict | None = None,
           maximum: dict | None = None, sort_by: str | None = None, descending: bool = True) -> list:
    """Materials whose name or category holds every word of text, inside the property limits."""
    known = set(NAMES) | set(DERIVED)
    for key in [*(minimum or {}), *(maximum or {}), *([sort_by] if sort_by else [])]:
        if key not in known:
            raise ValueError(f"Unknown property '{key}'. Use one of: {', '.join(sorted(known))}.")
    words = text.lower().split()
    found = [m for m in materials
             if all(w in f"{m['name']} {m['category']}".lower() for w in words)
             and category.lower() in m["category"].lower()
             and all(m.get(k) is not None and m[k] >= v for k, v in (minimum or {}).items())
             and all(m.get(k) is not None and m[k] <= v for k, v in (maximum or {}).items())]
    if sort_by:
        found = [m for m in found if m.get(sort_by) is not None]
        found.sort(key=lambda m: m[sort_by], reverse=descending)
    return found


def check(props: dict) -> None:
    """Refuse a material that cannot exist, before it gets into a stress or mass result."""
    unknown = set(props) - set(NAMES)
    if unknown:
        raise ValueError(f"Unknown propert{'y' if len(unknown) == 1 else 'ies'} {', '.join(sorted(unknown))}. "
                         f"Use: {', '.join(NAMES)}.")
    if not props.get("density_kg_m3"):
        raise ValueError("A material needs density_kg_m3.")
    for key, value in props.items():
        if key == "poisson":
            if not 0 <= value < 0.5:
                raise ValueError(f"poisson must lie from 0 to below 0.5 (got {value}).")
        elif key != "expansion_per_k" and value <= 0:
            raise ValueError(f"{key} must be above 0 (got {value}).")
    if props.get("yield_mpa") and props.get("tensile_mpa") and props["yield_mpa"] > props["tensile_mpa"]:
        raise ValueError(f"yield_mpa ({props['yield_mpa']:g}) is above tensile_mpa ({props['tensile_mpa']:g}).")


def to_xml(materials: list) -> str:
    """A .sldmat holding these materials ({name, category, <properties>, appearance})."""
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', f'<mstns:materials xmlns:mstns="{NAMESPACE}" version="2008.03">']
    for category in sorted({m.get("category") or "Custom" for m in materials}):
        lines.append(f"  <classification name={quoteattr(category)}>")
        for m in (m for m in materials if (m.get("category") or "Custom") == category):
            lines += [f"    <material name={quoteattr(m['name'])}>", "      <physicalproperties>"]
            for ours, (tag, factor) in NAMES.items():
                if m.get(ours) is not None:
                    lines.append(f'        <{tag} displayname={quoteattr(LABELS[tag])} value="{m[ours] / factor:.9g}"/>')
            lines.append("      </physicalproperties>")
            if m.get("appearance"):
                shader = os.path.splitext(os.path.basename(m["appearance"].replace("\\", "/")))[0]
                lines += ["      <shaders>", f"        <pwshader2 path={quoteattr(m['appearance'])} "
                          f'name={quoteattr(shader)} isNewShader="1"/>', "      </shaders>"]
            lines.append("    </material>")
        lines.append("  </classification>")
    lines.append("</mstns:materials>")
    return "\n".join(lines) + "\n"


def store(path: str, material: dict, overwrite: bool = False) -> int:
    """Add a material to a database of ours (made when missing); returns how many it holds."""
    kept = load(path) if os.path.exists(path) else []
    same = [m for m in kept if m["name"].lower() == material["name"].lower()]
    if same and not overwrite:
        raise ValueError(f"'{material['name']}' exists already; overwrite=True replaces it.")
    kept = [m for m in kept if m not in same] + [material]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".new", "w", encoding="utf-8") as f:
        f.write(to_xml(kept))
    os.replace(path + ".new", path)
    return len(kept)
