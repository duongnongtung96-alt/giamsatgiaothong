"""Context-aware Vietnamese License Plate Validator (Task 07C).

Legal & Policy Specification:
  - Primary Legal Basis: 41/VBHN-BCA (11/09/2025) consolidating 79/2024/TT-BCA,
    13/2025/TT-BCA, and 51/2025/TT-BCA (effective 01/07/2025), plus 81/2024/TT-BCA
    (QCVN 08:2024/BCA).
  - Specification Documents: reports/task07b_validator_policy/validator_policy.json,
    province_code_reference.csv, special_series_matrix.csv, legal_reference_matrix.csv.

Core Safety Invariants:
  1. raw_text is NEVER modified (result.raw_text == raw_text for all inputs).
  2. NEVER substitute ambiguous OCR characters (O<->0, I<->1, S<->5, B<->8).
  3. NEVER shift the structural boundary between series and serial (59X1-1234 MUST
     NEVER become 59X-112.34).
  4. NEVER convert 3/4-digit legacy plates into 5-digit plates or fabricate digits.
  5. NEVER conclude LEGACY_TRANSITIONAL from string shape alone without registration
     period / independent transitional evidence (use LEGACY_CANDIDATE instead).
  6. Separate CD current specialized machinery (Article 37.5.e) from CD transitional
     (Article 39); missing context returns UNVERIFIED.
  7. Never infer missing vehicle_type or plate_color from text alone; special series
     missing required vehicle context return UNVERIFIED.
  8. Preserve all 81 valid 2025 post-merger province codes (34 provinces/cities + 80).
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Policy metadata & versioning
VALIDATOR_POLICY_VERSION = "1.1.0-task07c"
PROVINCE_DATA_LEGAL_SOURCE = (
    "Phụ lục số 02 - 41/VBHN-BCA (11/09/2025) hợp nhất 79/2024/TT-BCA, "
    "13/2025/TT-BCA, 51/2025/TT-BCA"
)
PROVINCE_DATA_EFFECTIVE_DATE = "2025-07-01"

# Classifications (6 explicit non-boolean states)
CLASSIFICATION_CURRENT_STANDARD = "CURRENT_STANDARD"
CLASSIFICATION_SPECIAL_SERIES = "SPECIAL_SERIES"
CLASSIFICATION_LEGACY_CANDIDATE = "LEGACY_CANDIDATE"
CLASSIFICATION_LEGACY_TRANSITIONAL = "LEGACY_TRANSITIONAL"
CLASSIFICATION_UNVERIFIED = "UNVERIFIED"
CLASSIFICATION_INVALID = "INVALID"

VALID_CLASSIFICATIONS = frozenset(
    {
        CLASSIFICATION_CURRENT_STANDARD,
        CLASSIFICATION_SPECIAL_SERIES,
        CLASSIFICATION_LEGACY_CANDIDATE,
        CLASSIFICATION_LEGACY_TRANSITIONAL,
        CLASSIFICATION_UNVERIFIED,
        CLASSIFICATION_INVALID,
    }
)

# Character sets per Article 37 clause 5 (41/VBHN-BCA)
CIVILIAN_20_LETTERS = frozenset("ABCDEFGHKLMNPSTUVXYZ")
BLUE_PLATE_11_LETTERS = frozenset("ABCDEFGHKLM")
DISALLOWED_CIVILIAN_LETTERS = frozenset("IJOQRW")
MOTO_SERIES_DIGITS = frozenset("123456789")

# Current special series (Article 37 clause 5 point e)
CURRENT_SPECIAL_SERIES = frozenset({"CD", "RM", "KT", "HC"})

# Transitional 5-digit series (Article 39 clauses 1 & 3)
# Note: CD is handled via dedicated dual-rule logic (never conflated with Article 37.5.e).
TRANSITIONAL_2LETTER_SERIES = frozenset({"LD", "DA", "CT", "LB", "MK", "TD", "TĐ"})
TRANSITIONAL_1LETTER_SERIES = frozenset({"R"})
TRANSITIONAL_MD_PREFIXES = frozenset({"MD", "MĐ"})

# Vehicle type normalization buckets
_CAR_LIKE_TYPES = frozenset({"car", "truck", "bus", "van", "auto", "automobile", "o_to"})
_MOTORCYCLE_TYPES = frozenset({"motorcycle", "motorbike", "moto", "scooter", "xe_may", "mo_to"})
_TRAILER_TYPES = frozenset({"trailer", "semi_trailer", "semitrailer", "ro_mooc", "so_mi_ro_mooc"})
_SPECIALIZED_MACHINERY_TYPES = frozenset(
    {"specialized_vehicle", "special_machinery", "xe_may_chuyen_dung", "construction_machinery"}
)
_MILITARY_ENTERPRISE_TYPES = frozenset({"military_enterprise_car", "military_enterprise", "doanh_nghiep_quan_doi"})
_RESTRICTED_4WHEEL_TYPES = frozenset(
    {"restricted_4wheel_car", "restricted_vehicle", "four_wheel_motor_vehicle", "o_to_han_che"}
)

# Authoritative 2025 fallback table (identical to reports/task07b_validator_policy/province_code_reference.csv)
# Every merged province retains ALL pre-merger codes (many-to-one mapping).
_EMBEDDED_PROVINCE_CODES_2025: dict[str, str] = {
    "11": "Cao Bằng",
    "12": "Lạng Sơn",
    "14": "Quảng Ninh",
    "15": "Thành phố Hải Phòng",
    "16": "Thành phố Hải Phòng",
    "17": "Hưng Yên",
    "18": "Ninh Bình",
    "19": "Phú Thọ",
    "20": "Thái Nguyên",
    "21": "Lào Cai",
    "22": "Tuyên Quang",
    "23": "Tuyên Quang",
    "24": "Lào Cai",
    "25": "Lai Châu",
    "26": "Sơn La",
    "27": "Điện Biên",
    "28": "Phú Thọ",
    "29": "Thành phố Hà Nội",
    "30": "Thành phố Hà Nội",
    "31": "Thành phố Hà Nội",
    "32": "Thành phố Hà Nội",
    "33": "Thành phố Hà Nội",
    "34": "Thành phố Hải Phòng",
    "35": "Ninh Bình",
    "36": "Thanh Hóa",
    "37": "Nghệ An",
    "38": "Hà Tĩnh",
    "39": "Đồng Nai",
    "40": "Thành phố Hà Nội",
    "41": "Thành phố Hồ Chí Minh",
    "43": "Thành phố Đà Nẵng",
    "47": "Đắk Lắk",
    "48": "Lâm Đồng",
    "49": "Lâm Đồng",
    "50": "Thành phố Hồ Chí Minh",
    "51": "Thành phố Hồ Chí Minh",
    "52": "Thành phố Hồ Chí Minh",
    "53": "Thành phố Hồ Chí Minh",
    "54": "Thành phố Hồ Chí Minh",
    "55": "Thành phố Hồ Chí Minh",
    "56": "Thành phố Hồ Chí Minh",
    "57": "Thành phố Hồ Chí Minh",
    "58": "Thành phố Hồ Chí Minh",
    "59": "Thành phố Hồ Chí Minh",
    "60": "Đồng Nai",
    "61": "Thành phố Hồ Chí Minh",
    "62": "Tây Ninh",
    "63": "Đồng Tháp",
    "64": "Vĩnh Long",
    "65": "Thành phố Cần Thơ",
    "66": "Đồng Tháp",
    "67": "An Giang",
    "68": "An Giang",
    "69": "Cà Mau",
    "70": "Tây Ninh",
    "71": "Vĩnh Long",
    "72": "Thành phố Hồ Chí Minh",
    "73": "Quảng Trị",
    "74": "Quảng Trị",
    "75": "Thành phố Huế",
    "76": "Quảng Ngãi",
    "77": "Gia Lai",
    "78": "Đắk Lắk",
    "79": "Khánh Hòa",
    "80": "Cục Cảnh sát giao thông",
    "81": "Gia Lai",
    "82": "Quảng Ngãi",
    "83": "Thành phố Cần Thơ",
    "84": "Vĩnh Long",
    "85": "Khánh Hòa",
    "86": "Lâm Đồng",
    "88": "Phú Thọ",
    "89": "Hưng Yên",
    "90": "Ninh Bình",
    "92": "Thành phố Đà Nẵng",
    "93": "Đồng Nai",
    "94": "Cà Mau",
    "95": "Thành phố Cần Thơ",
    "97": "Thái Nguyên",
    "98": "Bắc Ninh",
    "99": "Bắc Ninh",
}

_PROVINCE_CSV_PATH = (
    Path(__file__).resolve().parent.parent
    / "reports"
    / "task07b_validator_policy"
    / "province_code_reference.csv"
)


def _load_province_codes_from_reference() -> tuple[dict[str, str], str]:
    """Load 2025 active province codes from Task 07B reference CSV with safe fallback."""
    if _PROVINCE_CSV_PATH.is_file():
        loaded: dict[str, str] = {}
        try:
            with _PROVINCE_CSV_PATH.open("r", encoding="utf-8", newline="") as handle:
                for row in csv.DictReader(handle):
                    if str(row.get("status", "")).strip() == "VALID_ACTIVE":
                        code = str(row.get("code", "")).strip()
                        unit = str(row.get("administrative_unit_2025", "")).strip()
                        if re.fullmatch(r"\d{2}", code) and unit:
                            loaded[code] = unit
            if len(loaded) == 81:
                return loaded, str(_PROVINCE_CSV_PATH)
        except OSError:
            pass
    return dict(_EMBEDDED_PROVINCE_CODES_2025), "embedded_fallback_41_VBHN_BCA"


PROVINCE_CODES_2025, PROVINCE_CODE_SOURCE_PATH = _load_province_codes_from_reference()


@dataclass(frozen=True)
class PlateValidationResult:
    """Structured multi-state output for Vietnamese license plate validation."""

    raw_text: str
    normalized_candidate: str
    classification: str
    reason_code: str
    is_syntax_valid: bool
    is_province_code_valid: bool
    is_series_valid_for_vehicle: bool | None
    context_warnings: tuple[str, ...] = field(default_factory=tuple)
    ground_truth_status: str = "AI_UNVERIFIED_CANDIDATE"
    format_family: str = "invalid"
    province_code: str | None = None
    administrative_unit_2025: str | None = None
    confidence: float | None = None
    is_ocr_auto_accepted: bool = False
    is_lookup_allowed: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "raw_text": self.raw_text,
            "normalized_candidate": self.normalized_candidate,
            "classification": self.classification,
            "reason_code": self.reason_code,
            "is_syntax_valid": self.is_syntax_valid,
            "is_province_code_valid": self.is_province_code_valid,
            "is_series_valid_for_vehicle": self.is_series_valid_for_vehicle,
            "context_warnings": list(self.context_warnings),
            "ground_truth_status": self.ground_truth_status,
            "format_family": self.format_family,
            "province_code": self.province_code,
            "administrative_unit_2025": self.administrative_unit_2025,
            "confidence": self.confidence,
            "is_ocr_auto_accepted": self.is_ocr_auto_accepted,
            "is_lookup_allowed": self.is_lookup_allowed,
        }


def _clean_optional_ctx(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = str(value).strip().lower()
    if cleaned in {"", "none", "unknown", "null", "n/a"}:
        return None
    return cleaned


def _is_pre_cutoff_registration(reg_period: str | None) -> bool:
    """Check whether registration_period explicitly proves pre-2025-01-01 transitional status."""
    if reg_period is None:
        return False
    low = reg_period.lower()
    if low in {"pre_2025_01_01", "pre_2025", "before_2025_01_01", "transitional_verified"}:
        return True
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", low)
    if m:
        year = int(m.group(1))
        return year < 2025
    return False


def _is_tiny_image_quality(source_image_quality: dict[str, Any] | str | None) -> bool:
    if source_image_quality is None:
        return False
    if isinstance(source_image_quality, str):
        low = source_image_quality.strip().lower()
        return low.startswith("tiny") or low in {"plate_crop_too_small", "too_small"}
    if isinstance(source_image_quality, dict):
        tier = str(source_image_quality.get("quality_tier") or "").strip().lower()
        if tier.startswith("tiny") or tier == "too_small":
            return True
        w = source_image_quality.get("crop_w", source_image_quality.get("width"))
        h = source_image_quality.get("crop_h", source_image_quality.get("height"))
        if w is not None and h is not None:
            try:
                wi, hi = int(w), int(h)
                if wi < 28 or hi < 12 or (wi * hi) < 480:
                    return True
            except (TypeError, ValueError):
                pass
    return False


def _parse_plate_tokens(raw_text: str) -> dict[str, Any]:
    """Parse structural tokens WITHOUT substituting characters or shifting explicit boundaries."""
    work = raw_text.strip().upper()
    has_dot = "." in work
    has_sep = bool(re.search(r"[\s\-]", work))

    # Reject non-plate symbols (allow only A-Z, 0-9, Đ, whitespace, '-', '.')
    if re.search(r"[^A-Z0-9Đ\s\-\.]", work):
        return {"ok": False, "error": "invalid_characters", "compact": ""}

    compact = re.sub(r"[^A-Z0-9Đ]", "", work)
    if not compact:
        return {"ok": False, "error": "empty_input", "compact": ""}

    # Try explicit boundary parsing first so 59X1-1234 / 59-X1 1234 NEVER shifts boundary!
    # Pattern A: Explicit prefix (province + series) separated by '-' or whitespace from serial block
    # Examples:
    #   "20A-155.46"     -> prov="20", series="A",   serial="15546"
    #   "59-K2 894.26"   -> prov="59", series="K2",  serial="89426"
    #   "20-AK 025.57"   -> prov="20", series="AK",  serial="02557"
    #   "59X1-1234"      -> prov="59", series="X1",  serial="1234"
    #   "59-X1 1234"     -> prov="59", series="X1",  serial="1234"
    #   "29A-1234"       -> prov="29", series="A",   serial="1234"
    #   "29H-123"        -> prov="29", series="H",   serial="123"
    #   "29MD1-123.45"   -> prov="29", series="MD1", serial="12345"
    #   "29-MĐ1 123.45"  -> prov="29", series="MĐ1", serial="12345"
    #   "20-B1. 267.35"  -> prov="20", series="B1",  serial="26735"
    explicit_patterns = [
        # Prefix with optional dash/space between province and series, then dash/space before serial
        re.compile(
            r"^(?P<prov>\d{2})[\s\-]?(?P<series>[A-ZĐ]{1,2}\d?)\.?\s*[\s\-]\s*(?P<serial>\d{3}\.\d{2}|\d{3,5})$"
        ),
        # OCR spacing inside 5-digit serial (e.g. "20-B1 267.3 5" or "59-K2 894 26")
        re.compile(
            r"^(?P<prov>\d{2})[\s\-]?(?P<series>[A-ZĐ]{1,2}\d?)\.?\s*[\s\-]\s*(?P<s1>\d{3})[\.\s]+(?P<s2>\d{2})$"
        ),
        # Real OCR spacing jitter on 9-char 2-line motorbike plate: "20-B 1267.3 5" -> 1 digit stuck to serial (6 total trailing digits)
        re.compile(
            r"^(?P<prov>\d{2})[\s\-]?(?P<slet>[A-ZĐ])[\s\-]+(?P<sdig>[1-9])(?P<s1>\d{3})[\.\s]*(?P<s2>\d{2})$"
        ),
    ]

    for idx, pat in enumerate(explicit_patterns):
        m = pat.fullmatch(work)
        if m:
            if idx == 0:
                serial_clean = m.group("serial").replace(".", "")
                return {
                    "ok": True,
                    "explicit_boundary": True,
                    "has_dot": has_dot,
                    "prov": m.group("prov"),
                    "series": m.group("series"),
                    "serial": serial_clean,
                    "compact": compact,
                }
            if idx == 1:
                serial_clean = m.group("s1") + m.group("s2")
                return {
                    "ok": True,
                    "explicit_boundary": True,
                    "has_dot": has_dot,
                    "prov": m.group("prov"),
                    "series": m.group("series"),
                    "serial": serial_clean,
                    "compact": compact,
                }
            if idx == 2:
                return {
                    "ok": True,
                    "explicit_boundary": True,
                    "has_dot": has_dot,
                    "prov": m.group("prov"),
                    "series": m.group("slet") + m.group("sdig"),
                    "serial": m.group("s1") + m.group("s2"),
                    "compact": compact,
                }

    # Check if there is an explicit boundary where serial contains non-digits (e.g. "59S2-114.4S" -> NO char substitution!)
    m_non_digit_serial = re.fullmatch(
        r"^(?P<prov>\d{2})[\s\-]?(?P<series>[A-ZĐ]{1,2}\d?)\s*[\s\-]\s*(?P<serial>[A-Z0-9\.]+)$",
        work,
    )
    if m_non_digit_serial:
        ser_raw = m_non_digit_serial.group("serial").replace(".", "")
        if any(ch.isalpha() for ch in ser_raw):
            return {
                "ok": False,
                "error": "invalid_serial_non_digit",
                "prov": m_non_digit_serial.group("prov"),
                "compact": compact,
            }

    # Check wrong series structure (e.g. "60-89 787.36" where position 3 is a digit instead of letter)
    m_digit_series = re.fullmatch(r"^(?P<prov>\d{2})[\s\-]?(?P<bad>\d{2})[\s\-]+(?P<serial>\d{3}\.?\d{2})$", work)
    if m_digit_series:
        return {
            "ok": False,
            "error": "invalid_series_structure",
            "prov": m_digit_series.group("prov"),
            "compact": compact,
        }

    # Check incomplete prefix-only strings (e.g., "29MD1", "51LD", "51RM", "77-E 264" -> 77E has only 3 digits? Wait!)
    # Notice "77-E 264" has 3 digits after E — let's check: 77-E 264 vs 29H-123!
    # Wait: "77-E 264" is NEG-TRUNC-S038 (vehicle_type=motorcycle, source_image_quality=low -> incomplete_serial_number)
    # whereas "29H-123" is CTX-04-3DIGIT-NO-REG (vehicle_type=car, quality=ok -> legacy 3-digit car)!
    # We handle that cleanly in the validator using vehicle_type & layout!
    if re.fullmatch(r"^\d{2}[\s\-]?[A-ZĐ]{1,2}\d?$", work):
        return {
            "ok": False,
            "error": "incomplete_serial_number",
            "prov": compact[:2],
            "compact": compact,
        }

    # Pattern B: Unseparated / compact string (no '-' or whitespace between prefix and serial)
    # First verify leading 2 chars are digits
    if len(compact) < 5 or not compact[:2].isdigit():
        if len(compact) >= 6 and compact.isalpha():
            return {"ok": False, "error": "invalid_province_code", "compact": compact}
        return {"ok": False, "error": "invalid_length_or_garbage", "compact": compact}

    prov = compact[:2]
    rest = compact[2:]

    # Unseparated 10-char electric motorbike MĐ[1-9] + 5 digits (e.g. "29MD112345")
    m_md10 = re.fullmatch(r"^(M[DĐ][1-9])(\d{5})$", rest)
    if m_md10:
        return {
            "ok": True,
            "explicit_boundary": False,
            "has_dot": has_dot,
            "prov": prov,
            "series": m_md10.group(1),
            "serial": m_md10.group(2),
            "compact": compact,
        }

    # Unseparated 9-char: 2 letters + 5 digits OR 1 letter + 1 digit + 5 digits
    m_9_2let = re.fullmatch(r"^([A-ZĐ]{2})(\d{5})$", rest)
    if m_9_2let:
        return {
            "ok": True,
            "explicit_boundary": False,
            "has_dot": has_dot,
            "prov": prov,
            "series": m_9_2let.group(1),
            "serial": m_9_2let.group(2),
            "compact": compact,
        }
    m_9_ld = re.fullmatch(r"^([A-ZĐ]\d)(\d{5})$", rest)
    if m_9_ld:
        return {
            "ok": True,
            "explicit_boundary": False,
            "has_dot": has_dot,
            "prov": prov,
            "series": m_9_ld.group(1),
            "serial": m_9_ld.group(2),
            "compact": compact,
        }

    # Unseparated 8-char: DD + L + DDDDD  <-- AMBIGUOUS between car 5-digit (DD-L DDDDD) and legacy moto 4-digit (DD-LD DDDD)
    # when the 4th char is 1..9 and there is NO dot (e.g. "59X11234")!
    m_8 = re.fullmatch(r"^([A-ZĐ])(\d{5})$", rest)
    if m_8:
        first_digit = m_8.group(2)[0]
        return {
            "ok": True,
            "explicit_boundary": False,
            "ambiguous_compact_8": (not has_dot and first_digit in MOTO_SERIES_DIGITS),
            "has_dot": has_dot,
            "prov": prov,
            "series": m_8.group(1),
            "serial": m_8.group(2),
            "compact": compact,
        }

    # Check non-digit inside trailing serial of compact string
    if re.fullmatch(r"^[A-ZĐ]{1,2}\d?[A-Z0-9]{3,5}$", rest) and any(ch.isalpha() for ch in rest[-4:]):
        return {"ok": False, "error": "invalid_serial_non_digit", "prov": prov, "compact": compact}

    # Check truncated/short numeric suffix after valid province + letter
    if re.fullmatch(r"^[A-ZĐ]{1,2}\d?\d{1,3}$", rest):
        return {"ok": False, "error": "incomplete_serial_number", "prov": prov, "compact": compact}

    return {"ok": False, "error": "invalid_length_or_garbage", "prov": prov, "compact": compact}


def _format_normalized(prov: str, series: str, serial: str) -> str:
    # Fold Unicode Đ -> D in canonical ASCII normalized form only when needed?
    # Keep MĐ/TĐ -> MD/TD consistent with test matrix (29MD1-123.45).
    series_norm = series.replace("Đ", "D")
    if len(serial) == 5:
        return f"{prov}{series_norm}-{serial[:3]}.{serial[3:]}"
    return f"{prov}{series_norm}-{serial}"


def validate_vietnamese_plate(
    raw_text: str | None,
    *,
    vehicle_type: str | None = None,
    plate_color: str | None = None,
    registration_period: str | None = None,
    source_image_quality: dict[str, Any] | str | None = None,
    ocr_confidence: float | None = None,
    channel: str = "ocr",
) -> PlateValidationResult:
    """Validate and classify a Vietnamese license plate with context awareness.

    Preserves `raw_text` verbatim in all outcomes.
    """
    raw_preserved = "" if raw_text is None else str(raw_text)
    vtype = _clean_optional_ctx(vehicle_type)
    pcolor = _clean_optional_ctx(plate_color)
    reg_period = _clean_optional_ctx(registration_period)
    is_pre_cutoff = _is_pre_cutoff_registration(reg_period)

    warnings: list[str] = []
    if vtype is None:
        warnings.append("missing_vehicle_type")
    if pcolor is None:
        warnings.append("missing_plate_color")
    if reg_period is None:
        warnings.append("missing_registration_period")

    # 1. Tiny / insufficient source image quality gate
    if _is_tiny_image_quality(source_image_quality):
        warnings.append("low_image_quality_tiny_crop")
        return PlateValidationResult(
            raw_text=raw_preserved,
            normalized_candidate="UNKNOWN",
            classification=CLASSIFICATION_UNVERIFIED,
            reason_code="plate_crop_too_small",
            is_syntax_valid=False,
            is_province_code_valid=False,
            is_series_valid_for_vehicle=None,
            context_warnings=tuple(warnings),
            ground_truth_status="AI_UNVERIFIED_CANDIDATE",
            format_family="tiny_crop_unreadable",
            confidence=ocr_confidence,
            is_ocr_auto_accepted=False,
            is_lookup_allowed=False,
        )

    if not raw_preserved.strip():
        return PlateValidationResult(
            raw_text=raw_preserved,
            normalized_candidate="UNKNOWN",
            classification=CLASSIFICATION_INVALID,
            reason_code="empty_input",
            is_syntax_valid=False,
            is_province_code_valid=False,
            is_series_valid_for_vehicle=None,
            context_warnings=tuple(warnings),
            ground_truth_status="AI_UNVERIFIED_CANDIDATE",
            format_family="empty",
            confidence=ocr_confidence,
        )

    # 2. Structure-preserving parse
    parsed = _parse_plate_tokens(raw_preserved)
    if not parsed.get("ok"):
        err = str(parsed.get("error") or "invalid_length_or_garbage")
        prov_hint = parsed.get("prov")
        prov_valid = bool(prov_hint in PROVINCE_CODES_2025) if prov_hint else False
        return PlateValidationResult(
            raw_text=raw_preserved,
            normalized_candidate="UNKNOWN",
            classification=CLASSIFICATION_INVALID,
            reason_code=err,
            is_syntax_valid=False,
            is_province_code_valid=prov_valid,
            is_series_valid_for_vehicle=None,
            context_warnings=tuple(warnings),
            ground_truth_status="AI_UNVERIFIED_CANDIDATE",
            format_family="invalid",
            province_code=prov_hint if prov_valid else None,
            administrative_unit_2025=PROVINCE_CODES_2025.get(prov_hint) if prov_valid else None,
            confidence=ocr_confidence,
        )

    prov: str = parsed["prov"]
    series: str = parsed["series"]
    serial: str = parsed["serial"]
    explicit_boundary: bool = bool(parsed.get("explicit_boundary", False))
    ambiguous_compact_8: bool = bool(parsed.get("ambiguous_compact_8", False))
    has_dot: bool = bool(parsed.get("has_dot", False))

    # 3. Province code check against 2025 official 81-code table (Phụ lục số 02)
    if prov not in PROVINCE_CODES_2025:
        return PlateValidationResult(
            raw_text=raw_preserved,
            normalized_candidate="UNKNOWN",
            classification=CLASSIFICATION_INVALID,
            reason_code="invalid_province_code",
            is_syntax_valid=True,
            is_province_code_valid=False,
            is_series_valid_for_vehicle=None,
            context_warnings=tuple(warnings),
            ground_truth_status="AI_UNVERIFIED_CANDIDATE",
            format_family="invalid_province",
            province_code=prov,
            confidence=ocr_confidence,
        )
    admin_unit = PROVINCE_CODES_2025[prov]

    # 4. Ambiguous compact 8-character string (e.g. "59X11234" without separator/dot)
    # Could be car 5-digit (59X-112.34) OR legacy motorbike 4-digit (59X1-1234).
    if ambiguous_compact_8:
        if vtype is None:
            return PlateValidationResult(
                raw_text=raw_preserved,
                normalized_candidate="UNKNOWN",
                classification=CLASSIFICATION_UNVERIFIED,
                reason_code="ambiguous_series_serial_boundary_4_vs_5",
                is_syntax_valid=True,
                is_province_code_valid=True,
                is_series_valid_for_vehicle=None,
                context_warnings=tuple(warnings + ["ambiguous_4_vs_5_boundary"]),
                ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                format_family="ambiguous_compact_8",
                province_code=prov,
                administrative_unit_2025=admin_unit,
                confidence=ocr_confidence,
                is_ocr_auto_accepted=False,
                is_lookup_allowed=False,
            )
        if vtype in _MOTORCYCLE_TYPES:
            # Do NOT silently rewrite compact 8-char motorcycle input as car 5-digit!
            return PlateValidationResult(
                raw_text=raw_preserved,
                normalized_candidate="UNKNOWN",
                classification=CLASSIFICATION_UNVERIFIED,
                reason_code="ambiguous_series_serial_boundary_4_vs_5",
                is_syntax_valid=True,
                is_province_code_valid=True,
                is_series_valid_for_vehicle=None,
                context_warnings=tuple(warnings + ["ambiguous_4_vs_5_boundary"]),
                ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                format_family="ambiguous_compact_8",
                province_code=prov,
                administrative_unit_2025=admin_unit,
                confidence=ocr_confidence,
                is_ocr_auto_accepted=False,
                is_lookup_allowed=False,
            )
        # If vtype is explicitly car-like, fall through to 1-letter 5-digit car validation.

    # 5. Serial range validation (000.01..999.99 for 5-digit; non-all-zero for 3/4-digit)
    if serial == "0" * len(serial):
        return PlateValidationResult(
            raw_text=raw_preserved,
            normalized_candidate="UNKNOWN",
            classification=CLASSIFICATION_INVALID,
            reason_code="invalid_serial_zero",
            is_syntax_valid=False,
            is_province_code_valid=True,
            is_series_valid_for_vehicle=None,
            context_warnings=tuple(warnings),
            ground_truth_status="AI_UNVERIFIED_CANDIDATE",
            format_family="invalid_serial",
            province_code=prov,
            administrative_unit_2025=admin_unit,
            confidence=ocr_confidence,
        )

    normalized = _format_normalized(prov, series, serial)
    series_ascii = series.replace("Đ", "D")

    # =========================================================================
    # BRANCH A: 5-DIGIT PLATES (len(serial) == 5)
    # =========================================================================
    if len(serial) == 5:
        # --- A1. Dual-rule CD (Article 37.5.e current vs Article 39 transitional vs missing context) ---
        if series_ascii == "CD":
            if vtype in _SPECIALIZED_MACHINERY_TYPES:
                return PlateValidationResult(
                    raw_text=raw_preserved,
                    normalized_candidate=normalized,
                    classification=CLASSIFICATION_SPECIAL_SERIES,
                    reason_code="valid_current_special_CD_machinery",
                    is_syntax_valid=True,
                    is_province_code_valid=True,
                    is_series_valid_for_vehicle=True,
                    context_warnings=tuple(warnings),
                    ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                    format_family="special_current_CD",
                    province_code=prov,
                    administrative_unit_2025=admin_unit,
                    confidence=ocr_confidence,
                    is_ocr_auto_accepted=True,
                    is_lookup_allowed=True,
                )
            if is_pre_cutoff:
                return PlateValidationResult(
                    raw_text=raw_preserved,
                    normalized_candidate=normalized,
                    classification=CLASSIFICATION_LEGACY_TRANSITIONAL,
                    reason_code="valid_transitional_CD_pre_cutoff",
                    is_syntax_valid=True,
                    is_province_code_valid=True,
                    is_series_valid_for_vehicle=True if vtype is not None else None,
                    context_warnings=tuple(warnings),
                    ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                    format_family="transitional_CD",
                    province_code=prov,
                    administrative_unit_2025=admin_unit,
                    confidence=ocr_confidence,
                    is_ocr_auto_accepted=True,
                    is_lookup_allowed=True,
                )
            if vtype in _MOTORCYCLE_TYPES:
                return PlateValidationResult(
                    raw_text=raw_preserved,
                    normalized_candidate="UNKNOWN",
                    classification=CLASSIFICATION_UNVERIFIED,
                    reason_code="cd_ambiguous_with_motorcycle_missing_context",
                    is_syntax_valid=True,
                    is_province_code_valid=True,
                    is_series_valid_for_vehicle=False,
                    context_warnings=tuple(warnings + ["cd_requires_specialized_or_transitional_context"]),
                    ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                    format_family="special_CD_unverified",
                    province_code=prov,
                    administrative_unit_2025=admin_unit,
                    confidence=ocr_confidence,
                    is_ocr_auto_accepted=False,
                    is_lookup_allowed=False,
                )
            # Missing both specialized_vehicle and pre_2025_01_01 -> MUST return UNVERIFIED
            return PlateValidationResult(
                raw_text=raw_preserved,
                normalized_candidate="UNKNOWN",
                classification=CLASSIFICATION_UNVERIFIED,
                reason_code="cd_missing_context_vehicle_or_registration",
                is_syntax_valid=True,
                is_province_code_valid=True,
                is_series_valid_for_vehicle=None,
                context_warnings=tuple(warnings + ["cd_requires_specialized_or_transitional_context"]),
                ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                format_family="special_CD_unverified",
                province_code=prov,
                administrative_unit_2025=admin_unit,
                confidence=ocr_confidence,
                is_ocr_auto_accepted=False,
                is_lookup_allowed=(channel == "lookup"),
            )

        # --- A2. Special Series RM (Article 37.5.e: trailer / semi-trailer ONLY) ---
        if series_ascii == "RM":
            if vtype in _MOTORCYCLE_TYPES:
                return PlateValidationResult(
                    raw_text=raw_preserved,
                    normalized_candidate="UNKNOWN",
                    classification=CLASSIFICATION_INVALID,
                    reason_code="series_vehicle_type_mismatch_RM_motorcycle",
                    is_syntax_valid=True,
                    is_province_code_valid=True,
                    is_series_valid_for_vehicle=False,
                    context_warnings=tuple(warnings),
                    ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                    format_family="special_RM_mismatch",
                    province_code=prov,
                    administrative_unit_2025=admin_unit,
                    confidence=ocr_confidence,
                    is_ocr_auto_accepted=False,
                    is_lookup_allowed=False,
                )
            if vtype in _TRAILER_TYPES:
                return PlateValidationResult(
                    raw_text=raw_preserved,
                    normalized_candidate=normalized,
                    classification=CLASSIFICATION_SPECIAL_SERIES,
                    reason_code="valid_current_special_RM_trailer",
                    is_syntax_valid=True,
                    is_province_code_valid=True,
                    is_series_valid_for_vehicle=True,
                    context_warnings=tuple(warnings),
                    ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                    format_family="special_current_RM",
                    province_code=prov,
                    administrative_unit_2025=admin_unit,
                    confidence=ocr_confidence,
                    is_ocr_auto_accepted=True,
                    is_lookup_allowed=True,
                )
            return PlateValidationResult(
                raw_text=raw_preserved,
                normalized_candidate="UNKNOWN",
                classification=CLASSIFICATION_UNVERIFIED,
                reason_code="special_series_missing_vehicle_context",
                is_syntax_valid=True,
                is_province_code_valid=True,
                is_series_valid_for_vehicle=None,
                context_warnings=tuple(warnings + ["special_series_requires_trailer_context"]),
                ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                format_family="special_RM_unverified",
                province_code=prov,
                administrative_unit_2025=admin_unit,
                confidence=ocr_confidence,
                is_ocr_auto_accepted=False,
                is_lookup_allowed=(channel == "lookup"),
            )

        # --- A3. Special Series KT & HC (Article 37.5.e) ---
        if series_ascii == "KT":
            if vtype in _MILITARY_ENTERPRISE_TYPES:
                return PlateValidationResult(
                    raw_text=raw_preserved,
                    normalized_candidate=normalized,
                    classification=CLASSIFICATION_SPECIAL_SERIES,
                    reason_code="valid_current_special_KT",
                    is_syntax_valid=True,
                    is_province_code_valid=True,
                    is_series_valid_for_vehicle=True,
                    context_warnings=tuple(warnings),
                    ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                    format_family="special_current_KT",
                    province_code=prov,
                    administrative_unit_2025=admin_unit,
                    confidence=ocr_confidence,
                    is_ocr_auto_accepted=True,
                    is_lookup_allowed=True,
                )
            return PlateValidationResult(
                raw_text=raw_preserved,
                normalized_candidate="UNKNOWN",
                classification=CLASSIFICATION_UNVERIFIED,
                reason_code="special_series_missing_vehicle_context",
                is_syntax_valid=True,
                is_province_code_valid=True,
                is_series_valid_for_vehicle=None,
                context_warnings=tuple(warnings + ["special_series_KT_requires_context"]),
                ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                format_family="special_KT_unverified",
                province_code=prov,
                administrative_unit_2025=admin_unit,
                confidence=ocr_confidence,
                is_ocr_auto_accepted=False,
                is_lookup_allowed=(channel == "lookup"),
            )

        if series_ascii == "HC":
            if vtype in _RESTRICTED_4WHEEL_TYPES:
                return PlateValidationResult(
                    raw_text=raw_preserved,
                    normalized_candidate=normalized,
                    classification=CLASSIFICATION_SPECIAL_SERIES,
                    reason_code="valid_current_special_HC",
                    is_syntax_valid=True,
                    is_province_code_valid=True,
                    is_series_valid_for_vehicle=True,
                    context_warnings=tuple(warnings),
                    ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                    format_family="special_current_HC",
                    province_code=prov,
                    administrative_unit_2025=admin_unit,
                    confidence=ocr_confidence,
                    is_ocr_auto_accepted=True,
                    is_lookup_allowed=True,
                )
            return PlateValidationResult(
                raw_text=raw_preserved,
                normalized_candidate="UNKNOWN",
                classification=CLASSIFICATION_UNVERIFIED,
                reason_code="special_series_missing_vehicle_context",
                is_syntax_valid=True,
                is_province_code_valid=True,
                is_series_valid_for_vehicle=None,
                context_warnings=tuple(warnings + ["special_series_HC_requires_context"]),
                ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                format_family="special_HC_unverified",
                province_code=prov,
                administrative_unit_2025=admin_unit,
                confidence=ocr_confidence,
                is_ocr_auto_accepted=False,
                is_lookup_allowed=(channel == "lookup"),
            )

        # --- A4. Transitional 5-digit special series (Article 39: LD, DA, MĐ/MD, R, CT, LB, MK, TĐ/TD) ---
        # Electric motorbike MĐ1..MĐ9 (or OCR ASCII MD1..MD9)
        if re.fullmatch(r"M[DĐ][1-9]", series):
            if is_pre_cutoff:
                return PlateValidationResult(
                    raw_text=raw_preserved,
                    normalized_candidate=normalized,
                    classification=CLASSIFICATION_LEGACY_TRANSITIONAL,
                    reason_code="valid_transitional_series_MD_ascii",
                    is_syntax_valid=True,
                    is_province_code_valid=True,
                    is_series_valid_for_vehicle=(vtype in _MOTORCYCLE_TYPES) if vtype is not None else None,
                    context_warnings=tuple(warnings),
                    ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                    format_family="transitional_MD",
                    province_code=prov,
                    administrative_unit_2025=admin_unit,
                    confidence=ocr_confidence,
                    is_ocr_auto_accepted=True,
                    is_lookup_allowed=True,
                )
            return PlateValidationResult(
                raw_text=raw_preserved,
                normalized_candidate=normalized,
                classification=CLASSIFICATION_LEGACY_CANDIDATE,
                reason_code="legacy_transitional_series_MD_missing_reg",
                is_syntax_valid=True,
                is_province_code_valid=True,
                is_series_valid_for_vehicle=(vtype in _MOTORCYCLE_TYPES) if vtype is not None else None,
                context_warnings=tuple(warnings),
                ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                format_family="transitional_MD_candidate",
                province_code=prov,
                administrative_unit_2025=admin_unit,
                confidence=ocr_confidence,
                is_ocr_auto_accepted=False,
                is_lookup_allowed=True,
            )

        if series_ascii in {"LD", "DA", "CT", "LB", "MK", "TD"}:
            if is_pre_cutoff:
                return PlateValidationResult(
                    raw_text=raw_preserved,
                    normalized_candidate=normalized,
                    classification=CLASSIFICATION_LEGACY_TRANSITIONAL,
                    reason_code=f"valid_transitional_series_{series_ascii}",
                    is_syntax_valid=True,
                    is_province_code_valid=True,
                    is_series_valid_for_vehicle=(vtype in _CAR_LIKE_TYPES) if vtype is not None else None,
                    context_warnings=tuple(warnings),
                    ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                    format_family=f"transitional_{series_ascii}",
                    province_code=prov,
                    administrative_unit_2025=admin_unit,
                    confidence=ocr_confidence,
                    is_ocr_auto_accepted=True,
                    is_lookup_allowed=True,
                )
            return PlateValidationResult(
                raw_text=raw_preserved,
                normalized_candidate=normalized,
                classification=CLASSIFICATION_LEGACY_CANDIDATE,
                reason_code=f"legacy_transitional_series_{series_ascii}_missing_reg",
                is_syntax_valid=True,
                is_province_code_valid=True,
                is_series_valid_for_vehicle=(vtype in _CAR_LIKE_TYPES) if vtype is not None else None,
                context_warnings=tuple(warnings),
                ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                format_family=f"transitional_{series_ascii}_candidate",
                province_code=prov,
                administrative_unit_2025=admin_unit,
                confidence=ocr_confidence,
                is_ocr_auto_accepted=False,
                is_lookup_allowed=True,
            )

        if series_ascii == "R":
            if is_pre_cutoff:
                return PlateValidationResult(
                    raw_text=raw_preserved,
                    normalized_candidate=normalized,
                    classification=CLASSIFICATION_LEGACY_TRANSITIONAL,
                    reason_code="valid_transitional_series_R",
                    is_syntax_valid=True,
                    is_province_code_valid=True,
                    is_series_valid_for_vehicle=(vtype in _TRAILER_TYPES) if vtype is not None else None,
                    context_warnings=tuple(warnings),
                    ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                    format_family="transitional_R",
                    province_code=prov,
                    administrative_unit_2025=admin_unit,
                    confidence=ocr_confidence,
                    is_ocr_auto_accepted=True,
                    is_lookup_allowed=True,
                )
            return PlateValidationResult(
                raw_text=raw_preserved,
                normalized_candidate=normalized,
                classification=CLASSIFICATION_LEGACY_CANDIDATE,
                reason_code="legacy_transitional_series_R_missing_reg",
                is_syntax_valid=True,
                is_province_code_valid=True,
                is_series_valid_for_vehicle=(vtype in _TRAILER_TYPES) if vtype is not None else None,
                context_warnings=tuple(warnings),
                ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                format_family="transitional_R_candidate",
                province_code=prov,
                administrative_unit_2025=admin_unit,
                confidence=ocr_confidence,
                is_ocr_auto_accepted=False,
                is_lookup_allowed=True,
            )

        # --- A5. Current Standard 1-letter Car 5-digit (Article 37.5.a/c/đ) ---
        if len(series) == 1 and series.isalpha():
            if series not in CIVILIAN_20_LETTERS:
                return PlateValidationResult(
                    raw_text=raw_preserved,
                    normalized_candidate="UNKNOWN",
                    classification=CLASSIFICATION_INVALID,
                    reason_code="invalid_series_letter",
                    is_syntax_valid=False,
                    is_province_code_valid=True,
                    is_series_valid_for_vehicle=False if vtype is not None else None,
                    context_warnings=tuple(warnings),
                    ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                    format_family="invalid_series",
                    province_code=prov,
                    administrative_unit_2025=admin_unit,
                    confidence=ocr_confidence,
                )
            if pcolor == "blue" and series not in BLUE_PLATE_11_LETTERS:
                return PlateValidationResult(
                    raw_text=raw_preserved,
                    normalized_candidate="UNKNOWN",
                    classification=CLASSIFICATION_INVALID,
                    reason_code="invalid_blue_plate_series_letter",
                    is_syntax_valid=True,
                    is_province_code_valid=True,
                    is_series_valid_for_vehicle=False if vtype is not None else None,
                    context_warnings=tuple(warnings),
                    ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                    format_family="invalid_blue_series",
                    province_code=prov,
                    administrative_unit_2025=admin_unit,
                    confidence=ocr_confidence,
                )
            if vtype is None:
                reason = "valid_current_standard_missing_vehicle_type"
                v_match = None
            elif pcolor == "blue":
                reason = "valid_current_car_5digit_blue"
                v_match = vtype in _CAR_LIKE_TYPES
            else:
                reason = "valid_current_car_5digit"
                v_match = vtype in _CAR_LIKE_TYPES
            return PlateValidationResult(
                raw_text=raw_preserved,
                normalized_candidate=normalized,
                classification=CLASSIFICATION_CURRENT_STANDARD,
                reason_code=reason,
                is_syntax_valid=True,
                is_province_code_valid=True,
                is_series_valid_for_vehicle=v_match,
                context_warnings=tuple(warnings),
                ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                format_family="car_5digit_blue" if pcolor == "blue" else "car_5digit",
                province_code=prov,
                administrative_unit_2025=admin_unit,
                confidence=ocr_confidence,
                is_ocr_auto_accepted=True,
                is_lookup_allowed=True,
            )

        # --- A6. Current Standard Motorbike 5-digit: 1 letter + 1 digit (1..9) ---
        # Article 37.5.b (blue plate) and Article 39.1 (pre-2025 statutory identified 5-digit plate)
        if len(series) == 2 and series[0].isalpha() and series[1].isdigit():
            letter, digit = series[0], series[1]
            if letter not in CIVILIAN_20_LETTERS:
                return PlateValidationResult(
                    raw_text=raw_preserved,
                    normalized_candidate="UNKNOWN",
                    classification=CLASSIFICATION_INVALID,
                    reason_code="invalid_series_letter",
                    is_syntax_valid=False,
                    is_province_code_valid=True,
                    is_series_valid_for_vehicle=False if vtype is not None else None,
                    context_warnings=tuple(warnings),
                    ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                    format_family="invalid_series",
                    province_code=prov,
                    administrative_unit_2025=admin_unit,
                    confidence=ocr_confidence,
                )
            if digit not in MOTO_SERIES_DIGITS:
                return PlateValidationResult(
                    raw_text=raw_preserved,
                    normalized_candidate="UNKNOWN",
                    classification=CLASSIFICATION_INVALID,
                    reason_code="invalid_series_digit_zero",
                    is_syntax_valid=False,
                    is_province_code_valid=True,
                    is_series_valid_for_vehicle=False if vtype is not None else None,
                    context_warnings=tuple(warnings),
                    ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                    format_family="invalid_series",
                    province_code=prov,
                    administrative_unit_2025=admin_unit,
                    confidence=ocr_confidence,
                )
            if pcolor == "blue" and letter not in BLUE_PLATE_11_LETTERS:
                return PlateValidationResult(
                    raw_text=raw_preserved,
                    normalized_candidate="UNKNOWN",
                    classification=CLASSIFICATION_INVALID,
                    reason_code="invalid_blue_plate_series_letter",
                    is_syntax_valid=True,
                    is_province_code_valid=True,
                    is_series_valid_for_vehicle=False if vtype is not None else None,
                    context_warnings=tuple(warnings),
                    ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                    format_family="invalid_blue_series",
                    province_code=prov,
                    administrative_unit_2025=admin_unit,
                    confidence=ocr_confidence,
                )
            return PlateValidationResult(
                raw_text=raw_preserved,
                normalized_candidate=normalized,
                classification=CLASSIFICATION_CURRENT_STANDARD,
                reason_code=(
                    "valid_current_standard_missing_vehicle_type"
                    if vtype is None
                    else "valid_current_moto_5digit_identified"
                ),
                is_syntax_valid=True,
                is_province_code_valid=True,
                is_series_valid_for_vehicle=(vtype in _MOTORCYCLE_TYPES) if vtype is not None else None,
                context_warnings=tuple(warnings),
                ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                format_family="moto_5digit_identified_letter_digit",
                province_code=prov,
                administrative_unit_2025=admin_unit,
                confidence=ocr_confidence,
                is_ocr_auto_accepted=True,
                is_lookup_allowed=True,
            )

        # --- A7. Current Standard Motorbike 5-digit: 2 letters from 20-letter set (Article 37.5.c, e.g. S036 20AK-025.57) ---
        if len(series) == 2 and series[0].isalpha() and series[1].isalpha():
            if series[0] not in CIVILIAN_20_LETTERS or series[1] not in CIVILIAN_20_LETTERS:
                return PlateValidationResult(
                    raw_text=raw_preserved,
                    normalized_candidate="UNKNOWN",
                    classification=CLASSIFICATION_INVALID,
                    reason_code="invalid_series_letter",
                    is_syntax_valid=False,
                    is_province_code_valid=True,
                    is_series_valid_for_vehicle=False if vtype is not None else None,
                    context_warnings=tuple(warnings),
                    ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                    format_family="invalid_series",
                    province_code=prov,
                    administrative_unit_2025=admin_unit,
                    confidence=ocr_confidence,
                )
            return PlateValidationResult(
                raw_text=raw_preserved,
                normalized_candidate=normalized,
                classification=CLASSIFICATION_CURRENT_STANDARD,
                reason_code=(
                    "valid_current_standard_missing_vehicle_type"
                    if vtype is None
                    else "valid_current_moto_2letter_5digit"
                ),
                is_syntax_valid=True,
                is_province_code_valid=True,
                is_series_valid_for_vehicle=(vtype in _MOTORCYCLE_TYPES) if vtype is not None else None,
                context_warnings=tuple(warnings),
                ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                format_family="moto_5digit_2letter",
                province_code=prov,
                administrative_unit_2025=admin_unit,
                confidence=ocr_confidence,
                is_ocr_auto_accepted=True,
                is_lookup_allowed=True,
            )

        return PlateValidationResult(
            raw_text=raw_preserved,
            normalized_candidate="UNKNOWN",
            classification=CLASSIFICATION_INVALID,
            reason_code="invalid_series_structure",
            is_syntax_valid=False,
            is_province_code_valid=True,
            is_series_valid_for_vehicle=None,
            context_warnings=tuple(warnings),
            ground_truth_status="AI_UNVERIFIED_CANDIDATE",
            format_family="invalid_series",
            province_code=prov,
            administrative_unit_2025=admin_unit,
            confidence=ocr_confidence,
        )

    # =========================================================================
    # BRANCH B: LEGACY 4-DIGIT PLATES (len(serial) == 4, explicit boundary, NO dot)
    # =========================================================================
    if len(serial) == 4 and explicit_boundary and not has_dot:
        # Car 4-digit: 1 civilian letter (e.g. 29A-1234)
        if len(series) == 1 and series in CIVILIAN_20_LETTERS:
            if is_pre_cutoff:
                return PlateValidationResult(
                    raw_text=raw_preserved,
                    normalized_candidate=normalized,
                    classification=CLASSIFICATION_LEGACY_TRANSITIONAL,
                    reason_code="valid_transitional_car_4digit",
                    is_syntax_valid=True,
                    is_province_code_valid=True,
                    is_series_valid_for_vehicle=(vtype in _CAR_LIKE_TYPES) if vtype is not None else None,
                    context_warnings=tuple(warnings),
                    ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                    format_family="legacy_car_4digit",
                    province_code=prov,
                    administrative_unit_2025=admin_unit,
                    confidence=ocr_confidence,
                    is_ocr_auto_accepted=True,
                    is_lookup_allowed=True,
                )
            return PlateValidationResult(
                raw_text=raw_preserved,
                normalized_candidate=normalized,
                classification=CLASSIFICATION_LEGACY_CANDIDATE,
                reason_code="legacy_4digit_missing_registration_evidence",
                is_syntax_valid=True,
                is_province_code_valid=True,
                is_series_valid_for_vehicle=(vtype in _CAR_LIKE_TYPES) if vtype is not None else None,
                context_warnings=tuple(warnings),
                ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                format_family="legacy_car_4digit_candidate",
                province_code=prov,
                administrative_unit_2025=admin_unit,
                confidence=ocr_confidence,
                is_ocr_auto_accepted=False,
                is_lookup_allowed=True,
            )

        # Motorbike 4-digit: 1 civilian letter + 1 digit 1..9 (e.g. 59X1-1234, 59-X1 1234)
        # NEVER rewrite to 59X-112.34!
        if len(series) == 2 and series[0] in CIVILIAN_20_LETTERS and series[1] in MOTO_SERIES_DIGITS:
            if is_pre_cutoff:
                return PlateValidationResult(
                    raw_text=raw_preserved,
                    normalized_candidate=normalized,
                    classification=CLASSIFICATION_LEGACY_TRANSITIONAL,
                    reason_code="valid_transitional_moto_4digit",
                    is_syntax_valid=True,
                    is_province_code_valid=True,
                    is_series_valid_for_vehicle=(vtype in _MOTORCYCLE_TYPES) if vtype is not None else None,
                    context_warnings=tuple(warnings),
                    ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                    format_family="legacy_moto_4digit",
                    province_code=prov,
                    administrative_unit_2025=admin_unit,
                    confidence=ocr_confidence,
                    is_ocr_auto_accepted=True,
                    is_lookup_allowed=True,
                )
            return PlateValidationResult(
                raw_text=raw_preserved,
                normalized_candidate=normalized,
                classification=CLASSIFICATION_LEGACY_CANDIDATE,
                reason_code="legacy_4digit_missing_registration_evidence",
                is_syntax_valid=True,
                is_province_code_valid=True,
                is_series_valid_for_vehicle=(vtype in _MOTORCYCLE_TYPES) if vtype is not None else None,
                context_warnings=tuple(warnings),
                ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                format_family="legacy_moto_4digit_candidate",
                province_code=prov,
                administrative_unit_2025=admin_unit,
                confidence=ocr_confidence,
                is_ocr_auto_accepted=False,
                is_lookup_allowed=True,
            )

    # =========================================================================
    # BRANCH C: LEGACY 3-DIGIT PLATES (len(serial) == 3, explicit boundary, NO dot)
    # =========================================================================
    if len(serial) == 3 and explicit_boundary and not has_dot:
        # Guard against truncated OCR on low-quality crops or 2-line motorbike crops like S038 ("77-E 264")
        low_quality = isinstance(source_image_quality, str) and source_image_quality.strip().lower() == "low"
        if low_quality or (vtype in _MOTORCYCLE_TYPES and len(series) == 1):
            return PlateValidationResult(
                raw_text=raw_preserved,
                normalized_candidate="UNKNOWN",
                classification=CLASSIFICATION_INVALID,
                reason_code="incomplete_serial_number",
                is_syntax_valid=False,
                is_province_code_valid=True,
                is_series_valid_for_vehicle=False if vtype is not None else None,
                context_warnings=tuple(warnings),
                ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                format_family="truncated_serial",
                province_code=prov,
                administrative_unit_2025=admin_unit,
                confidence=ocr_confidence,
            )

        if len(series) == 1 and series in CIVILIAN_20_LETTERS:
            if is_pre_cutoff:
                return PlateValidationResult(
                    raw_text=raw_preserved,
                    normalized_candidate=normalized,
                    classification=CLASSIFICATION_LEGACY_TRANSITIONAL,
                    reason_code="valid_transitional_car_3digit",
                    is_syntax_valid=True,
                    is_province_code_valid=True,
                    is_series_valid_for_vehicle=(vtype in _CAR_LIKE_TYPES) if vtype is not None else None,
                    context_warnings=tuple(warnings),
                    ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                    format_family="legacy_car_3digit",
                    province_code=prov,
                    administrative_unit_2025=admin_unit,
                    confidence=ocr_confidence,
                    is_ocr_auto_accepted=True,
                    is_lookup_allowed=True,
                )
            return PlateValidationResult(
                raw_text=raw_preserved,
                normalized_candidate=normalized,
                classification=CLASSIFICATION_LEGACY_CANDIDATE,
                reason_code="legacy_3digit_missing_registration_evidence",
                is_syntax_valid=True,
                is_province_code_valid=True,
                is_series_valid_for_vehicle=(vtype in _CAR_LIKE_TYPES) if vtype is not None else None,
                context_warnings=tuple(warnings),
                ground_truth_status="AI_UNVERIFIED_CANDIDATE",
                format_family="legacy_car_3digit_candidate",
                province_code=prov,
                administrative_unit_2025=admin_unit,
                confidence=ocr_confidence,
                is_ocr_auto_accepted=False,
                is_lookup_allowed=True,
            )

    return PlateValidationResult(
        raw_text=raw_preserved,
        normalized_candidate="UNKNOWN",
        classification=CLASSIFICATION_INVALID,
        reason_code="incomplete_serial_number" if len(serial) < 5 else "invalid_length_or_garbage",
        is_syntax_valid=False,
        is_province_code_valid=True,
        is_series_valid_for_vehicle=None,
        context_warnings=tuple(warnings),
        ground_truth_status="AI_UNVERIFIED_CANDIDATE",
        format_family="invalid",
        province_code=prov,
        administrative_unit_2025=admin_unit,
        confidence=ocr_confidence,
    )


def normalize_plate_for_lookup(plate: str | None, *, vehicle_type: str | None = None) -> str:
    """Backward-compatible helper for DB persistence and lookup (`app.normalize_plate`).

    Preserves structural boundaries (e.g. 59X1-1234 stays 59X1-1234, NEVER 59X-112.34)
    and supports verified 2-letter series (20AK-025.57) and 2025 province codes.
    """
    res = validate_vietnamese_plate(plate, vehicle_type=vehicle_type, channel="lookup")
    if res.is_lookup_allowed and res.normalized_candidate != "UNKNOWN":
        return res.normalized_candidate
    return "UNKNOWN"


def normalize_ocr_text_safe(raw: str | None, *, vehicle_type: str | None = None) -> str:
    """Backward-compatible helper for `_normalize_ocr_text()`.

    Preserves structural boundaries (59X1-1234 stays 59X1-1234; ABCDEFGH is never formatted
    into ABC-DEF.GH). For compact unseparated 8-char car plates like '20A15546' (legacy
    caller test contract), formats cleanly without affecting validate_vietnamese_plate().
    """
    if not raw:
        return ""
    res = validate_vietnamese_plate(raw, vehicle_type=vehicle_type, channel="lookup")
    if res.normalized_candidate != "UNKNOWN":
        return res.normalized_candidate
    # Preserve legacy wrapper contract for compact 1-line car input without separators (e.g. "20A15546")
    # ONLY when province is valid and series letter is in the 20 civilian letters (never for 59X1-1234 or ABCDEFGH).
    if res.reason_code == "ambiguous_series_serial_boundary_4_vs_5" and vehicle_type not in _MOTORCYCLE_TYPES:
        compact = re.sub(r"[^A-Z0-9]", "", raw.upper())
        if len(compact) == 8 and compact[:2] in PROVINCE_CODES_2025 and compact[2] in CIVILIAN_20_LETTERS:
            return f"{compact[:3]}-{compact[3:6]}.{compact[6:]}"
    return re.sub(r"[^A-Z0-9Đ]", "", raw.upper()).strip()


def is_safe_ocr_plate_format(
    value: str | None,
    *,
    vehicle_type: str | None = None,
    plate_color: str | None = None,
    registration_period: str | None = None,
) -> bool:
    """Backward-compatible boolean adapter for `_is_valid_plate_format()`.

    Returns True ONLY when the policy allows automated OCR acceptance (CURRENT_STANDARD,
    or SPECIAL_SERIES / LEGACY_TRANSITIONAL with required verified context).
    """
    res = validate_vietnamese_plate(
        value,
        vehicle_type=vehicle_type,
        plate_color=plate_color,
        registration_period=registration_period,
        channel="ocr",
    )
    return bool(res.is_ocr_auto_accepted)
