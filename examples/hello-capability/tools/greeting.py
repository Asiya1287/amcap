"""Tool implementation for the hello capability."""


def greet(arguments: dict[str, object]) -> dict[str, str]:
    """Return a friendly greeting."""
    name = arguments.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("name must be a non-empty string")
    if len(name) > 80:
        raise ValueError("name must be 80 characters or fewer")
    return {"message": f"Hello, {name.strip()}!"}
