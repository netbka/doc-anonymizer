"""Error taxonomy. Users see a friendly Russian message, logs see the code only."""

from __future__ import annotations


class ErrorCode:
    UNSUPPORTED_FILE = "UNSUPPORTED_FILE"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    INVALID_DOCX = "INVALID_DOCX"
    UNSUPPORTED_DOCX_FEATURE = "UNSUPPORTED_DOCX_FEATURE"
    INVALID_PDF = "INVALID_PDF"
    ENCRYPTED_PDF = "ENCRYPTED_PDF"
    SCANNED_PDF = "SCANNED_PDF"
    UNSUPPORTED_PDF_FEATURE = "UNSUPPORTED_PDF_FEATURE"
    PDF_SUPPORT_NOT_INSTALLED = "PDF_SUPPORT_NOT_INSTALLED"
    DOC_CONVERSION_FAILED = "DOC_CONVERSION_FAILED"
    ANONYMIZATION_FAILED = "ANONYMIZATION_FAILED"
    VERIFICATION_FAILED = "VERIFICATION_FAILED"
    VK_DOWNLOAD_FAILED = "VK_DOWNLOAD_FAILED"
    VK_UPLOAD_FAILED = "VK_UPLOAD_FAILED"
    INTERNAL_ERROR = "INTERNAL_ERROR"


USER_MESSAGES: dict[str, str] = {
    ErrorCode.UNSUPPORTED_FILE: "Поддерживаются только документы DOCX, DOC и PDF.",
    ErrorCode.FILE_TOO_LARGE: "Файл слишком большой. Максимальный размер — {max_mb} МБ.",
    ErrorCode.INVALID_DOCX: "Не удалось прочитать документ: файл повреждён или не является DOCX.",
    ErrorCode.UNSUPPORTED_DOCX_FEATURE: (
        "Документ содержит элементы, которые нельзя обезличить безопасно "
        "(например, исправления, скрытый текст, макросы или внедрённые объекты). "
        "Обработка отклонена."
    ),
    ErrorCode.INVALID_PDF: "Не удалось прочитать документ: файл повреждён или не является PDF.",
    ErrorCode.ENCRYPTED_PDF: (
        "PDF защищён паролем. Снимите защиту и отправьте файл ещё раз."
    ),
    ErrorCode.SCANNED_PDF: (
        "В PDF нет извлекаемого текста (похоже на скан или изображение). "
        "Распознавание текста не поддерживается, обработка отклонена."
    ),
    ErrorCode.UNSUPPORTED_PDF_FEATURE: (
        "PDF содержит поля формы, вложения или встроенные файлы, которые "
        "нельзя гарантированно проверить на наличие данных. Обработка отклонена."
    ),
    ErrorCode.PDF_SUPPORT_NOT_INSTALLED: (
        "Обработка PDF недоступна: на сервере не установлен компонент PyMuPDF "
        "(расширение «pdf»). Документы DOCX и DOC обрабатываются как обычно."
    ),
    ErrorCode.DOC_CONVERSION_FAILED: (
        "Не удалось преобразовать документ DOC. Пересохраните его в формате "
        "DOCX и отправьте ещё раз."
    ),
    ErrorCode.ANONYMIZATION_FAILED: "Не удалось обезличить документ.",
    ErrorCode.VERIFICATION_FAILED: (
        "Проверка результата не пройдена: в документе остались данные, "
        "которые не удалось обезличить. Файл не отправлен."
    ),
    ErrorCode.VK_DOWNLOAD_FAILED: "Не удалось скачать файл. Попробуйте отправить его ещё раз.",
    ErrorCode.VK_UPLOAD_FAILED: "Не удалось отправить результат. Попробуйте ещё раз.",
    ErrorCode.INTERNAL_ERROR: "Внутренняя ошибка при обработке документа.",
}


class AnonymizerError(Exception):
    """Base class; carries only an error code, never document content."""

    code = ErrorCode.INTERNAL_ERROR

    def __init__(self, code: str | None = None, detail: str = "") -> None:
        self.code = code or self.code
        # ``detail`` is a short, content-free technical hint (e.g. "zip_ratio").
        self.detail = detail
        super().__init__(self.code)


class UnsupportedFileError(AnonymizerError):
    code = ErrorCode.UNSUPPORTED_FILE


class FileTooLargeError(AnonymizerError):
    code = ErrorCode.FILE_TOO_LARGE


class InvalidDocxError(AnonymizerError):
    code = ErrorCode.INVALID_DOCX


class UnsupportedDocxFeatureError(AnonymizerError):
    code = ErrorCode.UNSUPPORTED_DOCX_FEATURE


class InvalidPdfError(AnonymizerError):
    code = ErrorCode.INVALID_PDF


class EncryptedPdfError(AnonymizerError):
    code = ErrorCode.ENCRYPTED_PDF


class ScannedPdfError(AnonymizerError):
    code = ErrorCode.SCANNED_PDF


class UnsupportedPdfFeatureError(AnonymizerError):
    code = ErrorCode.UNSUPPORTED_PDF_FEATURE


class PdfSupportNotInstalledError(AnonymizerError):
    """PyMuPDF (the optional ``pdf`` extra) is not importable."""

    code = ErrorCode.PDF_SUPPORT_NOT_INSTALLED


class DocConversionError(AnonymizerError):
    code = ErrorCode.DOC_CONVERSION_FAILED


class AnonymizationFailedError(AnonymizerError):
    code = ErrorCode.ANONYMIZATION_FAILED


class VerificationFailedError(AnonymizerError):
    code = ErrorCode.VERIFICATION_FAILED


class VkDownloadError(AnonymizerError):
    code = ErrorCode.VK_DOWNLOAD_FAILED


class VkUploadError(AnonymizerError):
    code = ErrorCode.VK_UPLOAD_FAILED


def user_message(code: str, **kwargs) -> str:
    template = USER_MESSAGES.get(code, USER_MESSAGES[ErrorCode.INTERNAL_ERROR])
    try:
        return template.format(**kwargs)
    except (KeyError, IndexError):
        return template
