"""Correspondent account (корреспондентский счёт): 20 digits starting with 301."""

from __future__ import annotations

from src.anonymization.recognizers.bank_account import BankAccountRecognizer
from src.domain.entities import EntityType


class CorrespondentAccountRecognizer(BankAccountRecognizer):
    entity = EntityType.CORRESPONDENT_ACCOUNT

    def _accepts(self, account: str) -> bool:
        return account.startswith("301")
