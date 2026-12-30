"""English operational diagnostics. Keep localised details in the UI."""
import re


def reason(error):
    text = str(error)
    if "Privacy & Security > Calendars" in text:
        return "Calendar access denied. Check System Settings > Privacy & Security > Calendars."
    if "Privacy & Security > Automation" in text or "(-1743)" in text:
        return "Automation access denied. Check System Settings > Privacy & Security > Automation."
    if "(-1712)" in text:
        return "Apple event timed out (-1712)."
    if "время ожидания" in text or "timed out" in text.lower():
        return "Operation timed out."
    if re.search(r"[А-Яа-яЁё]", text):
        code = re.search(r"(?<!\d)(?:-\d{4}|[45]\d\d)(?!\d)", text)
        return "Operation failed" + (f" ({code[0]})" if code else "") + ". See source details in Second Brain."
    return " ".join(text.split())[:500]
