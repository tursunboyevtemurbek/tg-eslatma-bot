"""O'zbek tilidagi vaqt va eslatma matnini tahlil qilish moduli."""

from dataclasses import dataclass
from datetime import datetime, timedelta
import re

_APOSTROPHES_RE = re.compile(r"['’‘`ʻʼ]")
_NON_WORD_RE = re.compile(r"[^a-z0-9\s]")
_MULTI_SPACE_RE = re.compile(r"\s+")


def fold_for_match(text: str) -> str:
    """1-ga-1 uzunlikni saqlagan holda moslashtirish uchun normallashtiradi (masalan, ı -> i)."""
    return text.replace("ı", "i").replace("İ", "i").lower()


def _fold_ack(text: str) -> str:
    """Tasdiq xabarlarini tekshirish uchun apostroflarni olib tashlab normallashtiradi."""
    return _APOSTROPHES_RE.sub("", fold_for_match(text))


ACK_PHRASES = frozenset(
    {
        "hop rahmat",
        "hop raxmat",
        "xop rahmat",
        "xop raxmat",
        "rahmat",
        "raxmat",
        "katta rahmat",
        "kotta rahmat",
        "rahmat kattakon",
        "hop",
        "xop",
        "ok",
        "bajarildi",
        "qildim",
        "boldi",
        "tushundim",
        "toxtat",
        "toxta",
    }
)


def is_ack_message(text: str, require_strong_ack: bool = False) -> bool:
    """Foydalanuvchi eslatmani tasdiqlab to'xtatishni so'rayaptimi?"""
    cleaned = _NON_WORD_RE.sub(" ", _fold_ack(text))
    cleaned = _MULTI_SPACE_RE.sub(" ", cleaned).strip()
    if not cleaned:
        return False

    if require_strong_ack:
        return cleaned in {
            "hop rahmat",
            "hop raxmat",
            "xop rahmat",
            "xop raxmat",
        }

    if cleaned in ACK_PHRASES:
        return True

    # Masalan: "hop rahmat aka", "hop rahmat bot"
    return any(
        cleaned.startswith(prefix + " ")
        for prefix in ("hop rahmat", "hop raxmat", "xop rahmat", "xop raxmat")
    )


@dataclass(frozen=True)
class ParsedReminder:
    remind_at: datetime
    task_text: str


# 1) Nisbiy vaqt: "15 minutdan keyin", "2 soatdan keyin", "30 soniyadan keyin"
_RELATIVE_RE = re.compile(
    r"(?<!\d)(\d{1,4})\s*"
    r"(sekund|soniya|sek|minut|daqiqa|min|soat)"
    r"(?:dan)?\s*(?:keyin|so['’‘`ʻʼ]?ng)\b(?:\s*da)?",
    re.IGNORECASE,
)

# 2) Aniq sana + vaqt: "25.12 14:30", "25.12.2026 soat 14:30 da", "2026-12-25 09:00"
_DATE_TIME_RE = re.compile(
    r"(?:(\d{4})-(\d{1,2})-(\d{1,2})|(\d{1,2})[./](\d{1,2})(?:[./](\d{4}))?)"
    r"\s*(?:kuni\s*)?(?:soat\s*)?"
    r"(\d{1,2})[:.](\d{2})(?:\s*da)?\b",
    re.IGNORECASE,
)

# 3) Kun so'zi + vaqt: "ertaga 09:00", "bugun soat 18 da", "indinga 10:30"
_DAY_WORD_TIME_RE = re.compile(
    r"\b(bugun|ertaga|indinga|indin)\b"
    r"(?:\s*kuni)?\s*(?:soat\s*)?"
    r"(\d{1,2})(?:[:.](\d{2}))?(?:\s*da)?\b",
    re.IGNORECASE,
)

# 4) Soat:daqiqa: "soat 15:30 da", "15:30"
_TIME_COLON_RE = re.compile(
    r"(?:\bsoat\s+)?(?<!\d)(\d{1,2}):(\d{2})(?:\s*da)?\b",
    re.IGNORECASE,
)

# 5) Faqat soat: "soat 15 da", "soat 9", "15 da"
_TIME_HOUR_ONLY_RE = re.compile(
    r"(?:\bsoat\s+(\d{1,2})(?:\s*da)?\b|\b(\d{1,2})\s+da\b)",
    re.IGNORECASE,
)

_LEADING_FILLERS_RE = re.compile(
    r"^(?:menga|meni|iltimos|shuni|shu ishni|shu)\s+",
    re.IGNORECASE,
)
_TRAILING_FILLERS_RE = re.compile(
    r"\s+(?:haqida\s+)?(?:eslatib\s+qo['’‘`ʻʼ]?y(?:gin|ing)?|etib\s+qo['’‘`ʻʼ]?y(?:gin|ing)?|"
    r"aytib\s+qo['’‘`ʻʼ]?y(?:gin|ing)?|eslat(?:gin|ing)?|deb)$",
    re.IGNORECASE,
)


