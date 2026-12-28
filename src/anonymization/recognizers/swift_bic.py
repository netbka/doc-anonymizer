"""SWIFT/BIC bank identifier codes (ISO 9362).

There is no checksum in the standard - format is 8 or 11 characters (4-letter
bank code, 2-letter country code, 2 alnum location code, optional 3 alnum
branch code). Without a checksum, format alone matches far too much ordinary
text (product codes, abbreviations), so a nearby context word is *required*,
mirroring how the RF passport recognizer handles its own checksum-free format.
"""

from __future__ import annotations

from presidio_analyzer import Pattern

from src.anonymization.recognizers._base import RuPatternRecognizer
from src.domain.entities import EntityType
from src.domain.lexicon import is_dictionary_word

CONTEXT = ("swift", "bic", "correspondent bank", "beneficiary bank", "банк", "swift-код")


# ISO 3166-1 alpha-2, positions 5-6 of every BIC ("XK" is Kosovo's user-assigned code).
_COUNTRY_CODES = frozenset(
    """
    AD AE AF AG AI AL AM AO AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM
    BN BO BQ BR BS BT BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX
    CY CZ DE DJ DK DM DO DZ EC EE EG ER ES ET FI FJ FK FM FO FR GA GB GD GE GF GG
    GH GI GL GM GN GP GQ GR GT GU GW GY HK HN HR HT HU ID IE IL IM IN IQ IR IS IT
    JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY
    MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ NA NC NE
    NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PR PS PT PW PY QA RE RO
    RS RU RW SA SB SC SD SE SG SH SI SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TG
    TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG US UY UZ VA VC VE VG VI VN VU WF WS
    XK YE YT ZA ZM ZW
    """.split()
)


class SwiftBicRecognizer(RuPatternRecognizer):
    def __init__(self) -> None:
        super().__init__(
            supported_entity=EntityType.SWIFT_BIC,
            patterns=[
                Pattern(
                    name="swift-bic-11",
                    regex=r"\b[A-Za-z]{4}[A-Za-z]{2}[A-Za-z0-9]{2}[A-Za-z0-9]{3}\b",
                    score=0.4,
                ),
                Pattern(
                    name="swift-bic-8",
                    regex=r"\b[A-Za-z]{4}[A-Za-z]{2}[A-Za-z0-9]{2}\b",
                    score=0.35,
                ),
            ],
            name="SwiftBicRecognizer",
            context=CONTEXT,
            context_required=True,
            context_boost=0.4,
        )

    def validate_result(self, pattern_text: str):  # type: ignore[override]
        """The pattern is matched case-insensitively by presidio, so without this
        every 8- or 11-letter word near "bank" ("transfer") would be a BIC."""
        code = pattern_text.strip()
        if not code.isupper() or code[4:6] not in _COUNTRY_CODES:
            return False
        return False if is_dictionary_word(code) else None
