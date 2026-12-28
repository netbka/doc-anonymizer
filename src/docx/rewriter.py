"""Applies detected entities to the OOXML tree, in place."""

from __future__ import annotations

from dataclasses import dataclass

from lxml import etree

from src.anonymization.entity_resolver import resolve
from src.docx import channels
from src.docx.reader import SAFE_PARSER, W, DocxPackage
from src.docx.text_map import (
    FLD_INSTR_ATTR,
    ParagraphTextMap,
    build_part_maps,
    iter_alt_text_attributes,
    iter_label_attributes,
    iter_field_instruction_attributes,
    iter_instruction_nodes,
)
from src.domain.entities import DetectedEntity, Replacement
from src.domain.replacement import PlaceholderMap, anonymize_plain_text

# Attribute values that carry identities rather than layout information.
IDENTITY_ATTRIBUTES = (W + "author", W + "initials", W + "lastModifiedBy")

REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"
RELATIONSHIP = REL_NS + "Relationship"


@dataclass(slots=True)
class RewriteStats:
    replacements: int = 0
    entity_types: set[str] | None = None

    def __post_init__(self) -> None:
        if self.entity_types is None:
            self.entity_types = set()


class PartRewriter:
    """Detect -> resolve -> allocate placeholders -> mutate run text nodes."""

    def __init__(
        self,
        detect,
        placeholders: PlaceholderMap,
        detect_target=None,
        clear_alt_text: bool = False,
    ) -> None:
        self._detect = detect
        # Alt text / titles / tooltips are removed outright (instead of being
        # anonymised in place) when True - see SANITIZE_METADATA.
        self._clear_alt_text = clear_alt_text
        self._placeholders = placeholders
        # Narrow, pattern-only detection for machine-readable strings.
        self._detect_target = detect_target if detect_target is not None else detect
        # Bookmark rename map (old name -> identifier-safe new name), shared by
        # the bookmark itself, hyperlink anchors and field-code references.
        self._bookmark_map: dict[str, str] = {}
        self._object_counter = 0

    def rewrite_part(self, root: etree._Element) -> RewriteStats:
        stats = RewriteStats()
        for text_map in build_part_maps(root):
            stats_part = self._rewrite_paragraph(text_map)
            stats.replacements += stats_part.replacements
            stats.entity_types |= stats_part.entity_types or set()
        self._rewrite_identity_attributes(root, stats)
        self._rewrite_field_instructions(root, stats)
        self.rewrite_channels(root, stats)
        return stats

    def sweep_residual_literals(self, root: etree._Element) -> RewriteStats:
        """Catch-up pass, run over every part again once *all* parts are known.

        Per-paragraph NER is not guaranteed to catch every repeat of the same
        name or organisation across a long document - a different sentence
        shape, a table cell, a heading in caps, or a mention that only shows
        up in a header/footer processed after the body. Any literal value
        already assigned a placeholder *anywhere* in this job is swept for
        and replaced here with that *same* placeholder; nothing new is
        detected, so this only closes gaps rather than introducing new
        entity types. Callers must run this only after every part has had
        its normal detect-and-rewrite pass, so every literal is known first.
        """
        stats = RewriteStats()
        pattern = self._placeholders.literal_pattern()
        if pattern is None:
            return stats
        for text_map in build_part_maps(root):
            replacements: list[Replacement] = []
            for match in pattern.finditer(text_map.text):
                placeholder = self._placeholders.placeholder_for_literal(match.group(0))
                if placeholder is None:
                    continue
                replacements.append(
                    Replacement(start=match.start(), end=match.end(), value=placeholder)
                )
            if not replacements:
                continue
            applied = text_map.apply(replacements)
            stats.replacements += applied
        # Both representations of field instructions can repeat a known alias.
        def replace_literals(value: str) -> str:
            return pattern.sub(
                lambda m: self._placeholders.placeholder_for_literal(m.group(0)) or m.group(0),
                value,
            )

        for node in iter_instruction_nodes(root):
            value = node.text or ""
            new_value = replace_literals(value)
            if new_value != value:
                node.text = new_value
                stats.replacements += 1
        for element in iter_field_instruction_attributes(root):
            value = element.get(FLD_INSTR_ATTR) or ""
            new_value = replace_literals(value)
            if new_value != value:
                element.set(FLD_INSTR_ATTR, new_value)
                stats.replacements += 1
        return stats

    def rewrite_generic_part(self, root: etree._Element) -> RewriteStats:
        """Structured-only sweep for parts with no OOXML paragraph structure.

        ``docProps/*.xml`` and similar property-bag parts are plain XML, not
        word/document.xml-style paragraphs, so the run-splitting machinery
        does not apply and NER has no natural-language context to work with.
        Only the checksum/format-validated structured recognizers run here -
        the same set the verification pass itself re-checks for these parts
        - so a stray phone/email/ID left in a custom document property is
        still caught rather than only detected too late, at verification.
        """
        stats = RewriteStats()
        self.rewrite_channels(root, stats)
        for element in root.iter():
            if not isinstance(element.tag, str):
                continue
            for attr in ("text", "tail"):
                value = getattr(element, attr)
                if not value or not value.strip():
                    continue
                entities = resolve(self._detect_target(value))
                if not entities:
                    continue
                for entity in entities:
                    entity.with_text(value)
                setattr(
                    element, attr, anonymize_plain_text(value, entities, self._placeholders)
                )
                stats.replacements += len(entities)
                stats.entity_types = (stats.entity_types or set()) | {
                    e.entity_type for e in entities
                }
        return stats

    def rewrite_relationship_targets(self, package: DocxPackage) -> RewriteStats:
        """Scrub external hyperlink targets (``mailto:`` addresses, URLs).

        The visible link text lives in ``w:t`` and is anonymised with the rest of
        the paragraph, but the address itself sits in a ``Target`` attribute of a
        ``.rels`` part, where no ``w:t`` pass can reach it.
        """
        stats = RewriteStats()
        for name in [n for n in package.parts if n.lower().endswith(".rels")]:
            try:
                root = etree.fromstring(package.parts[name], parser=SAFE_PARSER)
            except etree.XMLSyntaxError:  # pragma: no cover - malformed rels
                continue
            changed = False
            for element in root.iter(RELATIONSHIP):
                if (element.get("TargetMode") or "") != "External":
                    continue
                target = element.get("Target") or ""
                entities = resolve(self._detect_target(target))
                if not entities:
                    continue
                for entity in entities:
                    entity.with_text(target)
                element.set(
                    "Target", anonymize_plain_text(target, entities, self._placeholders)
                )
                stats.replacements += len(entities)
                stats.entity_types = (stats.entity_types or set()) | {
                    e.entity_type for e in entities
                }
                changed = True
            if changed:
                package.replace_xml(name, root)
        return stats

    def _rewrite_field_instructions(self, root: etree._Element, stats: RewriteStats) -> None:
        """``w:instrText`` field codes, e.g. ``HYPERLINK "mailto:..."``."""
        for node in iter_instruction_nodes(root):
            value = channels.replace_names_in_instruction(node.text or "", self._bookmark_map)
            node.text = value
            entities = channels.without_auto_bookmark_entities(
                value, resolve(self._detect_target(value))
            )
            if not entities:
                continue
            for entity in entities:
                entity.with_text(value)
            node.text = anonymize_plain_text(value, entities, self._placeholders)
            stats.replacements += len(entities)
            stats.entity_types = (stats.entity_types or set()) | {
                e.entity_type for e in entities
            }
        # ``w:fldSimple w:instr="..."`` is the same field code kept in an attribute.
        for element in iter_field_instruction_attributes(root):
            value = channels.replace_names_in_instruction(
                element.get(FLD_INSTR_ATTR) or "", self._bookmark_map
            )
            element.set(FLD_INSTR_ATTR, value)
            entities = channels.without_auto_bookmark_entities(
                value, resolve(self._detect_target(value))
            )
            if not entities:
                continue
            for entity in entities:
                entity.with_text(value)
            element.set(FLD_INSTR_ATTR, anonymize_plain_text(value, entities, self._placeholders))
            stats.replacements += len(entities)
            stats.entity_types = (stats.entity_types or set()) | {
                e.entity_type for e in entities
            }

    def collect_bookmarks(self, root: etree._Element) -> None:
        """First pass over every text part: decide new names for bookmarks.

        Word's own bookmarks (``_Toc``, ``_Ref``, ``_Hlk``, ``_GoBack``) are left
        alone. Any other name that contains a detected value gets one
        identifier-safe replacement, applied everywhere the name is used.
        """
        for name in channels.iter_bookmark_names(root):
            if name in self._bookmark_map:
                continue
            # Names such as ``Кузнецова_Ольга`` are read with the full detection
            # (NER included) after turning ``_`` into a space; the replacement is
            # 1:1 in length, so the spans fit the original name.
            spaced = name.replace("_", " ")
            entities = resolve(self._detect(spaced)) or resolve(self._detect_target(name))
            if not entities:
                continue
            new_name = self._identifier_substitute(name, entities)
            while new_name in self._bookmark_map.values():
                new_name += "_x"  # two different names must never collapse into one
            self._bookmark_map[name] = new_name

    def _identifier_substitute(self, text: str, entities: list) -> str:
        """Replace each entity span by its placeholder without the square brackets.

        Unlike :func:`anonymize_plain_text` this always yields the numbered
        placeholder of the value (``PERSON_1``), so different names stay different.
        """
        for entity in entities:
            entity.with_text(text)
        for entity in sorted(entities, key=lambda e: e.start, reverse=True):
            placeholder = self._placeholders.placeholder_for(entity).strip("[]")
            text = text[: entity.start] + placeholder + text[entity.end :]
        return text

    def rewrite_channels(self, root: etree._Element, stats: RewriteStats) -> None:
        """All attribute-level channels (see :mod:`src.docx.channels`)."""
        self.rewrite_alt_text(root, stats)
        self.rewrite_label_attributes(root, stats)
        self._rewrite_bookmarks(root, stats)
        self._rewrite_object_names(root, stats)
        self._rewrite_form_text(root, stats)

    def _rewrite_bookmarks(self, root: etree._Element, stats: RewriteStats) -> None:
        for element in root.iter(channels.BOOKMARK_START):
            old = element.get(channels.BOOKMARK_NAME) or ""
            if old in self._bookmark_map:
                element.set(channels.BOOKMARK_NAME, self._bookmark_map[old])
                stats.replacements += 1
        for element in root.iter(channels.HYPERLINK):
            old = element.get(channels.ANCHOR) or ""
            if old in self._bookmark_map:
                element.set(channels.ANCHOR, self._bookmark_map[old])
                stats.replacements += 1

    def _rewrite_object_names(self, root: etree._Element, stats: RewriteStats) -> None:
        """Picture / shape names (often the original file name) and ``o:title``.

        Not needed for rendering, so always replaced by a neutral name.
        """
        for element in channels.iter_object_names(root):
            self._object_counter += 1
            element.set("name", f"Object {self._object_counter}")
            stats.replacements += 1
        for element in channels.iter_vml_titles(root):
            del element.attrib[channels.O_TITLE]
            stats.replacements += 1

    def _rewrite_form_text(self, root: etree._Element, stats: RewriteStats) -> None:
        """Legacy form-field defaults / help / status text, list entries, field names."""
        for element, attribute in channels.iter_form_text_attributes(root):
            value = element.get(attribute) or ""
            entities = resolve(self._detect(value))
            if not entities:
                continue
            for entity in entities:
                entity.with_text(value)
            element.set(attribute, anonymize_plain_text(value, entities, self._placeholders))
            stats.replacements += len(entities)
            stats.entity_types = (stats.entity_types or set()) | {
                e.entity_type for e in entities
            }
        for element in channels.iter_form_names(root):
            value = element.get(W + "val") or ""
            entities = resolve(self._detect_target(value))
            if not entities:
                continue
            element.set(W + "val", self._identifier_substitute(value, entities))
            stats.replacements += len(entities)

    def rewrite_alt_text(self, root: etree._Element, stats: RewriteStats) -> None:
        """Image alt text, shape titles and tooltips (attributes, not ``w:t``).

        Cleared when ``clear_alt_text`` is set, otherwise run through the full
        detection (NER included) like any other text.
        """
        for element, attribute in iter_alt_text_attributes(root):
            value = element.get(attribute) or ""
            if self._clear_alt_text:
                element.set(attribute, "")
                stats.replacements += 1
                continue
            entities = resolve(self._detect(value))
            if not entities:
                continue
            for entity in entities:
                entity.with_text(value)
            element.set(attribute, anonymize_plain_text(value, entities, self._placeholders))
            stats.replacements += len(entities)
            stats.entity_types = (stats.entity_types or set()) | {
                e.entity_type for e in entities
            }

    def rewrite_label_attributes(self, root: etree._Element, stats: RewriteStats) -> None:
        """Bookmark names, ``w:docVar``, content-control alias/tag (pattern-only).

        Bookmark and variable names must stay identifier-like, so the square
        brackets of a placeholder are dropped (``b7707083893`` -> ``bINN_1``).
        """
        for element, attribute in iter_label_attributes(root):
            value = element.get(attribute) or ""
            entities = resolve(self._detect_target(value))
            if not entities:
                continue
            element.set(attribute, self._identifier_substitute(value, entities))
            stats.replacements += len(entities)
            stats.entity_types = (stats.entity_types or set()) | {
                e.entity_type for e in entities
            }

    def _rewrite_identity_attributes(self, root: etree._Element, stats: RewriteStats) -> None:
        """Comment/revision authors live in attributes, not in ``w:t`` nodes."""
        for element in root.iter():
            if not isinstance(element.tag, str):
                continue
            for attribute in IDENTITY_ATTRIBUTES:
                value = element.get(attribute)
                if not value or not value.strip():
                    continue
                entities = resolve(self._detect(value))
                if not entities:
                    # An author name that no recognizer claims is still an
                    # identity: replace it wholesale rather than leak it.
                    entities = [
                        DetectedEntity(0, len(value), "PERSON", 1.0, text=value)
                    ]
                element.set(attribute, anonymize_plain_text(value, entities, self._placeholders))
                stats.replacements += 1
                stats.entity_types = (stats.entity_types or set()) | {
                    e.entity_type for e in entities
                }

    def _rewrite_paragraph(self, text_map: ParagraphTextMap) -> RewriteStats:
        stats = RewriteStats()
        entities: list[DetectedEntity] = self._detect(text_map.text)
        if not entities:
            return stats
        for entity in entities:
            entity.with_text(text_map.text)
        resolved = resolve(entities)
        if not resolved:
            return stats
        replacements = [
            Replacement(
                start=entity.start,
                end=entity.end,
                value=self._placeholders.placeholder_for(entity),
                entity_type=entity.entity_type,
            )
            for entity in resolved
        ]
        applied = text_map.apply(replacements)
        stats.replacements += applied
        stats.entity_types = {e.entity_type for e in resolved}
        return stats
