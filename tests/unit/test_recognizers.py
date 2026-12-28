"""Checksum-based recognizer tests: valid numbers in, random ones out."""

from __future__ import annotations

import random

import pytest

from src.anonymization.recognizers._base import (
    validate_account,
    validate_bik,
    validate_inn,
    validate_ogrn,
    validate_ogrnip,
    validate_snils,
)
from src.domain.entities import EntityType

VALID_INN10 = "7707083893"
# Synthetic values (not registry data). Found with the project's own validators:
#   base = "770012345"; next(base + f"{i:03d}" for i in range(1000) if validate_inn(base + f"{i:03d}"))
#   head = "32177000001234"; next(head + str(d) for d in range(10) if validate_ogrnip(head + str(d)))
VALID_INN12 = "770012345067"
VALID_OGRN = "1027700132195"
VALID_OGRNIP = "321770000012340"
VALID_SNILS = "11223344595"
VALID_BIK = "044525225"
VALID_ACCOUNT = "40702810900000012344"
VALID_CORR_ACCOUNT = "30101810400000000225"


def detected(engine, text, entity_type):
    return [e for e in engine.detect(text, use_ner=False) if e.entity_type == entity_type]


# --------------------------------------------------------------------------
# Pure checksum algorithms
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "validator, valid",
    [
        (validate_inn, VALID_INN10),
        (validate_inn, VALID_INN12),
        (validate_ogrn, VALID_OGRN),
        (validate_ogrnip, VALID_OGRNIP),
        (validate_snils, VALID_SNILS),
    ],
)
def test_checksum_accepts_valid(validator, valid):
    assert validator(valid) is True


@pytest.mark.parametrize(
    "validator, valid",
    [
        (validate_inn, VALID_INN10),
        (validate_inn, VALID_INN12),
        (validate_ogrn, VALID_OGRN),
        (validate_ogrnip, VALID_OGRNIP),
        (validate_snils, VALID_SNILS),
    ],
)
def test_checksum_rejects_tampered(validator, valid):
    tampered = valid[:-1] + str((int(valid[-1]) + 1) % 10)
    assert validator(tampered) is False


def test_checksums_reject_random_same_length():
    rng = random.Random(20240914)
    for validator, length in (
        (validate_inn, 10),
        (validate_inn, 12),
        (validate_ogrn, 13),
        (validate_ogrnip, 15),
        (validate_snils, 11),
    ):
        candidates = ["".join(rng.choice("0123456789") for _ in range(length)) for _ in range(200)]
        accepted = sum(1 for c in candidates if validator(c))
        # ~1/10 (single check digit) or ~1/100 (INN-12) are valid by chance.
        assert accepted < len(candidates) * 0.2


def test_bik_and_account_checksums():
    assert validate_bik(VALID_BIK) is True
    assert validate_bik("123456789") is False
    assert validate_account(VALID_ACCOUNT, VALID_BIK) is True
    assert validate_account(VALID_CORR_ACCOUNT, VALID_BIK) is True
    assert validate_account("40702810900000012345", VALID_BIK) is False


# --------------------------------------------------------------------------
# Recognizers end-to-end over text
# --------------------------------------------------------------------------
def test_inn_recognized_with_valid_checksum(engine):
    hits = detected(engine, f"ИНН {VALID_INN10} указан в договоре", EntityType.INN)
    assert [h.text for h in hits] == [VALID_INN10]


def test_inn_not_recognized_with_bad_checksum(engine):
    assert detected(engine, "ИНН 7707083891 указан в договоре", EntityType.INN) == []


def test_inn12_recognized(engine):
    hits = detected(engine, f"ИНН физлица {VALID_INN12}", EntityType.INN)
    assert [h.text for h in hits] == [VALID_INN12]


def test_ogrn_and_ogrnip(engine):
    assert detected(engine, f"ОГРН {VALID_OGRN}", EntityType.OGRN)
    assert detected(engine, f"ОГРНИП {VALID_OGRNIP}", EntityType.OGRNIP)
    assert detected(engine, "ОГРН 1027700132196", EntityType.OGRN) == []


def test_snils_plain_and_formatted(engine):
    assert detected(engine, f"СНИЛС {VALID_SNILS}", EntityType.SNILS)
    assert detected(engine, "СНИЛС 112-233-445 95", EntityType.SNILS)
    assert detected(engine, "СНИЛС 11223344596", EntityType.SNILS) == []


def test_kpp_requires_context(engine):
    assert detected(engine, "КПП 773601001", EntityType.KPP)
    assert detected(engine, "инвентарный код 773601001 на складе", EntityType.KPP) == []


def test_passport_requires_context(engine):
    assert detected(engine, "паспорт 4509 123456 выдан ОВД", EntityType.PASSPORT)
    assert detected(engine, "артикул 4509 123456 на складе", EntityType.PASSPORT) == []


def test_bank_account_validated_against_bik(engine):
    text = f"БИК {VALID_BIK}, р/с {VALID_ACCOUNT}"
    assert detected(engine, text, EntityType.BANK_ACCOUNT)
    bad = f"БИК {VALID_BIK}, р/с 40702810900000012345"
    assert detected(engine, bad, EntityType.BANK_ACCOUNT) == []


