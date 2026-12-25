"""Values in the words a person would use for them."""


def twelve_hour(time: str) -> str:
    """ "16:00" as "4:00 pm". The minutes are always said, so the hour is never a bare number."""
    hour, minutes = time.split(":")
    half = "am" if int(hour) < 12 else "pm"
    return f"{int(hour) % 12 or 12}:{minutes} {half}"


def people(count: int) -> str:
    return "only you" if count == 1 else f"{count} people, including you"
