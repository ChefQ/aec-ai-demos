"""Load BIM data into the LadybugDB graph.

Two entry points:

  * ``load_synthetic``  — generate a realistic multi-storey concrete structural
    building parametrically (NO external data, NO ex-employer data, always
    runnable).
  * ``load_ifc``        — ingest a real open IFC model (e.g. the buildingSMART
    Duplex or Revit-STR sample) via IfcOpenShell, mapping IFC element types to
    the same schema. Lazily imports ifcopenshell so the synthetic path has no
    heavy dependency.

Both produce the identical, IFC-native graph shape:
    Project -> Site -> Building -> Storey -> {Beam, Column, Slab, Wall, Footing}
    element -[:MADE_OF]-> Material (with f'c for concrete)
    element -[:REINFORCED_BY]-> Rebar
"""
from __future__ import annotations

import logging
import re
import uuid
from typing import Dict, Optional

from .ladybug_client import LadybugManager, get_ladybug_manager

logger = logging.getLogger("BIM_LOADER")

# Structural element labels that can be reinforced / made of a material.
_STRUCTURAL_LABELS = ["Beam", "Column", "Slab", "Wall", "Footing"]
_REBAR_HOST_LABELS = ["Beam", "Column", "Slab", "Footing"]

# Deterministic square column cross-section (mm) indexed by grid row gy
# (0..4), so the synthetic demo has a natural CSA A23.3-14 §10.9.1
# min-reinforcement PASS/FAIL mix across the grid.
_COL_SECTION_MM = [300.0, 350.0, 400.0, 500.0, 600.0]


def _tbl(label: str) -> str:
    return "`Column`" if label == "Column" else label


def _new_id() -> str:
    return uuid.uuid4().hex[:16]


# ---------------------------------------------------------------------------
# Low-level insert helpers
# ---------------------------------------------------------------------------
def _create_node(mgr: LadybugManager, label: str, props: Dict) -> None:
    keys = list(props.keys())
    set_clause = ", ".join(f"{k}: ${k}" for k in keys)
    mgr.execute(f"CREATE (n:{_tbl(label)} {{{set_clause}}})", props)


def _create_rel(mgr: LadybugManager, from_lbl, from_id, rel, to_lbl, to_id) -> None:
    mgr.execute(
        f"MATCH (a:{_tbl(from_lbl)}), (b:{_tbl(to_lbl)}) "
        f"WHERE a.id = $fid AND b.id = $tid CREATE (a)-[:{rel}]->(b)",
        {"fid": from_id, "tid": to_id},
    )


