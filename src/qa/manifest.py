"""Quality Assurance Manifest v1."""

import re
from pathlib import Path

from ..research.package import read_object, run_identity
from ..research.providers import local_parts
from ..research.validation import LOCALES, ResearchError, choice, identifier, items, record, unique
from ..subtitles.manifest import MAX_SCENES, integer

VERSION = 1
MAX_MANIFEST_BYTES = 128 * 1024
COMPONENTS = ("research", "script", "graphics", "audio", "video_manifest", "subtitles", "film")
PURPOSES = ("demonstration", "production")


def validate_manifest(value: object) -> dict:
    data = record(value, "qa_manifest", (
        "schema_version project_id language purpose scope scenes required_components references criteria"
    ))
    integer(data["schema_version"], "schema_version", VERSION, VERSION)
    identifier(data["project_id"], "project_id")
    choice(data["language"], "language", LOCALES)
    choice(data["purpose"], "purpose", PURPOSES)
    choice(data["scope"], "scope", ("partial", "full"))
    scenes = items(data["scenes"], "scenes", 1, MAX_SCENES)
    unique((identifier(scene, "scene") for scene in scenes), "scenes")
    required = items(data["required_components"], "required_components", 1, len(COMPONENTS))
    for component in required:
        choice(component, "required_components", COMPONENTS)
    unique(required, "required_components")
    if data["scope"] == "full" and set(required) != set(COMPONENTS):
        raise ResearchError("full: all QA components must be required")
    references = data["references"]
    if not isinstance(references, dict) or references.keys() - set(COMPONENTS):
        raise ResearchError("references: unsupported QA component")
    for component, reference in references.items():
        if component == "video_manifest":
            local_parts(reference, ".json", component)
        else:
            run_identity(reference)
    criteria = data["criteria"]
    if not isinstance(criteria, dict) or criteria.keys() - {"png_dimensions", "png_sha256"}:
        raise ResearchError("criteria: unsupported QA criterion")
    if "png_dimensions" in criteria:
        dimensions = record(criteria["png_dimensions"], "png_dimensions", "width height")
        for axis in dimensions:
            integer(dimensions[axis], "png_dimensions", 1, 8192)
    if "png_sha256" in criteria:
        digests = criteria["png_sha256"]
        if not isinstance(digests, dict) or len(digests) > MAX_SCENES * 2:
            raise ResearchError("png_sha256: expected a bounded path-to-digest mapping")
        unique(digests, "png_sha256")
        for name, digest in digests.items():
            local_parts(name, ".png", "png_sha256")
            if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
                raise ResearchError("png_sha256: expected lowercase SHA-256")
    return data


def load_manifest(input_root: Path, name: str) -> tuple[dict, str]:
    data, digest = read_object(input_root, name, "qa_manifest", MAX_MANIFEST_BYTES)
    return validate_manifest(data), digest
