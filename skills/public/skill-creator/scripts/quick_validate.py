#!/usr/bin/env python3
"""
Quick validation script for skills - minimal version
"""

import re
import sys
from pathlib import Path

import yaml

# Skill layout whitelist. Mirrors the gateway write whitelist
# (deerflow.skills.storage.skill_storage.SkillStorage._ALLOWED_ROOT_FILES and
# _ALLOWED_SUPPORT_SUBDIRS) so a skill that passes here can also be saved and
# published through the management page. Keep the two lists equal.
LAYOUT_ROOT_FILES = {'SKILL.md', 'README.md', 'AGENTS.md'}
LAYOUT_TOP_DIRS = {'assets', 'references', 'scripts', 'skills', 'templates'}
_LAYOUT_ROOT_FILE_KEYS = {name.casefold() for name in LAYOUT_ROOT_FILES}

# Mirrors deerflow.skills.parser.MAX_CONNECTOR_CAPABILITY_LENGTH /
# MAX_CONNECTOR_PURPOSE_LENGTH: the values are rendered into the prompt XML.
MAX_CONNECTOR_CAPABILITY_LENGTH = 64
MAX_CONNECTOR_PURPOSE_LENGTH = 512

# The leading frontmatter block, mirroring
# deerflow.skills.parser.SKILL_FRONTMATTER_RE (CRLF tolerant).
FRONTMATTER_RE = re.compile(r'^---\s*\r?\n(.*?)\r?\n---\s*(?:\r?\n|$)', re.DOTALL)


def _read_frontmatter(path):
    """Return the frontmatter mapping of *path*, or None when there is none.

    Mirrors deerflow.skills.parser.parse_skill_frontmatter closely enough for
    the checks this script performs; an unparsable file is treated as having no
    frontmatter, exactly like the platform parser.
    """
    try:
        content = path.read_text(encoding='utf-8')
    except OSError:
        return None
    match = FRONTMATTER_RE.match(content)
    if not match:
        return None
    try:
        data = yaml.safe_load(match.group(1))
    except yaml.YAMLError:
        return None
    return data if isinstance(data, dict) else None


def _is_registered_sub_skill(sub_dir, parent_name):
    """Whether *sub_dir* is a sub-skill that declares its own identity.

    Mirrors deerflow.skills.storage.skill_storage.SkillStorage.
    _is_registered_sub_skill: the directory must ship an entry file
    (``SKILL.md`` or ``README.md``) whose frontmatter ``name`` differs from
    the parent skill's.
    """
    for entry_name in ('SKILL.md', 'README.md'):
        entry = sub_dir / entry_name
        if not entry.is_file():
            continue
        metadata = _read_frontmatter(entry)
        if not metadata:
            continue
        declared = metadata.get('name')
        if isinstance(declared, str) and declared.strip() and declared.strip().casefold() != parent_name.casefold():
            return True
    return False


def _validate_allowed_tools(raw):
    """Check the ``allowed-tools`` frontmatter field.

    Mirrors deerflow.skills.parser.parse_allowed_tools.
    """
    if raw is None:
        return None
    if not isinstance(raw, list):
        return "allowed-tools must be a list of strings"
    for item in raw:
        if not isinstance(item, str):
            return "allowed-tools must contain only strings"
        if not item.strip():
            return "allowed-tools cannot contain empty tool names"
    return None


