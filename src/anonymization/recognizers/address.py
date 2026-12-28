"""Russian postal address recognizer.

Requires at least two comma-separated address chunks (or a postal index) so a
lone ``д. 5`` is not reported.
"""

from __future__ import annotations

from presidio_analyzer import Pattern

from src.anonymization.recognizers._base import RuPatternRecognizer
from src.domain.entities import EntityType

_MARKER = (
    r"(?:г|гор|обл|край|респ|р-н|ул|пер|пр-т|пр-кт|просп|пл|наб|ш|б-р|мкр|"
    r"д|корп|кор|к|стр|влд|кв|оф|пом)\.\s*"
)
_LONG_MARKER = (
    r"(?:город|область|район|улица|переулок|проспект|площадь|набережная|шоссе|"
    r"бульвар|микрорайон|дом|корпус|строение|квартира|офис|помещение)\s+"
)
_CHUNK = r"[^,;\n]{1,45}"

PATTERNS = [
    Pattern(
        name="address-indexed",
        regex=rf"(?<!\d)\d{{6}}\s*,\s*(?:{_MARKER}|{_LONG_MARKER})?{_CHUNK}"
        rf"(?:\s*,\s*(?:{_MARKER}|{_LONG_MARKER})?{_CHUNK}){{0,6}}",
        score=0.8,
    ),
    Pattern(
        name="address-markers",
        regex=rf"(?:{_MARKER}|{_LONG_MARKER}){_CHUNK}"
        rf"(?:\s*,\s*(?:{_MARKER}|{_LONG_MARKER}){_CHUNK}){{1,6}}",
        score=0.75,
    ),
]


class AddressRecognizer(RuPatternRecognizer):
    def __init__(self) -> None:
        super().__init__(
            supported_entity=EntityType.ADDRESS,
            patterns=PATTERNS,
            name="AddressRecognizer",
        )

    def validate_result(self, pattern_text: str):  # type: ignore[override]
        return None if len(pattern_text.strip()) >= 8 else False