# ---------------------------------------------------------------------------
# Synthetic parametric building
# ---------------------------------------------------------------------------
def load_synthetic(
    project_name: str = "Concrete Tower (synthetic)",
    n_storeys: int = 6,
    seed: int = 42,
    reset: bool = True,
    mgr: Optional[LadybugManager] = None,
) -> Dict[str, int]:
    """Generate and load a synthetic multi-storey concrete structural model.

    Returns a dict of element counts. Deterministic for a given seed.
    """
    import random

    rng = random.Random(seed)
    mgr = mgr or get_ladybug_manager()

    if reset:
        _reset(mgr)
    mgr.load_schema()

    counts: Dict[str, int] = {}

    def _bump(label: str, n: int = 1) -> None:
        counts[label] = counts.get(label, 0) + n

    # --- spatial hierarchy ---
    proj_id, site_id, bldg_id = (_new_id() for _ in range(3))
    _create_node(mgr, "Project", {
        "id": proj_id, "name": project_name,
        "description": "Synthetic reinforced-concrete structural model for demo purposes",
        "schema_version": "synthetic-1.0",
    })
    _create_node(mgr, "Site", {"id": site_id, "name": f"{project_name} Site"})
    _create_node(mgr, "Building", {"id": bldg_id, "name": project_name})
    _create_rel(mgr, "Project", proj_id, "HAS_SITE", "Site", site_id)
    _create_rel(mgr, "Site", site_id, "HAS_BUILDING", "Building", bldg_id)

    # --- shared Material nodes (created once, reused by every element) ---
    materials = {
        "Concrete 25 MPa": {"category": "Concrete", "compressive_strength_mpa": 25.0, "yield_strength_mpa": None},
        "Concrete 30 MPa": {"category": "Concrete", "compressive_strength_mpa": 30.0, "yield_strength_mpa": None},
        "Concrete 35 MPa": {"category": "Concrete", "compressive_strength_mpa": 35.0, "yield_strength_mpa": None},
        "Steel 400W": {"category": "Steel", "compressive_strength_mpa": None, "yield_strength_mpa": 400.0},
    }
    material_ids: Dict[str, str] = {}
    for name, attrs in materials.items():
        mid = _new_id()
        material_ids[name] = mid
        _create_node(mgr, "Material", {
            "id": mid, "name": name,
            "category": attrs["category"],
            "compressive_strength_mpa": attrs["compressive_strength_mpa"],
            "yield_strength_mpa": attrs["yield_strength_mpa"],
        })
    concrete_names = ["Concrete 25 MPa", "Concrete 30 MPa", "Concrete 35 MPa"]

    floor_h = 3.5  # metres

    for lvl in range(1, n_storeys + 1):
        storey_id = _new_id()
        storey_name = f"Level {lvl}"
        elev = round((lvl - 1) * floor_h, 2)
        _create_node(mgr, "Storey", {"id": storey_id, "name": storey_name, "elevation": elev})
        _create_rel(mgr, "Building", bldg_id, "HAS_STOREY", "Storey", storey_id)

        # --- Columns: a regular 4x5 grid ---
        for gx in range(4):
            for gy in range(5):
                cid = _new_id()
                concrete_name = rng.choice(concrete_names)
                section = _COL_SECTION_MM[gy]
                _create_node(mgr, "Column", {
                    "id": cid, "name": f"{storey_name} Column {gx}-{gy}",
                    "tag": f"C{lvl}{gx}{gy}", "predefined_type": "COLUMN",
                    "height_mm": 3500.0,
                    "width_mm": section, "depth_mm": section,
                })
                _create_rel(mgr, "Storey", storey_id, "CONTAINS", "Column", cid)
                _create_rel(mgr, "Column", cid, "MADE_OF", "Material", material_ids[concrete_name])
                _bump("Column")

                # 4 longitudinal bars per column.
                for bar_i in range(4):
                    rid = _new_id()
                    _create_node(mgr, "Rebar", {
                        "id": rid, "name": f"{storey_name} Column {gx}-{gy} bar {bar_i}",
                        "steel_grade": "400W", "nominal_diameter_mm": 25.0,
                        "bar_length_mm": round(rng.uniform(3250.0, 3350.0), 1),
                    })
                    _create_rel(mgr, "Column", cid, "REINFORCED_BY", "Rebar", rid)
                    _bump("Rebar")

        # --- Beams ---
        n_beams = rng.randint(30, 40)
        for _ in range(n_beams):
            length = round(rng.uniform(4000.0, 8000.0), 1)
            bid = _new_id()
            concrete_name = rng.choice(concrete_names)
            _create_node(mgr, "Beam", {
                "id": bid, "name": f"{storey_name} Beam {bid[:6]}",
                "tag": f"B{lvl}-{bid[:4]}", "predefined_type": "BEAM",
                "length_mm": length,
            })
            _create_rel(mgr, "Storey", storey_id, "CONTAINS", "Beam", bid)
            _create_rel(mgr, "Beam", bid, "MADE_OF", "Material", material_ids[concrete_name])
            _bump("Beam")

            for bar_i in range(rng.randint(2, 4)):
                rid = _new_id()
                _create_node(mgr, "Rebar", {
                    "id": rid, "name": f"{storey_name} Beam {bid[:6]} bar {bar_i}",
                    "steel_grade": "400W", "nominal_diameter_mm": 20.0,
                    "bar_length_mm": round(length - 100.0, 1),
                })
                _create_rel(mgr, "Beam", bid, "REINFORCED_BY", "Rebar", rid)
                _bump("Rebar")

        # --- One structural slab per storey ---
        sid = _new_id()
        concrete_name = rng.choice(concrete_names)
        _create_node(mgr, "Slab", {
            "id": sid, "name": f"{storey_name} Slab",
            "tag": f"S{lvl}", "predefined_type": "FLOOR",
            "thickness_mm": 200.0,
        })
        _create_rel(mgr, "Storey", storey_id, "CONTAINS", "Slab", sid)
        _create_rel(mgr, "Slab", sid, "MADE_OF", "Material", material_ids[concrete_name])
        _bump("Slab")

        # --- A few walls (mix of concrete and other) ---
        n_walls = rng.randint(3, 6)
        for w in range(n_walls):
            wid = _new_id()
            is_concrete = rng.random() < 0.6
            wall_material = rng.choice(concrete_names) if is_concrete else "Steel 400W"
            _create_node(mgr, "Wall", {
                "id": wid, "name": f"{storey_name} Wall {w}",
                "tag": f"W{lvl}-{w}", "predefined_type": "SHEAR" if is_concrete else "PARTITIONING",
            })
            _create_rel(mgr, "Storey", storey_id, "CONTAINS", "Wall", wid)
            _create_rel(mgr, "Wall", wid, "MADE_OF", "Material", material_ids[wall_material])
            _bump("Wall")

        # --- Footings only on Level 1 ---
        if lvl == 1:
            for gx in range(4):
                for gy in range(5):
                    fid = _new_id()
                    concrete_name = rng.choice(concrete_names)
                    _create_node(mgr, "Footing", {
                        "id": fid, "name": f"Footing {gx}-{gy}",
                        "tag": f"F{gx}{gy}", "predefined_type": "PAD_FOOTING",
                    })
                    _create_rel(mgr, "Storey", storey_id, "CONTAINS", "Footing", fid)
                    _create_rel(mgr, "Footing", fid, "MADE_OF", "Material", material_ids[concrete_name])
                    _bump("Footing")

                    for bar_i in range(4):
                        rid = _new_id()
                        _create_node(mgr, "Rebar", {
                            "id": rid, "name": f"Footing {gx}-{gy} bar {bar_i}",
                            "steel_grade": "400W", "nominal_diameter_mm": 25.0,
                            "bar_length_mm": 1800.0,
                        })
                        _create_rel(mgr, "Footing", fid, "REINFORCED_BY", "Rebar", rid)
                        _bump("Rebar")

    logger.info("Synthetic load complete: %s", counts)
    return counts


