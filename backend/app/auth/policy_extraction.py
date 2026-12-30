import asyncio
import base64
import logging
import re
from datetime import date
from decimal import Decimal
from io import BytesIO

import pypdfium2 as pdfium
from openai import APIConnectionError, APIError, APIStatusError, APITimeoutError, AsyncOpenAI
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator

from app.auth.schemas import PolicyExtractedFacts
from app.workflow.model_output import unwrap_json_fence

logger = logging.getLogger(__name__)
MAX_POLICY_PDF_BYTES = 20 * 1024 * 1024
MAX_POLICY_PDF_PAGES = 12
MAX_OCR_IMAGE_DIMENSION = 1600
PROMPT_VERSION = "policy-extraction-v1"

_SYSTEM_INSTRUCTION = """
Extract only facts printed in the supplied insurance-policy PDF.
Do not infer, complete, or copy a field that is absent or ambiguous.
Return a JSON object with exactly these fields:
policy_number, insurer_name, insured_name, vehicle_registration, vehicle_make,
vehicle_model, vehicle_variant, vehicle_year, fuel_type, policy_issue_date,
start_date, end_date, status, coverage_type, coverage_limit, deductible,
zero_depreciation, insured_declared_value, ncb_percentage, add_ons.

Use null for missing or "Not applicable" fields. Dates must use YYYY-MM-DD.
Currency and percentage fields must be JSON numbers without currency symbols,
commas, or percent signs. Vehicle year must be a JSON integer. zero_depreciation
must be true only if explicitly printed. add_ons must be a JSON array of
strings (use [] when none are listed).
""".strip()

_NONE_TOKENS = {"", "none", "nil", "n/a", "na", "not applicable", "unavailable"}
_NUMERIC_TOKEN = re.compile(r"-?\d+(?:\.\d+)?")


class PolicyExtractionOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    policy_number: str | None = Field(default=None, max_length=32)
    insurer_name: str | None = Field(default=None, max_length=160)
    insured_name: str | None = Field(default=None, max_length=160)
    vehicle_registration: str | None = Field(default=None, max_length=32)
    vehicle_make: str | None = Field(default=None, max_length=80)
    vehicle_model: str | None = Field(default=None, max_length=80)
    vehicle_variant: str | None = Field(default=None, max_length=80)
    vehicle_year: int | None = Field(default=None, ge=1900, le=2100)
    fuel_type: str | None = Field(default=None, max_length=40)
    policy_issue_date: date | None = None
    start_date: date | None = None
    end_date: date | None = None
    status: str | None = Field(default=None, max_length=24)
    coverage_type: str | None = Field(default=None, max_length=32)
    coverage_limit: Decimal | None = Field(default=None, ge=0)
    deductible: Decimal | None = Field(default=None, ge=0)
    zero_depreciation: bool | None = None
    insured_declared_value: Decimal | None = Field(default=None, ge=0)
    ncb_percentage: Decimal | None = Field(default=None, ge=0, le=100)
    add_ons: list[str] = Field(default_factory=list, max_length=50)

    @field_validator("add_ons", mode="before")
    @classmethod
    def normalize_add_ons(cls, value: object) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            parts = [part.strip() for part in re.split(r"[,;\n]+", value)]
            return [part for part in parts if part.casefold() not in _NONE_TOKENS]
        if isinstance(value, list):
            normalized: list[str] = []
            for item in value:
                if item is None:
                    continue
                text = str(item).strip()
                if text.casefold() not in _NONE_TOKENS:
                    normalized.append(text)
            return normalized
        return []

    @field_validator(
        "coverage_limit",
        "deductible",
        "insured_declared_value",
        "ncb_percentage",
        mode="before",
    )
    @classmethod
    def normalize_numeric_fields(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        stripped = value.strip()
        if stripped.casefold() in _NONE_TOKENS:
            return None
        match = _NUMERIC_TOKEN.search(stripped.replace(",", ""))
        return match.group(0) if match is not None else None

    @field_validator("zero_depreciation", mode="before")
    @classmethod
    def normalize_zero_depreciation(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        key = value.strip().casefold()
        if key in _NONE_TOKENS:
            return None
        if key in {"true", "yes", "included", "covered", "active"}:
            return True
        if key in {"false", "no", "not included", "excluded"}:
            return False
        return value


class PolicyExtractionError(Exception):
    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


class PolicyPDFExtractor:
    def __init__(
        self,
        *,
        api_key: SecretStr | None,
        base_url: str,
        model: str,
    ) -> None:
        self.model = model
        self.extraction_method = "text"
        self._client = (
            AsyncOpenAI(
                api_key=api_key.get_secret_value(),
                base_url=base_url,
                timeout=30,
                max_retries=0,
            )
            if api_key is not None
            else None
        )

    async def extract(self, content: bytes) -> PolicyExtractedFacts:
        if self._client is None:
            raise PolicyExtractionError(
                "llm_api_key_missing",
                "Policy extraction is unavailable.",
            )
        text = _extract_pdf_text(content)
        relevant_text = _retrieval_chunks(text)
        if len(relevant_text.strip()) < 120:
            pages = _render_policy_pages(content)
            self.extraction_method = "vision_ocr"
            response = await _create_completion(
                self._client,
                model=self.model,
                text=relevant_text,
                pages=pages,
            )
        else:
            response = await _create_completion(
                self._client,
                model=self.model,
                text=relevant_text,
            )

        content_text = response.choices[0].message.content if response.choices else None
        if not isinstance(content_text, str) or not content_text:
            raise PolicyExtractionError(
                "llm_empty_response",
                "The policy could not be extracted.",
                retryable=True,
            )
        try:
            output = PolicyExtractionOutput.model_validate_json(
                unwrap_json_fence(content_text)
            )
        except ValidationError as error:
            raise PolicyExtractionError(
                "llm_invalid_output",
                "The extracted policy did not match the required format.",
            ) from error

        return PolicyExtractedFacts(
            policy_number=output.policy_number,
            insurer_name=output.insurer_name,
            insured_name=output.insured_name,
            vehicle_registration=(
                output.vehicle_registration.strip().upper()
                if output.vehicle_registration
                else None
            ),
            vehicle_make=output.vehicle_make,
            vehicle_model=output.vehicle_model,
            vehicle_variant=output.vehicle_variant,
            vehicle_year=output.vehicle_year,
            fuel_type=output.fuel_type,
            policy_issue_date=(
                output.policy_issue_date.isoformat()
                if output.policy_issue_date is not None
                else None
            ),
            start_date=output.start_date.isoformat() if output.start_date else None,
            end_date=output.end_date.isoformat() if output.end_date else None,
            status=output.status,
            coverage_type=output.coverage_type,
            coverage_limit=(
                float(output.coverage_limit)
                if output.coverage_limit is not None
                else None
            ),
            deductible=(
                float(output.deductible)
                if output.deductible is not None
                else None
            ),
            zero_depreciation=output.zero_depreciation,
            insured_declared_value=(
                float(output.insured_declared_value)
                if output.insured_declared_value is not None
                else None
            ),
            ncb_percentage=(
                float(output.ncb_percentage)
                if output.ncb_percentage is not None
                else None
            ),
            add_ons=output.add_ons,
        )

    async def aclose(self) -> None:
        await self._client.close() if self._client is not None else None


async def _create_completion(
    client: AsyncOpenAI,
    *,
    model: str,
    text: str,
    pages: list[tuple[int, bytes]] | None = None,
):
    content: list[dict[str, object]] = [
        {
            "type": "text",
            "text": (
                "Extract facts only when visible in the supplied policy pages. "
                "Do not guess unreadable values.\n"
                f"Retrieved PDF text, if available:\n{text or '[No extractable text]'}"
            ),
        }
    ]
    for page_number, image_bytes in pages or []:
        image_url = (
            "data:image/jpeg;base64,"
            f"{base64.b64encode(image_bytes).decode('ascii')}"
        )
        content.extend(
            [
                {"type": "text", "text": f"Policy PDF page {page_number}."},
                {"type": "image_url", "image_url": {"url": image_url}},
            ]
        )
    try:
        return await asyncio.wait_for(
            client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": _SYSTEM_INSTRUCTION},
                    {"role": "user", "content": content},
                ],
                response_format={"type": "json_object"},
                temperature=0,
                max_tokens=1200,
            ),
            timeout=30,
        )
    except (APITimeoutError, TimeoutError) as error:
        raise PolicyExtractionError(
            "llm_request_timeout",
            "Policy extraction timed out.",
            retryable=True,
        ) from error
    except APIConnectionError as error:
        raise PolicyExtractionError(
            "llm_connection_error",
            "The policy extraction service could not be reached.",
            retryable=True,
        ) from error
    except APIStatusError as error:
        logger.warning(
            "Policy extraction LLM provider error (model=%s, status=%s): %s",
            model,
            error.status_code,
            error.message,
        )
        raise PolicyExtractionError(
            "llm_provider_error",
            "The policy extraction provider returned an error.",
            retryable=error.status_code == 429 or error.status_code >= 500,
        ) from error
    except APIError as error:
        raise PolicyExtractionError(
            "llm_provider_error",
            "The policy extraction provider returned an error.",
        ) from error


