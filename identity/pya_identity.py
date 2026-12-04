"""Proposed vNext catalog identity rules (draft for research #40; not adopted).

Standard library only. This module defines:

* the frozen v1 ``id`` pattern, copied verbatim for comparison (v1 is not changed);
* the proposed canonical grammar, a strict subset of the v1 pattern;
* the ``<id>@<version>`` reference syntax, which keeps versions out of ``id``;
* the adoption rules that turn a legacy value into a canonical ``(id, version)``
  and back again. A rule either maps a value losslessly or raises ``Unmappable``.
  No rule infers equivalence from spelling, titles or external identifiers.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# contracts/v1/schemas/common.schema.json#/$defs/id, frozen.
V1_ID_PATTERN = r'^[a-z][a-z0-9._:-]{2,119}$'
V1_ID = re.compile(V1_ID_PATTERN)

# One segment: lowercase alphanumerics, single '_' or '-' between runs.
SEGMENT = r'[a-z0-9]+(?:[_-][a-z0-9]+)*'
# Namespace: first segment, must start with a letter.
NAMESPACE = r'[a-z][a-z0-9]*(?:[_-][a-z0-9]+)*'
# Canonical id: namespace plus one or more dot-separated segments, 3-120 chars.
# PYA_ID_BODY is the length-free form used verbatim by schema.sql.
PYA_ID_BODY = rf'^{NAMESPACE}(?:\.{SEGMENT})+$'
PYA_ID_PATTERN = rf'^(?=.{{3,120}}$){NAMESPACE}(?:\.{SEGMENT})+$'
PYA_ID = re.compile(PYA_ID_PATTERN)
# A legacy slug that may become the local part of a canonical id.
LOCAL_PART = re.compile(rf'^{SEGMENT}(?:\.{SEGMENT})*$')
# Version labels are copied exactly; they only need to be non-empty, printable
# and free of whitespace. They are never lowercased or re-spelled.
VERSION = re.compile(r'^[\x21-\x7e]{1,128}$')

# Proposed namespace registry: namespace -> owning repository and entity class.
# Namespaces are exclusive, so ids minted by different repositories cannot collide.
NAMESPACES = {
    'cat': ('research', 'v1 CatalogItem and proposed catalog kinds: cat.<kind>.<slug>'),
    'dataset': ('datasets', 'dataset record'),
    'benchmark': ('datasets', 'benchmark record'),
    'paper': ('papers', 'scholarly work and its revisions'),
    'manifestation': ('papers', 'scholarly manifestation'),
    'app': ('applications', 'application product'),
    'offering': ('applications', 'application offering'),
    'release': ('applications', 'application release'),
    'vendor': ('applications', 'application vendor'),
    'integration': ('applications', 'application integration'),
    'family': ('applications', 'application family'),
    'price': ('applications', 'application price record'),
    # Schema-repo registries (#42 draft): org.<slug>, region.<org>.<code>.
    'org': ('schema', 'organization registry entry'),
    'region': ('schema', 'region registry entry, region.<org>.<code>'),
}

# Applications colon prefixes that name entities, mapped to namespaces.
# claim:, source:, observation: and sighting: are record-scoped, not entities.
APPLICATION_PREFIXES = {
    p: p for p in ('app', 'offering', 'release', 'vendor', 'integration', 'family', 'price')
}


class Unmappable(ValueError):
    """The value cannot be adopted by this rule without a reviewed decision."""


@dataclass(frozen=True)
class Canonical:
    id: str
    version: str | None = None

    def ref(self) -> str:
        return format_ref(self.id, self.version)


def is_v1_id(value: str) -> bool:
    return bool(V1_ID.fullmatch(value))


def is_canonical(value: str) -> bool:
    return bool(PYA_ID.fullmatch(value)) and value.split('.', 1)[0] in NAMESPACES


def format_ref(entity_id: str, version: str | None) -> str:
    """Render a v1 ``entity_ref`` as one string. The id never contains '@'."""
    if not is_canonical(entity_id):
        raise ValueError(f'not a canonical id: {entity_id!r}')
    if version is None:
        return entity_id
    if not VERSION.fullmatch(version):
        raise ValueError(f'invalid version label: {version!r}')
    return f'{entity_id}@{version}'


def parse_ref(text: str) -> Canonical:
    """Inverse of ``format_ref``; split at the first '@' (ids cannot contain one)."""
    entity_id, sep, version = text.partition('@')
    if not is_canonical(entity_id):
        raise ValueError(f'not a canonical id: {entity_id!r}')
    if sep and not VERSION.fullmatch(version):
        raise ValueError(f'invalid version label: {version!r}')
    return Canonical(entity_id, version if sep else None)


# --- adoption rules ---------------------------------------------------------
# Each rule: mint(value, kind) -> Canonical, legacy(Canonical, kind) -> value.
# ``kind`` is the record's own declared kind, used only by ``kind_prefix``.

def _identity_mint(value, kind=None):
    if not is_canonical(value):
        raise Unmappable('value is not a canonical id in a registered namespace')
    return Canonical(value)


def _identity_legacy(c, kind=None):
    return c.id


def _cat_kind(kind):
    if not kind or not re.fullmatch(SEGMENT, kind):
        raise Unmappable(f'record kind {kind!r} cannot form a cat.<kind> namespace')
    return kind


def _kind_prefix_mint(value, kind=None):
    k = _cat_kind(kind)
    if not LOCAL_PART.fullmatch(value):
        raise Unmappable('slug is not a valid local part')
    c = Canonical(f'cat.{k}.{value}')
    if not is_canonical(c.id):
        raise Unmappable('cat.<kind>.<slug> exceeds the canonical length or grammar')
    return c


def _kind_prefix_legacy(c, kind=None):
    prefix = f'cat.{_cat_kind(kind)}.'
    if not c.id.startswith(prefix):
        raise Unmappable('canonical id is outside this kind')
    return c.id[len(prefix):]


def _cat_checked_mint(value, kind=None):
    """An existing ``cat.<kind>.<slug>`` id is kept, but its kind must agree."""
    c = _identity_mint(value)
    parts = c.id.split('.')
    if len(parts) < 3:
        raise Unmappable('cat id needs cat.<kind>.<slug>')
    if kind is not None and parts[1] != kind:
        raise Unmappable(f'cat id kind segment {parts[1]!r} differs from record kind {kind!r}')
    return c


def _cat_prepend_mint(value, kind=None):
    """``<kind>.<slug>`` gains the ``cat.`` namespace; the first segment must be the kind."""
    first = value.split('.', 1)[0]
    if kind is None or first != kind:
        raise Unmappable(f'first segment {first!r} is not the record kind {kind!r}')
    return _cat_checked_mint(f'cat.{value}', kind)


def _cat_prepend_legacy(c, kind=None):
    if not c.id.startswith(f'cat.{kind}.'):
        raise Unmappable('canonical id is outside this kind')
    return c.id[len('cat.'):]


def _colon_namespace_mint(value, kind=None):
    prefix, sep, local = value.partition(':')
    if not sep or prefix not in APPLICATION_PREFIXES:
        raise Unmappable(f'prefix {prefix!r} is not an entity namespace')
    if not LOCAL_PART.fullmatch(local):
        raise Unmappable('local part contains characters outside the canonical grammar')
    c = Canonical(f'{APPLICATION_PREFIXES[prefix]}.{local}')
    if not is_canonical(c.id):
        raise Unmappable('mapped id exceeds the canonical length or grammar')
    return c


def _colon_namespace_legacy(c, kind=None):
    ns, _, local = c.id.partition('.')
    reverse = {v: k for k, v in APPLICATION_PREFIXES.items()}
    if ns not in reverse:
        raise Unmappable('namespace has no application prefix')
    return f'{reverse[ns]}:{local}'


def _at_version_mint(value, kind=None):
    entity_id, sep, version = value.partition('@')
    if not sep:
        raise Unmappable('no @version suffix')
    if not is_canonical(entity_id) or not VERSION.fullmatch(version):
        raise Unmappable('id or version label outside the canonical grammar')
    return Canonical(entity_id, version)


def _at_version_legacy(c, kind=None):
    if c.version is None:
        raise Unmappable('no version to render')
    return f'{c.id}@{c.version}'


def _refuse(reason):
    def mint(value, kind=None):
        raise Unmappable(reason)

    def legacy(c, kind=None):
        raise Unmappable(reason)
    return mint, legacy


RULES = {
    'identity': (_identity_mint, _identity_legacy),
    'cat_checked': (_cat_checked_mint, _identity_legacy),
    'kind_prefix': (_kind_prefix_mint, _kind_prefix_legacy),
    'cat_prepend': (_cat_prepend_mint, _cat_prepend_legacy),
    'colon_namespace': (_colon_namespace_mint, _colon_namespace_legacy),
    'at_version': (_at_version_mint, _at_version_legacy),
    'alias_only': _refuse('opaque legacy value: keep as an alias until a reviewed mint decision'),
    'register': _refuse('v1 document or register id: kept verbatim in its own table, not a catalog entity'),
    'scoped': _refuse('record-scoped local id: addressed as <owner id>#<kind>/<local>, not minted'),
    'not_identity': _refuse('tracker key, display name or external locator, not a catalog identity'),
}


def mint(rule: str, value: str, kind: str | None = None) -> Canonical:
    return RULES[rule][0](value, kind)


def legacy(rule: str, canonical: Canonical, kind: str | None = None) -> str:
    return RULES[rule][1](canonical, kind)


def round_trips(rule: str, value: str, kind: str | None = None) -> bool:
    try:
        return legacy(rule, mint(rule, value, kind), kind) == value
    except Unmappable:
        return False


def separator_rewrite(value: str, prefix: str = 'urn:pya:') -> str:
    """Rejected alternative, kept to measure it: replace ':' with '.'."""
    return value[len(prefix):].replace(':', '.') if value.startswith(prefix) else value.replace(':', '.')


def separator_unrewrite(value: str, prefix: str = 'urn:pya:') -> str:
    return prefix + value.replace('.', ':')


# Rules that produce canonical ids; the others classify a value without minting.
MINTING_RULES = frozenset(('identity', 'cat_checked', 'kind_prefix', 'cat_prepend', 'colon_namespace', 'at_version'))
