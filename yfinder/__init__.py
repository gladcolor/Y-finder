"""Y-finder."""

from . import licensed as _licensed

_licensed.install_guard()  # no request ever goes to a domain in licensed.NO_FETCH_DOMAINS
