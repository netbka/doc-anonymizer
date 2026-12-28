"""Settlement account (расчётный счёт): 20 digits, validated against a BIK found in the text."""

from __future__ import annotations

import re
from typing import Sequence

from presidio_analyzer import EntityRecognizer, RecognizerResult

from src.anonymization.recognizers._base import find_biks, validate_account
from src.domain.detection import has_context
from src.domain.entities import EntityType

ACCOUNT_RE = re.compile(r"(?<!\d)\d{20}(?!\d)")
CONTEXT = ("счет", "счёт", "р/с", "расчетн", "расчётн", "банк", "реквизит")


class BankAccountRecognizer(EntityRecognizer):
    """20-digit account numbers.

    Scoring:
      * a BIK is present in the text and the checksum matches -> 0.95 (validated)
      * a BIK is present and *no* BIK validates the account   -> dropped
      * no BIK available, but banking context words nearby    -> 0.70
      * no BIK, no context                                    -> 0.40 (below threshold)
    """

    entity = EntityType.BANK_ACCOUNT
    excluded_prefixes = ("301",)

    def __init__(self) -> None:
        super().__init__(
            supported_entities=[self.entity],
            name=f"{self.entity}Recognizer",
            supported_language="ru",
        )

    def load(self) -> None:  # pragma: no cover - nothing to load
        return None

    def _accepts(self, account: str) -> bool:
        return not account.startswith(self.excluded_prefixes)

    def analyze(  # type: ignore[override]
        self,
        text: str,
        entities: Sequence[str] | None = None,
        nlp_artifacts=None,
        regex_flags: int | None = None,
    ) -> list[RecognizerResult]:
        biks = find_biks(text)
        results: list[RecognizerResult] = []
        for match in ACCOUNT_RE.finditer(text):
            account = match.group(0)
            if not self._accepts(account):
                continue
            if biks:
                if not any(validate_account(account, bik) for bik in biks):
                    continue
                score = 0.95
            elif has_context(text, match.start(), match.end(), CONTEXT):
                score = 0.70
            else:
                score = 0.40
            results.append(
                RecognizerResult(
                    entity_type=self.entity, start=match.start(), end=match.end(), score=score
                )
            )
        return results
