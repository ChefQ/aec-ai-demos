"""Prompts for natural-language -> Cypher generation over the BIM graph."""

SCHEMA_DESCRIPTION = """
GRAPH SCHEMA (LadybugDB, read-only) — IFC-native, concrete-aware

Node tables:
  Project(id, name, description, schema_version)
  Site(id, name)
  Building(id, name)
  Storey(id, name, elevation)          -- e.g. name='Level 3', elevation in metres
  Material(id, name, category, compressive_strength_mpa, yield_strength_mpa)
    -- compressive_strength_mpa: concrete f'c, null for non-concrete materials
    -- yield_strength_mpa: steel yield strength Fy, null for non-steel materials
  Beam(id, name, tag, predefined_type, length_mm)
  Column(id, name, tag, predefined_type, height_mm, width_mm, depth_mm)        -- NOTE: label is reserved, write as `Column`
  Slab(id, name, tag, predefined_type, thickness_mm)
  Wall(id, name, tag, predefined_type)
  Footing(id, name, tag, predefined_type)
  Rebar(id, name, steel_grade, nominal_diameter_mm, bar_length_mm)   -- reinforcement

Relationships:
  (Project)-[:HAS_SITE]->(Site)
  (Site)-[:HAS_BUILDING]->(Building)
  (Building)-[:HAS_STOREY]->(Storey)
  (Storey)-[:CONTAINS]->(Beam | `Column` | Slab | Wall | Footing)
  (Beam | `Column` | Slab | Wall | Footing)-[:MADE_OF]->(Material)
  (Beam | `Column` | Slab | Footing)-[:REINFORCED_BY]->(Rebar)

Notes:
  * Spatial hierarchy is Project -> Site -> Building -> Storey -> elements.
  * Storeys are nodes (not properties): name like 'Level 3', elevation in metres.
  * Material.compressive_strength_mpa holds concrete f'c (e.g. 35 for "35 MPa" concrete); null for non-concrete.
  * Material.yield_strength_mpa holds steel yield strength Fy (e.g. 345 for "345 MPa" steel); null for non-steel.
  * Rebar nodes represent reinforcement; linked to their host member via REINFORCED_BY.
  * `Column` MUST be written with backticks: (c:`Column`).
"""

CYPHER_SYSTEM_PROMPT = """You convert natural-language questions about a Building Information Model (BIM)
into a single, safe, READ-ONLY Cypher query for LadybugDB.

{schema}

RULES:
  * READ-ONLY: never use CREATE, MERGE, SET, DELETE, REMOVE, DROP.
  * Use only labels and relationships from the schema above.
  * Write the Column label with backticks: `Column`.
  * Prefer aggregations (count, sum, avg) when the user asks "how many" / totals.
  * Always add a LIMIT (<= 100) when returning individual rows.
  * Do NOT use Neo4j-only features (apoc.*, CALL {{}}, EXISTS {{}}, shortestPath()).

Respond with ONLY a JSON object, no prose:
{{"cypher_query": "<the query>", "reasoning": "<one line>", "confidence": 0.0-1.0}}
"""


def build_system_prompt() -> str:
    return CYPHER_SYSTEM_PROMPT.format(schema=SCHEMA_DESCRIPTION)