def _clean_task_text(original: str, match_span: tuple[int, int]) -> str:
    start, end = match_span
    raw_rem = (original[:start] + " " + original[end:]).strip()
    raw_rem = _MULTI_SPACE_RE.sub(" ", raw_rem).strip(" ,.-:;")
    if not raw_rem:
        return ""

    # Bo'shliq va qo'shimcha so'zlarni ehtiyotkorlik bilan tozalash (lekin asl imloni saqlab)
    # Moslashtirish uchun vaqtincha folded ko'rinishdan tekshiramiz
    candidate = raw_rem
    for _ in range(3):
        folded = fold_for_match(candidate)
        m = _LEADING_FILLERS_RE.match(folded)
        if m:
            candidate = candidate[m.end() :].strip(" ,.-:;")
            continue
        m = _TRAILING_FILLERS_RE.search(folded)
        if m:
            candidate = candidate[: m.start()].strip(" ,.-:;")
            continue
        break

    # "ni" qo'shimchasi oxirida qolib ketgan bo'lsa ham matnni buzmaymiz
    return candidate if candidate else raw_rem


def _build_local_dt(
    year: int, month: int, day: int, hour: int, minute: int, tz
) -> datetime | None:
    try:
        return datetime(year, month, day, hour, minute, 0, tzinfo=tz)
    except ValueError:
        return None


def parse_reminder_input(raw_text: str, now: datetime) -> ParsedReminder | None:
    """Foydalanuvchi xabaridan vaqt va eslatma matnini ajratib oladi."""
    text = raw_text.strip()
    if not text:
        return None

    folded = fold_for_match(text)
    tz = now.tzinfo

    # 1. Nisbiy vaqt
    m = _RELATIVE_RE.search(folded)
    if m:
        amount = int(m.group(1))
        unit = m.group(2)
        if amount <= 0:
            return None
        if unit in ("sekund", "soniya", "sek"):
            delta = timedelta(seconds=amount)
        elif unit in ("minut", "daqiqa", "min"):
            delta = timedelta(minutes=amount)
        else:
            delta = timedelta(hours=amount)
        remind_at = (now + delta).replace(microsecond=0)
        return ParsedReminder(
            remind_at=remind_at,
            task_text=_clean_task_text(text, m.span()),
        )

    # 2. Aniq sana + vaqt
    m = _DATE_TIME_RE.search(folded)
    if m:
        if m.group(1):
            year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        else:
            day, month = int(m.group(4)), int(m.group(5))
            year = int(m.group(6)) if m.group(6) else now.year
        hour, minute = int(m.group(7)), int(m.group(8))
        dt = _build_local_dt(year, month, day, hour, minute, tz)
        if dt is None:
            return None
        if not m.group(6) and not m.group(1) and dt <= now:
            dt = _build_local_dt(year + 1, month, day, hour, minute, tz)
            if dt is None:
                return None
        return ParsedReminder(
            remind_at=dt,
            task_text=_clean_task_text(text, m.span()),
        )

    # 3. Bugun / Ertaga / Indinga + vaqt
    m = _DAY_WORD_TIME_RE.search(folded)
    if m:
        day_word = m.group(1)
        hour = int(m.group(2))
        minute = int(m.group(3)) if m.group(3) else 0
        offset_days = {"bugun": 0, "ertaga": 1, "indin": 2, "indinga": 2}[day_word]
        target_date = (now + timedelta(days=offset_days)).date()
        dt = _build_local_dt(
            target_date.year, target_date.month, target_date.day, hour, minute, tz
        )
        if dt is None:
            return None
        return ParsedReminder(
            remind_at=dt,
            task_text=_clean_task_text(text, m.span()),
        )

    # 4. HH:MM
    m = _TIME_COLON_RE.search(folded)
    if m:
        hour, minute = int(m.group(1)), int(m.group(2))
        dt = _build_local_dt(now.year, now.month, now.day, hour, minute, tz)
        if dt is None:
            return None
        if dt <= now:
            dt += timedelta(days=1)
        return ParsedReminder(
            remind_at=dt,
            task_text=_clean_task_text(text, m.span()),
        )

    # 5. "soat 15 da" yoki "15 da"
    m = _TIME_HOUR_ONLY_RE.search(folded)
    if m:
        hour_str = m.group(1) or m.group(2)
        hour = int(hour_str)
        dt = _build_local_dt(now.year, now.month, now.day, hour, 0, tz)
        if dt is None:
            return None
        if dt <= now:
            dt += timedelta(days=1)
        return ParsedReminder(
            remind_at=dt,
            task_text=_clean_task_text(text, m.span()),
        )

    return None
