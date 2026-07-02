// =====================================================================
// BimDB - LadybugDB Schema (IFC-native, concrete-aware)
// =====================================================================
// Purpose: Graph database schema for storing IFC-derived BIM data
// Spatial: Project -> Site -> Building -> Storey -> {Beam, Column, Slab, Wall, Footing}
// Concrete focus: Material (with f'c) and Rebar are first-class nodes.
// =====================================================================

// =====================================================================
// SPATIAL HIERARCHY NODE TABLES
// =====================================================================

CREATE NODE TABLE Project (
    id STRING,
    name STRING,
    description STRING,
    schema_version STRING,
    PRIMARY KEY (id)
);

CREATE NODE TABLE Site (
    id STRING,
    name STRING,
    PRIMARY KEY (id)
);

CREATE NODE TABLE Building (
    id STRING,
    name STRING,
    PRIMARY KEY (id)
);

CREATE NODE TABLE Storey (
    id STRING,
    name STRING,
    elevation DOUBLE,
    PRIMARY KEY (id)
);

// =====================================================================
// MATERIAL & REINFORCEMENT NODE TABLES
// =====================================================================

// Material node table (concrete strength lives here as compressive_strength_mpa)
CREATE NODE TABLE Material (
    id STRING,
    name STRING,
    category STRING,
    compressive_strength_mpa DOUBLE,
    yield_strength_mpa DOUBLE,
    PRIMARY KEY (id)
);

// Rebar node table (reinforcement, linked to structural members via REINFORCED_BY)
CREATE NODE TABLE Rebar (
    id STRING,
    name STRING,
    steel_grade STRING,
    nominal_diameter_mm DOUBLE,
    bar_length_mm DOUBLE,
    PRIMARY KEY (id)
);

// =====================================================================
// STRUCTURAL ELEMENT NODE TABLES
// =====================================================================

CREATE NODE TABLE Beam (
    id STRING,
    name STRING,
    tag STRING,
    predefined_type STRING,
    length_mm DOUBLE,
    PRIMARY KEY (id)
);

// Column node table (Column is a reserved keyword, use backticks)
CREATE NODE TABLE `Column` (
    id STRING,
    name STRING,
    tag STRING,
    predefined_type STRING,
    height_mm DOUBLE,
    width_mm DOUBLE,
    depth_mm DOUBLE,
    PRIMARY KEY (id)
);

CREATE NODE TABLE Slab (
    id STRING,
    name STRING,
    tag STRING,
    predefined_type STRING,
    thickness_mm DOUBLE,
    PRIMARY KEY (id)
);

CREATE NODE TABLE Wall (
    id STRING,
    name STRING,
    tag STRING,
    predefined_type STRING,
    PRIMARY KEY (id)
);

CREATE NODE TABLE Footing (
    id STRING,
    name STRING,
    tag STRING,
    predefined_type STRING,
    PRIMARY KEY (id)
);

// =====================================================================
// RELATIONSHIP TABLES
// =====================================================================
// NOTE: multi-pair REL tables (FROM A TO B, FROM A TO C, ...) are supported
// by LadybugDB (verified against a throwaway DB before writing this file).

CREATE REL TABLE HAS_SITE (
    FROM Project TO Site
);

CREATE REL TABLE HAS_BUILDING (
    FROM Site TO Building
);

CREATE REL TABLE HAS_STOREY (
    FROM Building TO Storey
);

CREATE REL TABLE CONTAINS (
    FROM Storey TO Beam,
    FROM Storey TO `Column`,
    FROM Storey TO Slab,
    FROM Storey TO Wall,
    FROM Storey TO Footing
);

CREATE REL TABLE MADE_OF (
    FROM Beam TO Material,
    FROM `Column` TO Material,
    FROM Slab TO Material,
    FROM Wall TO Material,
    FROM Footing TO Material
);

CREATE REL TABLE REINFORCED_BY (
    FROM Beam TO Rebar,
    FROM `Column` TO Rebar,
    FROM Slab TO Rebar,
    FROM Footing TO Rebar
);

// =====================================================================
// SCHEMA NOTES
// =====================================================================
// 1. Spatial hierarchy: Project -> Site -> Building -> Storey -> elements
// 2. Storeys are first-class nodes (name like 'Level 3', elevation in metres)
// 3. Material is first-class; compressive_strength_mpa holds f'c for concrete
// 4. Rebar is first-class; linked to its host member via REINFORCED_BY
// 5. Column is a reserved keyword, wrapped in backticks everywhere
// 6. IDs are IFC GlobalIds (real ingest) or generated hex ids (synthetic)
// =====================================================================
