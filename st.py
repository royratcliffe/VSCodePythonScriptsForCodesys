import json
import re
from pathlib import Path
from uuid import UUID

STRING_PREFIX = "(string)"
SECTION_PREFIX = "(* --- "
SECTION_SUFFIX = " --- *)"

SECTION_ORDERING = ["Interface", "Implementation"]

DEFAULT_ROOT = "project"
DEFAULT_ST = "st"
ACTION_TYPE_GUID = "(Guid)8ac092e5-3128-4e26-9e7e-11016c6684f2"
TRANSITION_TYPE_GUID = "(Guid)a10c6218-cb94-436f-91c6-e1652575253d"
OBJECT_FOLDER = re.compile(r"(.+)_([0-9a-f]{8})", re.IGNORECASE)


def unwrap_string(value):
    """Strip the CODESYS "(string)" type-tag prefix used on raw string values."""
    if isinstance(value, str) and value.startswith(STRING_PREFIX):
        return value[len(STRING_PREFIX) :]
    return value


def _metadata(data):
    try:
        graph = data["payload"]["meta"]["Graph"]["@Value"]
    except (KeyError, TypeError):
        return {}
    return graph if isinstance(graph, dict) else {}


def _declared_name(metadata):
    name = unwrap_string(metadata.get("Name"))
    return name if isinstance(name, str) and name else None


def _typed_name(data, guid, kind):
    metadata = _metadata(data)
    type_guid = metadata.get("TypeGuid")
    if not isinstance(type_guid, str) or type_guid.casefold() != guid.casefold():
        return None
    name = _declared_name(metadata)
    if name is None:
        raise ValueError(f"{kind} object has no name")
    return name


def action_name(data):
    return _typed_name(data, ACTION_TYPE_GUID, "action")


def transition_name(data):
    return _typed_name(data, TRANSITION_TYPE_GUID, "transition")


def _code_parent(directory, guid):
    """Read an owning code object, not a project or structured-view folder."""
    if not isinstance(guid, str) or not guid.startswith("(Guid)"):
        return None
    try:
        parent_id = UUID(guid.removeprefix("(Guid)"))
    except ValueError as error:
        raise ValueError(f"{directory}: invalid ParentGuid {guid!r}") from error
    parent = directory / f"{parent_id.hex}.object"
    try:
        data = json.loads(parent.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return None
    except json.JSONDecodeError as error:
        raise ValueError(f"{parent}: {error}") from error
    graph = data.get("payload", {}).get("object", {}).get("Graph", {}).get("@Value")
    if isinstance(graph, dict) and ("Interface" in graph or "Implementation" in graph):
        return data, parent
    return None


def _folder_name(part):
    match = OBJECT_FOLDER.fullmatch(part)
    return match[1] if match and match[1] not in (".", "..") else part


def object_name(data, path, root):
    """Return the relative source path stem, qualifying code members with dots."""
    directory = path.parent
    folder = OBJECT_FOLDER.fullmatch(directory.name) if directory != root else None
    if folder and not path.stem.casefold().startswith(folder[2].casefold()):
        folder = None
    metadata = _metadata(data)
    name = _declared_name(metadata) or (folder[1] if folder else path.stem)
    if any(character in name for character in "\\/:") or name in (".", ".."):
        raise ValueError(f"{path}: invalid object name {name!r}")

    if folder:
        directory = directory.parent
        # Structured-view folders can differ from ParentGuid, so only qualify
        # when the actual code owner is in the adjacent directory.
        parent = _code_parent(directory, metadata.get("ParentGuid"))
        if parent is not None:
            parent_data, parent_path = parent
            owner = object_name(parent_data, parent_path, root)
            return owner.with_name(f"{owner.name}.{name}")

    folders = map(_folder_name, directory.relative_to(root).parts)
    return Path(*folders, name)