# ---------------------------------------------------------------------------
# Real IFC ingest (optional, requires ifcopenshell)
# ---------------------------------------------------------------------------
# IFC class -> our node label
_IFC_ELEMENT_MAP = {
    "IfcBeam": "Beam",
    "IfcColumn": "Column",
    "IfcSlab": "Slab",
    "IfcWall": "Wall",
    "IfcWallStandardCase": "Wall",
    "IfcFooting": "Footing",
}

_MPA_RE = re.compile(r"(\d+(?:\.\d+)?)\s*MPa", re.IGNORECASE)


def load_ifc(
    ifc_path: str,
    project_name: Optional[str] = None,
    reset: bool = True,
    mgr: Optional[LadybugManager] = None,
) -> Dict[str, int]:
    """Ingest a real IFC model into the same IFC-native schema.

    Best-effort and robust to IFC quirks: per-element work is wrapped in
    try/except so a single malformed element never aborts the whole load.
    """
    try:
        import ifcopenshell  # noqa: F401
        import ifcopenshell.util.element as ifc_element_util
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError(
            "ifcopenshell is required for IFC ingest. Install with:\n"
            "  pip install ifcopenshell\n"
            "Or use the synthetic loader (no dependency)."
        ) from exc

    from pathlib import Path

    model = ifcopenshell.open(ifc_path)
    mgr = mgr or get_ladybug_manager()
    if reset:
        _reset(mgr)
    mgr.load_schema()

    project_name = project_name or Path(ifc_path).stem

    counts: Dict[str, int] = {}

    def _bump(label: str, n: int = 1) -> None:
        counts[label] = counts.get(label, 0) + n

    # --- spatial hierarchy: Project -> Site -> Building -> Storey ---
    ifc_projects = model.by_type("IfcProject")
    proj_id = _new_id()
    if ifc_projects:
        ip = ifc_projects[0]
        proj_id = str(getattr(ip, "GlobalId", None) or proj_id)
        _create_node(mgr, "Project", {
            "id": proj_id, "name": getattr(ip, "Name", None) or project_name,
            "description": f"Imported from {Path(ifc_path).name}",
            "schema_version": model.schema,
        })
    else:
        _create_node(mgr, "Project", {
            "id": proj_id, "name": project_name,
            "description": f"Imported from {Path(ifc_path).name}",
            "schema_version": getattr(model, "schema", None),
        })

    site_ids: Dict[str, str] = {}
    for site in model.by_type("IfcSite"):
        try:
            sid = str(getattr(site, "GlobalId", None) or _new_id())
            site_ids[site.GlobalId] = sid
            _create_node(mgr, "Site", {"id": sid, "name": getattr(site, "Name", None) or "Site"})
        except Exception:
            logger.debug("Skipping malformed IfcSite", exc_info=True)

    building_ids: Dict[str, str] = {}
    for bldg in model.by_type("IfcBuilding"):
        try:
            bid = str(getattr(bldg, "GlobalId", None) or _new_id())
            building_ids[bldg.GlobalId] = bid
            _create_node(mgr, "Building", {"id": bid, "name": getattr(bldg, "Name", None) or "Building"})
        except Exception:
            logger.debug("Skipping malformed IfcBuilding", exc_info=True)

    storey_ids: Dict[str, str] = {}
    for storey in model.by_type("IfcBuildingStorey"):
        try:
            stid = str(getattr(storey, "GlobalId", None) or _new_id())
            storey_ids[storey.GlobalId] = stid
            _create_node(mgr, "Storey", {
                "id": stid, "name": getattr(storey, "Name", None) or "Storey",
                "elevation": getattr(storey, "Elevation", None),
            })
        except Exception:
            logger.debug("Skipping malformed IfcBuildingStorey", exc_info=True)

    # Link spatial hierarchy via IfcRelAggregates (with fallback linking).
    linked_site_to_project = set()
    linked_building_to_site = set()
    linked_storey_to_building = set()
    for rel in model.by_type("IfcRelAggregates"):
        try:
            parent = rel.RelatingObject
            for child in rel.RelatedObjects or []:
                if parent.is_a("IfcProject") and child.is_a("IfcSite"):
                    sid = site_ids.get(child.GlobalId)
                    if sid:
                        _create_rel(mgr, "Project", proj_id, "HAS_SITE", "Site", sid)
                        linked_site_to_project.add(child.GlobalId)
                elif parent.is_a("IfcSite") and child.is_a("IfcBuilding"):
                    psid = site_ids.get(parent.GlobalId)
                    cbid = building_ids.get(child.GlobalId)
                    if psid and cbid:
                        _create_rel(mgr, "Site", psid, "HAS_BUILDING", "Building", cbid)
                        linked_building_to_site.add(child.GlobalId)
                elif parent.is_a("IfcBuilding") and child.is_a("IfcBuildingStorey"):
                    pbid = building_ids.get(parent.GlobalId)
                    cstid = storey_ids.get(child.GlobalId)
                    if pbid and cstid:
                        _create_rel(mgr, "Building", pbid, "HAS_STOREY", "Storey", cstid)
                        linked_storey_to_building.add(child.GlobalId)
        except Exception:
            logger.debug("Skipping malformed IfcRelAggregates", exc_info=True)

    # Fallback linking so the hierarchy stays connected even if aggregation
    # info is missing/partial.
    first_site_id = next(iter(site_ids.values()), None)
    for gid, sid in site_ids.items():
        if gid not in linked_site_to_project:
            _create_rel(mgr, "Project", proj_id, "HAS_SITE", "Site", sid)
    first_building_id = next(iter(building_ids.values()), None)
    for gid, bid in building_ids.items():
        if gid not in linked_building_to_site and first_site_id:
            _create_rel(mgr, "Site", first_site_id, "HAS_BUILDING", "Building", bid)
    for gid, stid in storey_ids.items():
        if gid not in linked_storey_to_building and first_building_id:
            _create_rel(mgr, "Building", first_building_id, "HAS_STOREY", "Storey", stid)

    # Some real-world models (e.g. flat exports) have NO IfcBuilding and/or NO
    # IfcBuildingStorey at all — every element is contained directly in the
    # IfcSite. Synthesize a single fallback Building/Storey in that case so
    # elements still land in the spatial hierarchy instead of being orphaned.
    fallback_storey_id = None
    if not storey_ids:
        if not building_ids:
            fallback_building_id = _new_id()
            _create_node(mgr, "Building", {"id": fallback_building_id, "name": "Building"})
            if first_site_id:
                _create_rel(mgr, "Site", first_site_id, "HAS_BUILDING", "Building", fallback_building_id)
            first_building_id = fallback_building_id
        fallback_storey_id = _new_id()
        _create_node(mgr, "Storey", {"id": fallback_storey_id, "name": "Level 1", "elevation": 0.0})
        if first_building_id:
            _create_rel(mgr, "Building", first_building_id, "HAS_STOREY", "Storey", fallback_storey_id)

    # --- Materials (keyed by name so identical materials share one node) ---
    material_ids: Dict[str, str] = {}

    def _get_or_create_material(name: str) -> str:
        if name in material_ids:
            return material_ids[name]
        mid = _new_id()
        lower = name.lower()
        if "concrete" in lower:
            category = "Concrete"
        elif "steel" in lower or "metal" in lower:
            category = "Steel"
        else:
            category = "Other"
        strength_match = _MPA_RE.search(name)
        strength = float(strength_match.group(1)) if strength_match else None
        compressive_strength_mpa = strength if category == "Concrete" else None
        yield_strength_mpa = strength if category == "Steel" else None
        _create_node(mgr, "Material", {
            "id": mid, "name": name, "category": category,
            "compressive_strength_mpa": compressive_strength_mpa,
            "yield_strength_mpa": yield_strength_mpa,
        })
        material_ids[name] = mid
        _bump("Material")
        return mid

    def _resolve_material_name(el) -> Optional[str]:
        try:
            mat = ifc_element_util.get_material(el)
        except Exception:
            return None
        if mat is None:
            return None
        try:
            if mat.is_a("IfcMaterial"):
                return mat.Name
            if mat.is_a("IfcMaterialList"):
                names = [m.Name for m in getattr(mat, "Materials", []) or [] if m and m.Name]
                return ", ".join(names) if names else None
            if mat.is_a("IfcMaterialLayerSetUsage"):
                mat = mat.ForLayerSet
            if mat.is_a("IfcMaterialLayerSet"):
                layers = getattr(mat, "MaterialLayers", []) or []
                names = [l.Material.Name for l in layers if l.Material and l.Material.Name]
                return ", ".join(names) if names else (mat.LayerSetName or None)
            if mat.is_a("IfcMaterialProfileSetUsage"):
                mat = mat.ForProfileSet
            if mat.is_a("IfcMaterialProfileSet"):
                profiles = getattr(mat, "MaterialProfiles", []) or []
                names = [p.Material.Name for p in profiles if p.Material and p.Material.Name]
                return ", ".join(names) if names else (mat.Name or None)
            if mat.is_a("IfcMaterialConstituentSet"):
                constituents = getattr(mat, "MaterialConstituents", []) or []
                names = [c.Material.Name for c in constituents if c.Material and c.Material.Name]
                return ", ".join(names) if names else None
            return getattr(mat, "Name", None)
        except Exception:
            logger.debug("Could not resolve material name for %s", el, exc_info=True)
            return None

    # --- Structural elements ---
    element_storey: Dict[str, str] = {}  # GlobalId -> our node id, for rebar host lookup
    element_label: Dict[str, str] = {}

    for ifc_class, label in _IFC_ELEMENT_MAP.items():
        for el in model.by_type(ifc_class):
            try:
                gid = str(getattr(el, "GlobalId", None) or _new_id())
                props = {
                    "id": gid,
                    "name": getattr(el, "Name", None),
                    "tag": getattr(el, "Tag", None),
                    "predefined_type": getattr(el, "PredefinedType", None),
                }
                _create_node(mgr, label, props)
                _bump(label)
                element_storey[gid] = gid
                element_label[gid] = label

                # Containment -> Storey.
                try:
                    container = ifc_element_util.get_container(el)
                except Exception:
                    container = None
                stid = None
                if container is not None and container.is_a("IfcBuildingStorey"):
                    stid = storey_ids.get(container.GlobalId)
                if stid is None:
                    try:
                        for rel in getattr(el, "ContainedInStructure", []) or []:
                            struct = rel.RelatingStructure
                            if struct is not None and struct.is_a("IfcBuildingStorey"):
                                stid = storey_ids.get(struct.GlobalId)
                                if stid:
                                    break
                    except Exception:
                        pass
                # No IfcBuildingStorey found anywhere in the model (e.g. a flat
                # export where elements sit directly under IfcSite) — use the
                # synthesized fallback Storey so the element stays connected.
                if stid is None and fallback_storey_id is not None:
                    stid = fallback_storey_id
                if stid:
                    _create_rel(mgr, "Storey", stid, "CONTAINS", label, gid)

                # Material -> MADE_OF.
                try:
                    mat_name = _resolve_material_name(el)
                    if mat_name:
                        mid = _get_or_create_material(mat_name)
                        _create_rel(mgr, label, gid, "MADE_OF", "Material", mid)
                except Exception:
                    logger.debug("Could not attach material for %s", gid, exc_info=True)
            except Exception:
                logger.warning("Skipping malformed %s", ifc_class, exc_info=True)
                continue

    # --- Rebar ---
    unlinked_rebar = 0
    for bar in model.by_type("IfcReinforcingBar"):
        try:
            gid = str(getattr(bar, "GlobalId", None) or _new_id())
            steel_grade = None
            nominal_diameter_mm = None
            try:
                psets = ifc_element_util.get_psets(bar)
                for pset in psets.values():
                    for key, val in pset.items():
                        klower = key.lower()
                        if steel_grade is None and ("grade" in klower or "steel" in klower) and isinstance(val, str):
                            steel_grade = val
                        if nominal_diameter_mm is None and "diameter" in klower and isinstance(val, (int, float)):
                            nominal_diameter_mm = float(val)
            except Exception:
                pass
            bar_length_mm = getattr(bar, "NominalLength", None)
            _create_node(mgr, "Rebar", {
                "id": gid, "name": getattr(bar, "Name", None),
                "steel_grade": steel_grade,
                "nominal_diameter_mm": nominal_diameter_mm,
                "bar_length_mm": float(bar_length_mm) if bar_length_mm is not None else None,
            })
            _bump("Rebar")

            host_gid = _find_rebar_host(bar, element_label)
            if host_gid:
                host_label = element_label[host_gid]
                _create_rel(mgr, host_label, host_gid, "REINFORCED_BY", "Rebar", gid)
            else:
                unlinked_rebar += 1
        except Exception:
            logger.warning("Skipping malformed IfcReinforcingBar", exc_info=True)
            continue

    if unlinked_rebar:
        logger.info(
            "%d Rebar node(s) created without a REINFORCED_BY edge "
            "(no discoverable structural host in this model).",
            unlinked_rebar,
        )

    logger.info("IFC load complete (%s): %s", project_name, counts)
    return counts


