import re
import unicodedata

from num2words import num2words

from .schemas import Settings


def has_words(text: str) -> bool:
    return any(character.isalnum() for character in text)


def normalize(text: str, settings: Settings) -> str:
    text = unicodedata.normalize("NFKC", text)
    if settings.skip_code:
        text = re.sub(r"```[\s\S]*?```|`[^`]*`", " ", text)
    if settings.skip_links:
        text = re.sub(r"https?://\S+|www\.\S+|[\w.+-]+@[\w.-]+\.[a-zA-Z]+", " ", text)
    text = re.sub(r"(?m)^\s*(?:[-*#>]\s+|\d+[.)]\s+)", "", text)
    text = "".join(c for c in text if unicodedata.category(c) not in {"So", "Cs", "Cc"} or c in "\n\t")
    for source, target in settings.dictionary.items():
        if source:
            text = text.replace(source, target)
    if settings.normalize_numbers:
        text = re.sub(
            r"\d+(?:[.,]\d+)?", lambda m: num2words(m[0].replace(",", "."), lang=settings.language), text
        )
        text = text.replace("%", " процентов" if settings.language == "ru" else " percent")
        for symbol, word in {"₽": " рублей", "$": " dollars", "€": " евро"}.items():
            text = text.replace(symbol, word)
    return re.sub(r"[ \t]+", " ", text).strip()
