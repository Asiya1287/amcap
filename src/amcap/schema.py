"""JSON Schema for the first AMCAP package format."""

MANIFEST_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
    "required": ["schema_version", "id", "version", "description", "skills", "tools"],
    "properties": {
        "schema_version": {"const": 1},
        "id": {"type": "string", "pattern": "^[a-z0-9][a-z0-9._-]{2,127}$"},
        "version": {
            "type": "string",
            "pattern": "^(0|[1-9]\\d*)\\.(0|[1-9]\\d*)\\.(0|[1-9]\\d*)(?:-[0-9A-Za-z.-]+)?(?:\\+[0-9A-Za-z.-]+)?$",
        },
        "description": {"type": "string", "minLength": 1, "maxLength": 4000},
        "tags": {"type": "array", "items": {"type": "string", "minLength": 1}, "uniqueItems": True},
        "properties": {"type": "object"},
        "configuration": {"type": "object"},
        "user_requirements": {"type": "array", "items": {"$ref": "#/$defs/input"}},
        "permissions": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "filesystem": {"type": "array", "items": {"type": "string"}},
                "network": {"type": "array", "items": {"type": "string"}},
                "secrets": {"type": "array", "items": {"type": "string"}},
            },
        },
        "dependencies": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "python_packages": {"type": "array", "items": {"type": "string", "minLength": 1}},
                "capabilities": {"type": "array", "items": {"type": "string", "minLength": 1}},
            },
        },
        "skills": {"type": "array", "items": {"$ref": "#/$defs/skill"}},
        "tools": {"type": "array", "items": {"$ref": "#/$defs/tool"}},
        "workflows": {"type": "array", "items": {"$ref": "#/$defs/workflow"}},
        "tests": {"type": "array", "items": {"$ref": "#/$defs/file"}},
    },
    "$defs": {
        "file": {
            "type": "object", "additionalProperties": False,
            "required": ["path"], "properties": {"path": {"type": "string", "minLength": 1}},
        },
        "input": {
            "type": "object", "additionalProperties": False,
            "required": ["name", "description"],
            "properties": {"name": {"type": "string", "minLength": 1}, "description": {"type": "string"}, "required": {"type": "boolean"}},
        },
        "skill": {
            "type": "object", "additionalProperties": False,
            "required": ["name", "path"],
            "properties": {"name": {"type": "string", "minLength": 1}, "description": {"type": "string"}, "path": {"type": "string", "minLength": 1}},
        },
        "tool": {
            "type": "object", "additionalProperties": False,
            "required": ["name", "path", "entrypoint", "input_schema", "output_schema"],
            "properties": {
                "name": {"type": "string", "pattern": "^[a-zA-Z][a-zA-Z0-9_-]{0,63}$"},
                "description": {"type": "string"}, "path": {"type": "string", "minLength": 1},
                "entrypoint": {"type": "string", "pattern": "^[a-zA-Z_][a-zA-Z0-9_]*:[a-zA-Z_][a-zA-Z0-9_]*$"},
                "input_schema": {"type": "object"}, "output_schema": {"type": "object"},
            },
        },
        "workflow": {
            "type": "object", "additionalProperties": False,
            "required": ["name", "steps"],
            "properties": {"name": {"type": "string", "minLength": 1}, "steps": {"type": "array", "minItems": 1, "items": {"type": "string", "minLength": 1}}},
        },
    },
}
