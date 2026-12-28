"""Made-up contracts: ordinary contract language around invented identities.

The contracts are synthetic. Some examples use public bank identifiers. ``hide`` must disappear from the result,
``keep`` must still be readable in it.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Sample:
    name: str
    paragraphs: list[str]
    hide: list[str]
    keep: list[str] = field(default_factory=list)


ENGLISH_SPA = Sample(
    name="english-spa",
    paragraphs=[
        "SHARE PURCHASE AGREEMENT",
        "1.\tDEFINITIONS AND INTERPRETATION",
        "2.\tSALE AND PURCHASE",
        "MR. MARTIN KELLER, a national of Norway, holding passport № 41827365, issued on "
        "11.05.2023, hereinafter referred to as the “Seller A”;",
        "Tervola Holding Ltd., a private company limited by shares, business identification "
        "number is 250340911327, having its registered office at 14 Harbour Street, office 3, "
        "Oslo, hereinafter referred to as the “Buyer”,",
        "“TC” means “Tervola Capital LLP”, a limited liability partnership, having its "
        "registered office at Fjord avenue, building 50, Bergen, a microfinance organization "
        "carrying on microcredit activities in accordance with the license №02.24.0017.M "
        "dated 17.09.2024.",
        "“NorKred” means “Microfinance organization “NorKredFinance”, a joint stock company.",
        "“SHA” means the shareholders’ agreement. “Losses” means all losses, damages and costs. "
        "“Claim” means any claim for breach of a Warranty. “Person” means any individual.",
        "“IFRS” means the International Financial Reporting Standards. “USD” means US dollars.",
        "TC and NorKred shall notify the Buyer of any Claim. The Sellers shall not be liable for "
        "any Claim unless the Losses exceed USD 250,000 (the “De Minimis Amount”).",
        "The loan under Clause 4.2 is due 31 December 2026. No waiver of any Warranty is implied. "
        "Transfer of property, the arabic version and the bank documents follow Schedule 2.",
        "FORCE MAJEURE. TRANSFER OF SALE SHARES. ENTIRE AGREEMENT, NON-RELIANCE AND SEVERABILITY",
        "Name: Marat Zhaksenov",
        "Keller shall deliver the Instrument of Transfer to the Buyer. Payments and Counterparts.",
    ],
    hide=[
        "Keller", "KELLER", "41827365", "11.05.2023", "Tervola", "250340911327",
        "Harbour Street", "TC", "NorKred", "NorKredFinance", "Fjord avenue", "02.24.0017.M",
        "17.09.2024", "31 December 2026", "Zhaksenov",
    ],
    keep=[
        "SHARE PURCHASE AGREEMENT", "DEFINITIONS AND INTERPRETATION", "SALE AND PURCHASE",
        "“Seller A”", "“Buyer”", "a private company limited by shares",
        "a microfinance organization carrying on microcredit activities",
        "“SHA” means the shareholders’ agreement", "“Losses” means all losses",
        "“Claim” means any claim for breach of a Warranty", "“Person” means any individual",
        "“IFRS” means the International Financial Reporting Standards", "“USD” means",
        "shall notify the Buyer of any Claim", "unless the Losses exceed USD 250,000",
        "“De Minimis Amount”", "The loan under Clause 4.2 is due", "No waiver of any Warranty",
        "Transfer of property, the arabic version and the bank documents follow Schedule 2",
        "FORCE MAJEURE. TRANSFER OF SALE SHARES. ENTIRE AGREEMENT, NON-RELIANCE AND SEVERABILITY",
        "shall deliver the Instrument of Transfer to the Buyer. Payments and Counterparts",
    ],
)

ENGLISH_NDA = Sample(
    name="english-nda",
    paragraphs=[
        "This Mutual Non-Disclosure Agreement is entered into as of March 3, 2026 between Blue Sky "
        "Capital Inc., with its principal place of business at 1200 Market Street, Suite 400, "
        "Wilmington, DE 19801 (“Blue Sky”), and Tervakoski Oy (the “Recipient”).",
        "“Confidential Information” means any information disclosed by the Disclosing Party to the "
        "Receiving Party, including Trade Secrets, Source Code, Business Plans and Customer Lists.",
        "Any Dispute shall be submitted to the Court of Chancery. Late Payments bear Interest.",
        "Blue Sky may audit the Recipient. The weather was fine under a blue sky.",
        "Attention: Oliver Hart, +1 302 555 0147. Hart acknowledges receipt. Grace Period applies.",
        "BLUE SKY CAPITAL INC.\tTERVAKOSKI OY",
    ],
    hide=[
        "March 3, 2026", "Blue Sky", "BLUE SKY", "1200 Market Street", "Wilmington", "19801",
        "Tervakoski", "TERVAKOSKI", "Hart", "302 555 0147",
    ],
    keep=[
        "Mutual Non-Disclosure Agreement", "(the “Recipient”)", "“Confidential Information” means",
        "including Trade Secrets, Source Code, Business Plans and Customer Lists",
        "Any Dispute shall be submitted to the Court of Chancery. Late Payments bear Interest.",
        "The weather was fine under a blue sky.", "acknowledges receipt. Grace Period applies.",
    ],
)

RUSSIAN_SUPPLY = Sample(
    name="russian-supply",
    paragraphs=[
        "ДОГОВОР ПОСТАВКИ № 45/2026-П",
        "Общество с ограниченной ответственностью «Северный Ветер», именуемое в дальнейшем "
        "«Поставщик», в лице генерального директора Кравцова Олега Дмитриевича, действующего на "
        "основании Устава, и Акционерное общество «Уралмет-Сервис» (далее – «Покупатель»), "
        "совместно именуемые «Стороны», заключили настоящий Договор о нижеследующем:",
        "1.1. Поставщик обязуется передать в собственность Покупателя, а Покупатель – принять и "
        "оплатить Товар в соответствии со Спецификацией (Приложение № 1).",
        "2.1. Стоимость Товара составляет 1 250 000 рублей, в том числе НДС 20%. Оплата "
        "производится в течение 10 Банковских дней с даты подписания УПД.",
        "3.1. За просрочку поставки Покупатель вправе потребовать уплаты Неустойки. Залогодатель "
        "передает в Залог Оборудование, Займодавец возвращает Депозит.",
        "5.1. Все споры подлежат рассмотрению в Арбитражном суде в соответствии с АПК РФ и ГК РФ.",
        "Кравцов обязан представить отчет. Расчеты с Кравцовым производятся ежемесячно. "
        "Северный Ветер несет ответственность, если северный ветер повредит груз.",
        "Поставщик: ООО «Северный Ветер», ИНН 7707083893, адрес: 620014, г. Екатеринбург, "
        "ул. Малышева, д. 51, оф. 1204, тел. +7 (343) 222-33-44",
        "Генеральный директор\t_____________ / О.Д. Кравцов /",
    ],
    hide=[
        "45/2026-П", "Северный Ветер", "Кравцов", "Кравцова", "Кравцовым", "Уралмет",
        "7707083893", "620014", "Малышева", "222-33-44",
    ],
    keep=[
        "ДОГОВОР ПОСТАВКИ", "именуемое в дальнейшем «Поставщик», в лице генерального директора",
        "(далее – «Покупатель»), совместно именуемые «Стороны», заключили настоящий Договор",
        "1.1. Поставщик обязуется передать в собственность Покупателя, а Покупатель – принять и "
        "оплатить Товар в соответствии со Спецификацией (Приложение № 1).",
        "в том числе НДС 20%. Оплата производится в течение 10 Банковских дней с даты подписания УПД",
        "Залогодатель передает в Залог Оборудование, Займодавец возвращает Депозит.",
        "в Арбитражном суде в соответствии с АПК РФ и ГК РФ.",
        "несет ответственность, если северный ветер повредит груз",
    ],
)

RUSSIAN_LEASE = Sample(
    name="russian-lease",
    paragraphs=[
        "Помещение расположено по адресу: 125009, г. Москва, Тверская улица, дом 9, строение 2, "
        "общей площадью 84,5 кв. м. Кадастровый номер 77:01:0001234:567.",
        "Арендодатель – ПАО «Ромашка», Арендатор – ИП Мороз Роман Андреевич, "
        "паспорт серия 4511 номер 654321.",
        "Мороз не несет ответственности, если мороз повредил трубы. Букет: ромашка и василек.",
        "Коммунальные платежи, Эксплуатационные расходы и Депозит не облагаются НДС.",
        "Секретарь собрания – Белова Анна. Повестка дня: 1. Об одобрении Крупной сделки.",
    ],
    hide=[
        "125009", "Тверская", "77:01:0001234:567", "Ромашка", "Мороз", "Роман", "4511", "654321",
        "Белова", "Анна",
    ],
    keep=[
        "не несет ответственности, если мороз повредил трубы. Букет: ромашка и василек.",
        "Коммунальные платежи, Эксплуатационные расходы и Депозит не облагаются НДС.",
        "Повестка дня: 1. Об одобрении Крупной сделки.",
    ],
)

BILINGUAL = Sample(
    name="bilingual",
    paragraphs=[
        "Исполнитель: ТОО «Алтын Сервис», БИН 180240012345, г. Алматы, пр. Абая, д. 10 / "
        "Contractor: Altyn Service LLP, BIN 180240012345, Abay avenue 10, Almaty",
        "Заказчик вправе расторгнуть Договор. / The Customer may terminate the Agreement upon "
        "30 days’ notice to the Contractor.",
        "Beneficiary Bank: SWIFT: HSBKKZKX, IBAN: KZ86125KZT5004100100",
        "Директор: Сейтжанов Ерлан Маратович / Director: Yerlan Seitzhanov",
    ],
    hide=[
        "Алтын", "Altyn", "180240012345", "пр. Абая", "Abay avenue", "HSBKKZKX",
        "KZ86125KZT5004100100", "Сейтжанов", "Seitzhanov",
    ],
    keep=[
        "Исполнитель:", "БИН", "/ Contractor:", "BIN",
        "Заказчик вправе расторгнуть Договор. / The Customer may terminate the Agreement upon "
        "30 days’ notice to the Contractor.",
    ],
)

SAMPLES = [ENGLISH_SPA, ENGLISH_NDA, RUSSIAN_SUPPLY, RUSSIAN_LEASE, BILINGUAL]