def _find_rebar_host(bar, element_label: Dict[str, str]) -> Optional[str]:
    """Best-effort walk of Decomposes/Nests to find a structural host member.

    Handles the common case where the bar nests/decomposes directly into a
    structural member, and the case where it decomposes into an
    IfcElementAssembly whose own decomposition/host is the structural member.
    """
    _STRUCTURAL_CLASSES = ("IfcBeam", "IfcColumn", "IfcFooting", "IfcSlab",
                           "IfcWall", "IfcWallStandardCase")

    def _candidates(entity):
        cands = []
        for rel in getattr(entity, "Decomposes", []) or []:
            obj = getattr(rel, "RelatingObject", None)
            if obj is not None:
                cands.append(obj)
        for rel in getattr(entity, "Nests", []) or []:
            obj = getattr(rel, "RelatingObject", None)
            if obj is not None:
                cands.append(obj)
        try:
            for rel in getattr(entity, "ContainedInStructure", []) or []:
                struct = getattr(rel, "RelatingStructure", None)
                if struct is not None:
                    cands.append(struct)
        except Exception:
            pass
        return cands

    seen = set()
    queue = _candidates(bar)
    while queue:
        cand = queue.pop(0)
        gid = getattr(cand, "GlobalId", None)
        if gid is None or gid in seen:
            continue
        seen.add(gid)
        if cand.is_a() in _STRUCTURAL_CLASSES and gid in element_label:
            return str(gid)
        if cand.is_a("IfcElementAssembly"):
            queue.extend(_candidates(cand))
    return None


