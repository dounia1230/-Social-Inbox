"""Bounded text from scanned PDFs, shared by the internal drafting services."""

from pydantic import Field

from common.schemas import CamelModel

MAX_PDF_DOCUMENTS = 3
MAX_PDF_PAGES = 5
MAX_PDF_TEXT = 24_000
PDF_SOURCE_PREFIX = "PDF · "


class PdfPage(CamelModel):
    number: int = Field(ge=1, le=MAX_PDF_PAGES)
    text: str = Field(min_length=1, max_length=MAX_PDF_TEXT)


class PdfDocument(CamelModel):
    filename: str = Field(min_length=1, max_length=255)
    pages: list[PdfPage] = Field(min_length=1, max_length=MAX_PDF_PAGES)


class PdfContext(CamelModel):
    documents: list[PdfDocument] = Field(default_factory=list, max_length=MAX_PDF_DOCUMENTS)
    pending: bool = False
    has_attachments: bool = False