def validate_policy_pdf(content: bytes) -> int:
    if len(content) > MAX_POLICY_PDF_BYTES:
        raise PolicyExtractionError(
            "policy_pdf_too_large",
            "The policy PDF must be smaller than 20 MiB.",
        )
    if not content.startswith(b"%PDF-"):
        raise PolicyExtractionError(
            "policy_document_invalid",
            "Only valid PDF policy documents are accepted.",
        )

    try:
        document = pdfium.PdfDocument(content)
    except pdfium.PdfiumError as error:
        raise PolicyExtractionError(
            "policy_document_invalid",
            "The policy PDF could not be opened.",
        ) from error
    try:
        page_count = len(document)
        if page_count < 1 or page_count > MAX_POLICY_PDF_PAGES:
            raise PolicyExtractionError(
                "policy_pdf_page_limit",
                "The policy PDF must contain between 1 and 12 pages.",
            )
        return page_count
    finally:
        document.close()


def _extract_pdf_text(content: bytes) -> str:
    document = pdfium.PdfDocument(content)
    try:
        pages: list[str] = []
        for index in range(min(len(document), MAX_POLICY_PDF_PAGES)):
            page = document[index]
            text_page = page.get_textpage()
            try:
                text = text_page.get_text_range()
            finally:
                text_page.close()
            if isinstance(text, str) and text.strip():
                pages.append(f"PAGE {index + 1}\n{text.strip()}")
            page.close()
        return "\n\n".join(pages)
    finally:
        document.close()


def _render_policy_pages(content: bytes) -> list[tuple[int, bytes]]:
    try:
        document = pdfium.PdfDocument(content)
    except pdfium.PdfiumError as error:
        raise PolicyExtractionError(
            "policy_document_invalid",
            "The policy PDF could not be opened for image text extraction.",
        ) from error

    pages: list[tuple[int, bytes]] = []
    try:
        for index in range(len(document)):
            page = document[index]
            try:
                width, height = page.get_size()
                if width <= 0 or height <= 0:
                    raise PolicyExtractionError(
                        "policy_document_invalid",
                        "A policy PDF page has invalid dimensions.",
                    )
                scale = min(2.0, MAX_OCR_IMAGE_DIMENSION / max(width, height))
                bitmap = page.render(scale=scale)
                try:
                    image = bitmap.to_pil()
                    try:
                        image.thumbnail(
                            (MAX_OCR_IMAGE_DIMENSION, MAX_OCR_IMAGE_DIMENSION),
                            Image.Resampling.LANCZOS,
                        )
                        output = BytesIO()
                        rgb_image = image.convert("RGB")
                        try:
                            rgb_image.save(
                                output,
                                format="JPEG",
                                quality=70,
                                optimize=True,
                            )
                        finally:
                            rgb_image.close()
                        pages.append((index + 1, output.getvalue()))
                    finally:
                        image.close()
                finally:
                    bitmap.close()
            finally:
                page.close()
        return pages
    except pdfium.PdfiumError as error:
        raise PolicyExtractionError(
            "policy_page_render_failed",
            "A policy PDF page could not be rendered for image text extraction.",
        ) from error
    finally:
        document.close()


def _retrieval_chunks(text: str) -> str:
    if not text:
        return ""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    keywords = (
        "policy",
        "certificate",
        "insured",
        "vehicle",
        "registration",
        "make",
        "model",
        "year",
        "period",
        "coverage",
        "sum insured",
        "idv",
        "deductible",
        "zero",
        "depreciation",
        "expiry",
        "effective",
        "ncb",
        "addon",
        "add-on",
        "chassis",
        "engine",
    )
    selected: list[str] = []
    for index, line in enumerate(lines):
        if any(keyword in line.casefold() for keyword in keywords):
            for candidate in lines[max(0, index - 2): index + 3]:
                if candidate not in selected:
                    selected.append(candidate)
    if not selected:
        selected = lines[:180]
    joined = "\n".join(selected)
    return joined[:24000]