# ---------------------------------------------------------------------------
def _reset(mgr: LadybugManager) -> None:
    """Drop ALL existing tables so a load starts clean.

    This discovers tables dynamically via ``CALL show_tables()`` rather than
    only dropping the current schema's known labels/rels — that way a stale
    database left over from a previous (e.g. old Speckle-shaped) schema is
    fully cleared before the new schema's CREATE TABLE statements run.
    Relationship tables are dropped before node tables since a node table
    cannot be dropped while a rel table still references it. On a fresh
    database there are no tables at all, so this is a no-op.
    """
    db_log = logging.getLogger("LADYBUG_DB")
    prev = db_log.level
    db_log.setLevel(logging.CRITICAL)
    try:
        res = mgr.execute("CALL show_tables() RETURN *")
        rows = res.get("rows", []) if res.get("success") else []
        if not rows:
            return
        columns = res.get("columns", [])
        try:
            name_idx = columns.index("name")
            type_idx = columns.index("type")
        except ValueError:
            # Fallback to the historically stable column order (id, name, type, ...).
            name_idx, type_idx = 1, 2

        rel_names = [r[name_idx] for r in rows if r[type_idx] == "REL"]
        node_names = [r[name_idx] for r in rows if r[type_idx] == "NODE"]

        for rel in rel_names:
            mgr.execute(f"DROP TABLE {_tbl(rel)}")
        for label in node_names:
            mgr.execute(f"DROP TABLE {_tbl(label)}")
    finally:
        db_log.setLevel(prev)
