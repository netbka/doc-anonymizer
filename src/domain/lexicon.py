"""What counts as an ordinary word, decided offline.

A statistical NER model answers "does this span look like a name?", and on
contract language its answer is often wrong: the small English model tags
"Clause", "Losses", "loan" and "USD" as organisations, people and places. One
such hit used to be enough to replace that word in the whole document.

A name differs from a contract term in something that can be checked: the term
is made of ordinary dictionary words, the name (nearly always) is not. English
ordinary words come from a bundled SCOWL list (lower-case entries only, so
"moscow" or "boris" are absent by construction); Russian ones from the
pymorphy2 dictionary that natasha already brings in.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from src.domain.generic_terms import GENERIC_EN_TERMS, GENERIC_RU_TERMS

_WORDS_FILE = Path(__file__).with_name("data") / "en_words.txt"

# Legal, financial and IT vocabulary the general word list does not have.
_EXTRA_EN_WORDS = frozenset(
    """
    severability disapplication apostille apostilled microcredit microcredits
    microloan microloans microfinance carveout carveouts reregistration
    reregistrations materiality indemnitee indemnitees indemnitor indemnitors
    subprocessor subprocessors app apps blockchain fintech backend frontend
    onboarding cybersecurity chargeback chargebacks intercompany intragroup
    workstream workstreams timesheet timesheets cryptocurrency cryptocurrencies
    mutatis mutandis pari passu bona fide inter alia rata prima facie ipso facto
    hoc minimis usufruct novation novate novated pledgor pledgors pledgee pledgees
    sublicense sublicensee sublicence obligor obligors obligee obligees payor
    payors transferee transferees transferor transferors grantor grantors bailee
    bailor licensor licensors licensee licensees franchisor franchisee drawee
    drawer conservatorship counterparty counterparties merchantability
    noninfringement recordation unenforceability warrantor warrantors covenantor
    covenantors anticorruption deliverables uptime helpdesk dataset datasets
    ebitda capex opex tokenization tokenisation whistleblower whistleblowing
    biometric biometrics geolocation pseudonymisation pseudonymised
    pseudonymization anonymisation anonymised anonymization rebranding
    prepayment prepayments offtake offtaker turnkey rider addendum addenda
    annexure annexures escrowed cutoff setoff buyback clawback earnout lockup
    roadmap webinar wifi majeure de facto jure subrogation enforceability
    foreseeability remoteness assignability arbitrability
    """.split()
)

# Capitalised in English by rule, yet saying nothing about who is involved.
_CAPITALISED_EN_WORDS = frozenset(
    """
    january february march april may june july august september october november
    december jan feb mar apr jun jul aug sep sept oct nov dec
    monday tuesday wednesday thursday friday saturday sunday
    english russian german french spanish italian chinese turkish arabic kazakh
    mr mrs ms dr
    """.split()
)

# Abbreviations every contract, invoice or policy may use. Anything else in
# capitals that the model calls a name is treated as one.
_PUBLIC_EN_ACRONYMS = frozenset(
    """
    VAT GST IFRS IAS GAAP ISIN CUSIP SWIFT IBAN BIC PDF DOC DOCX XLSX CSV CEO CFO
    COO CTO CIO CISO GC LLP LLC LTD PLC JSC PJSC OJSC CJSC INC CORP SPA SPAS SHA
    SSA APA NDA KYC KYB AML CFT CTF UBO UBOS GDPR DPA DPO ICC LCIA SIAC HKIAC
    UNCITRAL UNIDROIT CISG SLA SLAS KPI KPIS IP IT HR PR RND IPO EBIT EBITDA NAV
    ROI LIBOR SOFR EURIBOR SONIA LMA ISDA OTC ATM API APIS SDK SQL URL URLS HTML
    HTTP HTTPS XML JSON USB VPN DNS SSL TLS SSO ISO IEC EU US EEA GMT UTC CET AM
    PM FAQ CV ID IDS PIN TIN BIN IIN EIN VIN DOB POA MOU LOI RFP RFQ PO SOW MSA
    FOB CIF EXW DDP DAP DPU FCA CPT CIP FAS CFR WACC DCF CAPEX OPEX ESG ESOP ACCA
    CPA FATCA CRS OECD OFAC FATF TBD TBC NA NB PS CP CPS COGS ERP CRM SAAS PAAS
    IAAS AI ML QA UAT COVID FX FM BN MN MM KM KG
    """.split()
)

# Never an acronym, even where only part of a line is set in capitals.
_FUNCTION_WORDS = frozenset(
    """
    of and the for to in by or on at as an is are be no not any all with from that
    this its under per if so do may shall such other each
    """.split()
)

# ISO 4217. "USD 150,000,000" is an amount, not a place.
_CURRENCIES = frozenset(
    """
    AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB
    BRL BSD BTN BWP BYN BYR BZD CAD CDF CHF CLP CNH CNY COP CRC CUP CVE CZK DJF
    DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL
    HTG HUF IDR ILS INR IQD IRR ISK JMD JOD JPY KES KGS KHR KMF KPW KRW KWD KYD
    KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD MMK MNT MOP MRU MUR MVR MWK MXN
    MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR PLN PYG QAR RON RSD
    RUB RUR RWF SAR SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SVC SYP SZL THB
    TJS TMT TND TOP TRY TTD TWD TZS UAH UGX USD USDT USDC UYU UZS VES VND VUV WST
    XAF XAU XCD XDR XOF XPF YER ZAR ZMW ZWL
    """.split()
)

_PUBLIC_RU_ACRONYMS = frozenset(
    """
    НДС НДФЛ НК ГК УК ТК АПК ГПК КАС КОАП ЖК ЗК БК ФЗ РФ ИНН КПП ОГРН ОГРНИП БИК
    СНИЛС ЕГРЮЛ ЕГРИП ЕГРН ОКВЭД ОКПО ОКАТО ОКТМО ООО АО ПАО ОАО ЗАО НАО ИП ТОО
    НКО АНО МКК МФК МФО ФГУП ГУП МУП ФИО ФНС ФСС ПФР СФР ФССП ФАС ЦБ МВД УВД ОВД
    ГИБДД ЗАГС МРОТ ТЗ ТЗИ ТМЦ ЭДО ЭЦП ЭП КЭП УКЭП УНЭП ПЭП МСФО РСБУ ПБУ ФСБУ
    УПД УКД ТТН ТН ПО ПК ЭВМ ИТ ИБ ЦОД СУБД НИОКР ОКР НИР НМА ОС ГОСТ СНИП СП ТУ
    БИН ИИН ИИК КБЕ КНП РНН ОКЭД НБРК МРП МЗП УНП ПИН
    ДТП ОСАГО КАСКО ДМС ОМС США ЕС СНГ ЕАЭС СССР КС НТД ПИР СМР ПНР РИД ПДН СМИ
    """.split()
)

# Contract roles and corporate bodies. Unlike the rest of the vocabulary these
# also disqualify a longer all-ordinary phrase ("Buyer Group", "Audit Board").
ROLE_WORDS: frozenset[str] = frozenset(
    {w for term in GENERIC_EN_TERMS | GENERIC_RU_TERMS for w in term.split()}
    | set(
        """
        target sellers buyers purchasers vendors borrowers lenders suppliers
        customers clients contractors guarantors employers employees shares share
        sale minority majority officer officers management supervisory executive
        audit board committee member members signatory signatories authority
        authorities regulator expert person persons affiliate affiliates agent
        agents issuer holder holders owner owners user users operator operators
        provider providers recipient beneficiary advising issuing correspondent
        confirming paying receiving disclosing defaulting data business call
        service services commercial investment pension custodian depositary
        relevant competent such each any other third first second last new project
        team legal department human resources sales marketing finance financial
        procurement security support state central national reserve trading stock
        payment working capital credit charter authorised ordinary nominal
        """.split()
    )
)

# An all-ordinary phrase is still a name when it ends like one: "Blue Sky
# Capital". Phrases made of role words ("Investment Fund") are excluded.
_ORG_TAILS = frozenset(
    """
    bank fund holding holdings capital partners airlines airways ventures trust
    foundation university institute bancorp brothers sons associates studios
    банк групп плюс сервис инвест трейд холдинг трест логистик девелопмент
    """.split()
)

# Contract roles and paperwork that the dictionary does not list: "Займодавец",
# "Лизингодатель", "Техзадание". Their last part gives them away.
_RU_TERM_TAIL = re.compile(
    r"(?:дател|давец|давц|получател|держател|приобретател|отправител|плательщик|"
    r"подрядчик|исполнител|цедент|лицензиат|договор|соглашени|задани|платеж|обязательств|"
    r"пошлин|страховани)[а-я]{0,3}$"
)

# Public and private institutions that are named as a whole: keeping only the
# non-dictionary part of "National Bank of Kazakhstan" would look arbitrary.
_INSTITUTION_WORDS = _ORG_TAILS | frozenset(
    """
    exchange agency ministry centre center association commission council court
    federation union corporation authority inspectorate department embassy board
    группа банк фонд министерство агентство служба суд университет институт биржа
    центр инспекция управление департамент комитет палата завод комбинат холдинг
    """.split()
)

_GIVEN_NAMES_THAT_ARE_WORDS = frozenset(
    """
    art august bill bob carol charlie christian daisy dean dick don drew duke earl
    faith frank gene grace graham grant harry heather hope hunter iris ivy jack
    jade jasmine jay jean john johnny joy ken kit lance lee lily maria mark martin
    mason melody mike miles nick olive pat peter pierce randy ray rich rick rob
    robin rod roger rose rowan ruby sally sandy sonny stone sue summer ted terry
    tom tony victor viola violet wade warren will april may june
    """.split()
)

_COUNTRIES = frozenset(
    """
    afghanistan albania algeria andorra angola argentina armenia australia austria
    azerbaijan bahamas bahrain bangladesh barbados belarus belgium belize benin
    bermuda bhutan bolivia bosnia botswana brazil brunei bulgaria burundi cambodia
    cameroon canada chad chile china colombia congo croatia cuba cyprus czechia
    denmark djibouti dominica ecuador egypt england estonia eritrea ethiopia fiji
    finland france gabon gambia georgia germany ghana greece grenada guatemala
    guernsey guinea guyana haiti honduras hungary iceland india indonesia iran iraq
    ireland israel italy jamaica japan jersey jordan kazakhstan kenya korea kuwait
    kyrgyzstan laos latvia lebanon liberia libya liechtenstein lithuania luxembourg
    macau madagascar malawi malaysia maldives mali malta mauritius mexico moldova
    monaco mongolia montenegro morocco mozambique myanmar namibia nepal netherlands
    nicaragua niger nigeria norway oman pakistan panama paraguay peru philippines
    poland portugal qatar romania russia rwanda samoa scotland serbia seychelles
    singapore slovakia slovenia somalia spain sudan suriname sweden switzerland
    syria taiwan tajikistan tanzania thailand togo tonga tunisia turkey
    turkmenistan uganda ukraine uruguay uzbekistan vanuatu venezuela vietnam wales
    yemen zambia zimbabwe
    """.split()
) | frozenset(
    {
        "united kingdom", "united states", "united states of america", "uk", "usa",
        "uae", "united arab emirates", "british virgin islands", "bvi",
        "cayman islands", "isle of man", "new zealand", "south africa", "hong kong",
        "saudi arabia", "sri lanka", "costa rica", "el salvador", "puerto rico",
        "czech republic", "russian federation",
    }
)

_PLACE_PREFIXES = frozenset(
    """
    new north south east west northern southern eastern western saint st san santa
    los las el la le port fort upper lower great grand cape lake mount isle
    новый новая нижний нижняя верхний верхняя великий великие старый старая
    северный южный западный восточный красный большой малый
    """.split()
)

# Every Russian contract names its own jurisdiction; that identifies nobody.
_HOME_JURISDICTION = re.compile(r"(?:росси[июяей]{1,2}|российск\w+\s+федераци\w+|рф)", re.I)

# pymorphy2 grammemes of proper nouns.
_PROPER_GRAMMEMES = frozenset({"Name", "Surn", "Patr", "Geox", "Orgn", "Trad"})
_PERSON_GRAMMEMES = frozenset({"Name", "Surn", "Patr"})

_PREFIXES = ("re", "non", "pre", "un", "sub", "co")
_ROMAN = re.compile(r"[IVXLC]+")
_CYRILLIC = re.compile(r"[а-яё]", re.I)
MAX_ACRONYM_LENGTH = 6


@lru_cache(maxsize=1)
def english_words() -> frozenset[str]:
    with _WORDS_FILE.open(encoding="ascii") as handle:
        return frozenset(handle.read().split()) | _EXTRA_EN_WORDS


@lru_cache(maxsize=1)
def _morph():
    # natasha's wrapper, not pymorphy2 directly: on Python 3.12 pymorphy2 only
    # loads once natasha has been imported (inspect.getargspec is gone).
    from natasha import MorphVocab

    return MorphVocab()


def _russian_readings(word: str) -> tuple[bool, tuple[frozenset[str], ...]]:
    """(is a dictionary word, proper-noun grammemes of every reading, likeliest first)."""
    morph = _morph()
    parses = morph.parse(word)
    return (
        bool(morph.word_is_known(word)),
        tuple(frozenset(p.tag.grammemes) & _PROPER_GRAMMEMES for p in parses),
    )


def warmup() -> None:
    english_words()
    _russian_readings("договор")


def is_cyrillic(text: str) -> bool:
    return _CYRILLIC.search(text) is not None


def is_acronym(token: str) -> bool:
    letters = [ch for ch in token if ch.isalpha()]
    return 2 <= len(letters) <= MAX_ACRONYM_LENGTH and all(ch.isupper() for ch in letters)


def is_public_acronym(token: str) -> bool:
    upper = token.upper()
    return upper in _PUBLIC_EN_ACRONYMS or upper in _CURRENCIES or upper in _PUBLIC_RU_ACRONYMS


def is_country(phrase: str) -> bool:
    return " ".join(phrase.casefold().split()) in _COUNTRIES


def is_home_jurisdiction(phrase: str) -> bool:
    return _HOME_JURISDICTION.fullmatch(phrase.strip()) is not None


def is_place_prefix(token: str) -> bool:
    """"New York", "San Francisco", "Нижний Новгород"."""
    return token.casefold() in _PLACE_PREFIXES


def is_given_name_word(token: str) -> bool:
    return token.casefold() in _GIVEN_NAMES_THAT_ARE_WORDS


def is_org_tail(token: str) -> bool:
    return token.casefold() in _ORG_TAILS


def is_institution_word(token: str) -> bool:
    word = token.casefold()
    return word in _INSTITUTION_WORDS


def is_role_word(token: str) -> bool:
    return token.casefold() in ROLE_WORDS


def has_proper_reading(token: str, person: bool = False) -> bool:
    """A Russian word that *may* be a proper noun ("Роман", "Мороз", "Орёл")."""
    if not is_cyrillic(token):
        return False
    wanted = _PERSON_GRAMMEMES if person else _PROPER_GRAMMEMES
    return any(tags & wanted for tags in _russian_readings(token.casefold())[1])


def person_forms(words: tuple[str, ...]) -> tuple[str, dict[str, tuple[str, ...]]]:
    """A Russian full name in the nominative, and every case form of its surname.

    ("Кравцова", "Олега", "Дмитриевича") -> "кравцов олег дмитриевич",
    {"кравцова": ("кравцов", "кравцова", "кравцову", ...)}.
    """
    parses = [
        [p for p in _morph().parse(w.casefold()) if p.tag.grammemes & _PERSON_GRAMMEMES]
        for w in words
    ]
    gender = None
    for options in parses:
        for parse in options[:1]:
            if parse.tag.grammemes & {"Name", "Patr"}:
                gender = "femn" if "femn" in parse.tag.grammemes else "masc"
    nominative: list[str] = []
    surnames: dict[str, tuple[str, ...]] = {}
    for word, options in zip(words, parses):
        fitting = [p for p in options if gender is None or gender in p.tag.grammemes] or options
        if not fitting:
            nominative.append(word.casefold())
            continue
        chosen = fitting[0]
        wanted = {"sing"} | ({gender} if gender and "ms-f" not in chosen.tag.grammemes else set())
        forms = [f for f in chosen.lexeme if wanted <= set(f.tag.grammemes)] or [chosen]
        base = next((f.word for f in forms if "nomn" in f.tag.grammemes), word.casefold())
        nominative.append(base)
        if "Surn" in chosen.tag.grammemes:
            surnames[word] = tuple(dict.fromkeys(f.word for f in forms))
    return " ".join(nominative), surnames


def is_known_russian(token: str) -> bool:
    return _russian_readings(token.casefold())[0]


def is_dictionary_word(word: str) -> bool:
    """``word`` (any case) is an ordinary word of either language."""
    word = word.casefold().replace("’", "'").replace("ё", "е")
    if is_cyrillic(word):
        known, readings = _russian_readings(word)
        if not known and _RU_TERM_TAIL.search(word):
            return True
        return known and bool(readings) and not readings[0]
    word = re.sub(r"'s?$", "", word)
    words = english_words()
    if word in words or word in _CAPITALISED_EN_WORDS:
        return True
    return any(
        word.startswith(prefix) and len(word) - len(prefix) >= 5 and word[len(prefix):] in words
        for prefix in _PREFIXES
    )


def is_ordinary(token: str, lowercase_seen: frozenset[str] = frozenset(), heading: bool = False) -> bool:
    """Does this token say nothing about who the document is about?

    ``lowercase_seen`` is the document's own evidence: a word the author also
    writes in lower case is a word, whatever the dictionary thinks of it.
    ``heading`` marks text set in capitals, where "SHARES" is not an acronym.
    """
    token = token.strip("'’-&")
    if len([ch for ch in token if ch.isalpha()]) < 2:
        return True
    if token.casefold() in lowercase_seen or token.casefold() in _FUNCTION_WORDS:
        return True
    if not heading and is_acronym(token):
        if is_public_acronym(token) or _ROMAN.fullmatch(token):
            return True
        # "ICE" or "SAP" in running text is a name even though "ice" is a word;
        # a longer all-caps word is emphasis ("SHALL", "ТОВАР").
        return len(token) >= 5 and is_dictionary_word(token)
    if is_public_acronym(token) and token.isupper():
        return True
    if is_dictionary_word(token):
        return True
    parts = [p for p in re.split(r"[-–/&]", token) if p]
    return len(parts) > 1 and all(
        is_ordinary(part, lowercase_seen, heading) for part in parts
    )
