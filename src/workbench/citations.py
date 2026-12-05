"""Read citation snapshots embedded in documents and presentation elements."""
from uuid import UUID


def citation(value):
    if not isinstance(value, dict) or not isinstance(value.get("snapshot"), dict):
        return None
    try:
        UUID(value.get("referenceId", ""))
    except (ValueError, TypeError, AttributeError):
        return None
    snapshot = value["snapshot"]
    if type(snapshot.get("version")) is not int or snapshot["version"] < 1:
        return None
    if any(not isinstance(snapshot.get(key), str) for key in ("title", "authors", "venue", "doi", "url")):
        return None
    if snapshot.get("year") is not None and type(snapshot.get("year")) is not int:
        return None
    return {"referenceId": value["referenceId"], "snapshot": {
        key: snapshot.get(key) for key in ("version", "title", "authors", "year", "venue", "doi", "url")
    }}


def citations(content):
    if not isinstance(content, dict):
        return []
    found = []
    if content.get("type") == "referenceCitation":
        item = citation(content.get("attrs"))
        if item:
            found.append(item)
    for child in content.get("content", []) if isinstance(content.get("content"), list) else []:
        found.extend(citations(child))
    for slide in content.get("slides", []) if isinstance(content.get("slides"), list) else []:
        if not isinstance(slide, dict):
            continue
        for element in slide.get("elements", []) if isinstance(slide.get("elements"), list) else []:
            if not isinstance(element, dict):
                continue
            for value in element.get("reference_citations", []) if isinstance(element.get("reference_citations"), list) else []:
                item = citation(value)
                if item:
                    found.append(item)
    return found


def bibliography(content):
    entries = []
    for item in citations(content):
        if item not in entries:
            entries.append(item)
    return entries
