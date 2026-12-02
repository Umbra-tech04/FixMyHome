import re

# The language switcher puts a CSRF token on every page, freshly masked on each render: K3 comparisons skip its value.
_CSRF_VALUE = re.compile(rb'(name="csrfmiddlewaretoken" value=")[^"]+')


def without_csrf_token(content: bytes) -> bytes:
    return _CSRF_VALUE.sub(rb"\1", content)