def test_correspondent_account(engine):
    text = f"БИК {VALID_BIK}, к/с {VALID_CORR_ACCOUNT}"
    assert detected(engine, text, EntityType.CORRESPONDENT_ACCOUNT)


def test_bank_account_without_bik_needs_context(engine):
    assert detected(engine, f"расчетный счет {VALID_ACCOUNT}", EntityType.BANK_ACCOUNT)
    assert detected(engine, f"код {VALID_ACCOUNT}", EntityType.BANK_ACCOUNT) == []


@pytest.mark.parametrize(
    "text",
    [
        "Подписано 14 сентября 2026 года в Москве",
        "Дата: 14.09.2026",
        "Дата: 14/09/2026",
        "Дата: 2026-09-14",
    ],
)
def test_dates_detected(engine, text):
    assert detected(engine, text, EntityType.DATE)


def test_plain_four_digit_number_is_not_a_date(engine):
    assert detected(engine, "Количество изделий 2026 штук", EntityType.DATE) == []


def test_contract_number(engine):
    hits = detected(engine, "Договор поставки № 45/2024-АБ от 01.02.2024", EntityType.CONTRACT_NUMBER)
    assert [h.text for h in hits] == ["45/2024-АБ"]


def test_email_phone_url_ip(engine):
    text = "Почта a.ivanov@corp.ru, тел. +7 (495) 123-45-67, сайт https://corp.ru, ip 10.1.2.3"
    types = {e.entity_type for e in engine.detect(text, use_ner=False)}
    assert {
        EntityType.EMAIL,
        EntityType.PHONE,
        EntityType.URL,
        EntityType.IP_ADDRESS,
    } <= types


def test_address(engine):
    hits = detected(engine, "Адрес: г. Москва, ул. Ленина, д. 5, кв. 10.", EntityType.ADDRESS)
    assert hits and "Ленина" in hits[0].text


# --------------------------------------------------------------------------
# International recognizers (IBAN / SWIFT-BIC / foreign passport)
# --------------------------------------------------------------------------
VALID_IBAN = "GB82 WEST 1234 5698 7654 32"
VALID_IBAN_DE = "DE89370400440532013000"


def test_iban_checksum_accepts_valid():
    from src.anonymization.recognizers._base import validate_iban

    assert validate_iban(VALID_IBAN)
    assert validate_iban(VALID_IBAN_DE)


def test_iban_checksum_rejects_tampered():
    from src.anonymization.recognizers._base import validate_iban

    tampered = VALID_IBAN[:-1] + str((int(VALID_IBAN[-1]) + 1) % 10)
    assert not validate_iban(tampered)


def test_iban_recognized_in_text(engine):
    hits = detected(engine, f"Beneficiary account IBAN: {VALID_IBAN}", EntityType.IBAN)
    assert hits and hits[0].text.replace(" ", "") == VALID_IBAN.replace(" ", "")


def test_random_alnum_same_shape_is_not_an_iban(engine):
    # Same shape as an IBAN (2 letters + 2 digits + 20 alnum) but the wrong
    # checksum - about a 1/97 chance of a false accept, same rigor as the RF
    # structured identifiers.
    hits = detected(engine, "Reference code: XX00AAAAAAAAAAAAAAAAAAAA", EntityType.IBAN)
    assert not hits


def test_swift_bic_requires_context(engine):
    text_with_context = "SWIFT: DEUTDEFF500"
    text_without_context = "Code: DEUTDEFF500"
    assert detected(engine, text_with_context, EntityType.SWIFT_BIC)
    assert not detected(engine, text_without_context, EntityType.SWIFT_BIC)


def test_foreign_passport_requires_context(engine):
    with_context = "holding passport № 12345678, issued in Jerusalem"
    without_context = "reference number 12345678 assigned"
    assert detected(engine, with_context, EntityType.FOREIGN_PASSPORT)
    assert not detected(engine, without_context, EntityType.FOREIGN_PASSPORT)


def test_foreign_bank_account_requires_context(engine):
    with_context = "Beneficiary Account №:87654321 at the bank"
    without_context = "invoice reference 87654321 for this month"
    assert detected(engine, with_context, EntityType.FOREIGN_BANK_ACCOUNT)
    assert not detected(engine, without_context, EntityType.FOREIGN_BANK_ACCOUNT)


def test_detection_never_opens_a_socket(engine, monkeypatch):
    """presidio's EmailRecognizer validates hits through tldextract, which by
    default downloads the public suffix list at runtime. That must be pinned to
    the offline snapshot: the container has no internet and a read-only rootfs.
    """
    import socket

    def blocked(*args, **kwargs):  # pragma: no cover - only on failure
        raise AssertionError("network access attempted during detection")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)

    text = (
        "Почта i.ivanov@romashka.ru, сайт https://romashka.ru, сервер 10.1.2.3, "
        "ИНН 7707083893."
    )
    found = {e.entity_type for e in engine.detect(text, use_ner=False)}
    assert {"EMAIL", "URL", "IP_ADDRESS", "INN"} <= found


def test_tldextract_is_pinned_offline():
    import tldextract

    import src.anonymization.presidio_engine as presidio_engine

    assert presidio_engine is not None  # importing it is what applies the pin
    assert tuple(tldextract.extract.suffix_list_urls) == ()