def _validate_connector_requirements(raw):
    """Check the ``requires.connectors`` frontmatter field.

    Mirrors deerflow.skills.parser.parse_connector_requirements and
    check_connector_requirement_text: ``capability`` / ``purpose`` are copied
    into the prompt XML, so angle brackets, control characters and oversized
    values are refused.
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        return "requires must be a mapping"
    connectors = raw.get('connectors')
    if connectors is None:
        return None
    if not isinstance(connectors, list):
        return "requires.connectors must be a list"
    for item in connectors:
        if not isinstance(item, dict):
            return "requires.connectors entries must be mappings"
        capability = item.get('capability')
        if not isinstance(capability, str) or not capability.strip():
            return "requires.connectors entries must include a non-empty capability"
        purpose = item.get('purpose')
        purpose = str(purpose).strip() if purpose is not None else ''
        checked = [('capability', capability.strip(), MAX_CONNECTOR_CAPABILITY_LENGTH)]
        if purpose:
            checked.append(('purpose', purpose, MAX_CONNECTOR_PURPOSE_LENGTH))
        for field, value, limit in checked:
            if '<' in value or '>' in value:
                return f"requires.connectors {field} cannot contain angle brackets (< or >)"
            if any(ord(char) < 32 and char not in '\n\t' for char in value):
                return f"requires.connectors {field} cannot contain control characters"
            if len(value) > limit:
                return (
                    f"requires.connectors {field} is too long ({len(value)} characters). "
                    f"Maximum is {limit} characters."
                )
    return None


def validate_skill_layout(skill_path):
    """Check the directory layout the store enforces when a file is written.

    Anything outside the whitelist makes the gateway reject a single write with
    a 400, which leaves the skill uneditable from the management page. Entries
    that are hidden (leading dot) are ignored: the platform keeps its own
    metadata next to the skill (``.security-scan.json``) and the listing API
    hides dot entries, so they are neither authored nor writable here.

    Returns (valid, message) and names every offending file so the caller can
    move it under ``scripts/`` or delete it.
    """
    skill_path = Path(skill_path)
    problems = []

    parent_name = skill_path.name
    parent_metadata = _read_frontmatter(skill_path / 'SKILL.md')
    if parent_metadata:
        declared = parent_metadata.get('name')
        if isinstance(declared, str) and declared.strip():
            parent_name = declared.strip()

    for entry in sorted(skill_path.iterdir(), key=lambda path: path.name):
        name = entry.name
        if name.startswith('.'):
            continue
        if entry.is_dir():
            if name not in LAYOUT_TOP_DIRS:
                problems.append(
                    f"'{name}/' is not an allowed top-level directory "
                    f"(allowed: {', '.join(sorted(d + '/' for d in LAYOUT_TOP_DIRS))})"
                )
            elif name == 'skills':
                # Writes below ``skills/`` are only accepted for a registered
                # sub-skill: the directory must ship a SKILL.md / README.md
                # whose frontmatter name differs from the parent skill's.
                # Anything else is rejected with a 400 on every write.
                for sub_dir in sorted(entry.iterdir(), key=lambda path: path.name):
                    if sub_dir.name.startswith('.') or not sub_dir.is_dir():
                        continue
                    if not _is_registered_sub_skill(sub_dir, parent_name):
                        problems.append(
                            f"'skills/{sub_dir.name}/' is not a registered sub-skill: it needs a "
                            "SKILL.md or README.md whose frontmatter 'name' differs from the "
                            f"parent skill '{parent_name}'"
                        )
        elif name.casefold() not in _LAYOUT_ROOT_FILE_KEYS:
            problems.append(
                f"'{name}' is not allowed at the skill root "
                f"(allowed: {', '.join(sorted(LAYOUT_ROOT_FILES))})"
            )

    if not problems:
        return True, ""

    details = "\n".join(f"  - {problem}" for problem in problems)
    return False, (
        "Skill layout is invalid:\n"
        f"{details}\n"
        "Move helper code under 'scripts/' (docs to 'references/', templates to "
        "'templates/', output assets to 'assets/'), and delete probe, verification "
        "or scratch scripts, logs and exported artifacts that were only needed "
        "while building the skill - do not leave them next to SKILL.md. "
        "A directory under 'skills/' is only writable when it is a registered "
        "sub-skill with its own SKILL.md or README.md."
    )


def validate_skill(skill_path):
    """Basic validation of a skill"""
    skill_path = Path(skill_path)

    # Check SKILL.md exists
    skill_md = skill_path / 'SKILL.md'
    if not skill_md.exists():
        return False, "SKILL.md not found"

    # Read and validate frontmatter
    content = skill_md.read_text(encoding='utf-8')
    if not content.startswith('---'):
        return False, "No YAML frontmatter found"

    # Extract frontmatter. The pattern mirrors
    # deerflow.skills.parser.parse_skill_frontmatter so a Windows-saved file
    # (CRLF) is not reported as broken.
    match = re.match(r'^---\s*\r?\n(.*?)\r?\n---\s*(?:\r?\n|$)', content, re.DOTALL)
    if not match:
        return False, "Invalid frontmatter format"

    frontmatter_text = match.group(1)

    # Parse YAML frontmatter
    try:
        frontmatter = yaml.safe_load(frontmatter_text)
        if not isinstance(frontmatter, dict):
            return False, "Frontmatter must be a YAML dictionary"
    except yaml.YAMLError as e:
        return False, f"Invalid YAML in frontmatter: {e}"

    # Define allowed properties
    # Mirrors deerflow.skills.validation.ALLOWED_FRONTMATTER_PROPERTIES so this
    # script never rejects a body the platform would accept (and vice versa).
    ALLOWED_PROPERTIES = {
        'name', 'description', 'display_name', 'description_zh', 'license',
        'allowed-tools', 'requires', 'metadata', 'compatibility', 'version',
        'author',
    }

    # Check for unexpected properties (excluding nested keys under metadata)
    unexpected_keys = set(frontmatter.keys()) - ALLOWED_PROPERTIES
    if unexpected_keys:
        return False, (
            f"Unexpected key(s) in SKILL.md frontmatter: {', '.join(sorted(unexpected_keys))}. "
            f"Allowed properties are: {', '.join(sorted(ALLOWED_PROPERTIES))}"
        )

    # Check required fields
    if 'name' not in frontmatter:
        return False, "Missing 'name' in frontmatter"
    if 'description' not in frontmatter:
        return False, "Missing 'description' in frontmatter"

    # Extract name for validation
    name = frontmatter.get('name', '')
    if not isinstance(name, str):
        return False, f"Name must be a string, got {type(name).__name__}"
    name = name.strip()
    if name:
        # Check naming convention (kebab-case: lowercase with hyphens)
        if not re.match(r'^[a-z0-9-]+$', name):
            return False, f"Name '{name}' should be kebab-case (lowercase letters, digits, and hyphens only)"
        if name.startswith('-') or name.endswith('-') or '--' in name:
            return False, f"Name '{name}' cannot start/end with hyphen or contain consecutive hyphens"
        # Check name length (max 64 characters per spec)
        if len(name) > 64:
            return False, f"Name is too long ({len(name)} characters). Maximum is 64 characters."

    # Extract and validate description
    description = frontmatter.get('description', '')
    if not isinstance(description, str):
        return False, f"Description must be a string, got {type(description).__name__}"
    description = description.strip()
    if description:
        # Check for angle brackets
        if '<' in description or '>' in description:
            return False, "Description cannot contain angle brackets (< or >)"
        # Check description length (max 1024 characters per spec)
        if len(description) > 1024:
            return False, f"Description is too long ({len(description)} characters). Maximum is 1024 characters."

    # Validate compatibility field if present (optional)
    compatibility = frontmatter.get('compatibility', '')
    if compatibility:
        if not isinstance(compatibility, str):
            return False, f"Compatibility must be a string, got {type(compatibility).__name__}"
        if len(compatibility) > 500:
            return False, f"Compatibility is too long ({len(compatibility)} characters). Maximum is 500 characters."

    # Check the optional tool and connector metadata against the platform rules.
    # The gateway validates both on save, so a body that passes here is also
    # accepted by the storage layer.
    allowed_tools_error = _validate_allowed_tools(frontmatter.get('allowed-tools'))
    if allowed_tools_error:
        return False, allowed_tools_error

    connector_error = _validate_connector_requirements(frontmatter.get('requires'))
    if connector_error:
        return False, connector_error

    # The directory name and the frontmatter name should agree: the loader
    # registers a skill under its frontmatter name, while the storage layer,
    # the skill_manage tool and the management page address it by directory
    # name. A mismatch therefore leaves the skill readable but not rewritable.
    # The public skill vercel-deploy-claimable ships this way (name:
    # vercel-deploy) and still loads, so this is a warning rather than a
    # validation failure.
    if name and skill_path.name != name:
        print(
            f"WARNING: name '{name}' does not match the directory name '{skill_path.name}'. "
            "The skill is loaded under its frontmatter name but edited through its directory name, "
            "so keep the two equal: rename the directory to "
            f"'{name}' or set the frontmatter name to '{skill_path.name}'.",
            file=sys.stderr,
        )

    layout_valid, layout_message = validate_skill_layout(skill_path)
    if not layout_valid:
        return False, layout_message

    return True, "Skill is valid!"

if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python quick_validate.py <skill_directory>")
        sys.exit(1)
    
    valid, message = validate_skill(sys.argv[1])
    print(message)
    sys.exit(0 if valid else 1)
