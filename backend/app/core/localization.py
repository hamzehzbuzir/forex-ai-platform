import re


AUTO_LOCALE = "auto"

_LOCALE_PATTERN = re.compile(
    r"^[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*$"
)


def normalize_locale(value: str) -> str:
    value = value.strip().replace("_", "-")

    if value.lower() == AUTO_LOCALE:
        return AUTO_LOCALE

    if not _LOCALE_PATTERN.fullmatch(value):
        raise ValueError(
            "Language must be 'auto' or a valid BCP-47 locale."
        )

    parts = value.split("-")
    normalized: list[str] = [parts[0].lower()]

    for part in parts[1:]:
        if len(part) == 4 and part.isalpha():
            normalized.append(part.title())

        elif len(part) == 2 and part.isalpha():
            normalized.append(part.upper())

        elif len(part) == 3 and part.isdigit():
            normalized.append(part)

        else:
            normalized.append(part.lower())

    return "-".join(normalized)
