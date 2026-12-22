"""Unicode's confusables mapping (UTS #39 § 4, version 18.0.0), pinned in the package (F192 D6, ADR 0061).

`load()` reads `hc/safety/unicode/confusables.txt` and its sidecar `confusables.pin.toml` through
importlib.resources (never the network: no urllib, http, socket or subprocess here, guardrail) and refuses
with RulesError, which a session maps to exit 10 at start, when:
- the file is missing, or its SHA-256 or size differs from SHA256 / SIZE;
- the sidecar's version, sha256 or bytes differ from VERSION / SHA256 / SIZE;
- the header's `# Version: 18.0.0` line is missing or names another version;
- any data line is not `<src> ;\t<target> ;\tMA\t# ...` (one source code point, one or more target code
  points, uppercase hex, no surrogate, no repeated source), or the `# total: N` line disagrees with the
  number of data lines. `MA` is the only type the 18.0.0 file holds (checked when it was pinned).
The mapping is built once per process (functools.cache). The data is Unicode 18.0.0 while the interpreter's
`unicodedata` is older (16.0.0 for Python 3.14): lines for code points Python can't see are kept, and a name
holding one is refused before it is compared (scrub_name: `Cn`), so the gap fails closed.
"""

import functools
import hashlib
import importlib.resources
import re
import tomllib
from collections.abc import Mapping
from types import MappingProxyType

from hc.safety.rule_error import RulesError

VERSION = "18.0.0"
SHA256 = "6ed3ee967c9dfdf6677d563c9985182fbc50a2efb7d6059cd57b2e2ce18f5b92"
SIZE = 763128
SOURCE = "https://www.unicode.org/Public/18.0.0/security/confusables.txt"
HEADER = f"# Version: {VERSION}"
HEADER_LINES = 12  # the version line sits in the file's leading comment block
_PACKAGE, _DATA, _PIN = "hc.safety.unicode", "confusables.txt", "confusables.pin.toml"
_CP = r"[0-9A-F]{4,6}"
_LINE = re.compile(rf"({_CP}) ;\t({_CP}(?: {_CP})*) ;\tMA\t#.*")
_TOTAL = re.compile(r"# total: ([0-9]{1,7})")
_PIN_KEYS = frozenset({"version", "source", "retrieved", "bytes", "sha256", "licence"})


def _read_bytes() -> bytes:
    return importlib.resources.files(_PACKAGE).joinpath(_DATA).read_bytes()


def _read_pin() -> str:
    return importlib.resources.files(_PACKAGE).joinpath(_PIN).read_text(encoding="utf-8")


def _char(hex_text: str) -> str:
    code = int(hex_text, 16)
    if code > 0x10FFFF or 0xD800 <= code <= 0xDFFF:
        raise RulesError("confusables data holds a code point outside Unicode scalar values")
    return chr(code)


def check_pin(text: str) -> None:
    """The sidecar must name exactly this pin (version, size and checksum)."""
    try:
        pin = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        raise RulesError("confusables pin file is not valid TOML") from None
    if set(pin) != _PIN_KEYS:
        raise RulesError(f"confusables pin file must have exactly {sorted(_PIN_KEYS)}")
    if (
        pin["version"] != VERSION
        or pin["sha256"] != SHA256
        or pin["bytes"] != SIZE
        or pin["source"] != SOURCE
    ):
        raise RulesError("confusables pin file does not match the pinned version, size or checksum")


def parse_data(data: bytes) -> dict[str, str]:
    """The source -> prototype mapping of a byte-exact pinned file, or RulesError."""
    if len(data) != SIZE or hashlib.sha256(data).hexdigest() != SHA256:
        raise RulesError("confusables data does not match its pinned SHA-256")
    try:
        lines = data.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        raise RulesError("confusables data is not UTF-8") from None
    if HEADER not in lines[:HEADER_LINES]:
        raise RulesError(f"confusables data must carry {HEADER!r} in its header")
    mapping: dict[str, str] = {}
    total: int | None = None
    for line in lines:
        if not line or line.startswith("#"):
            found = _TOTAL.fullmatch(line)
            total = int(found.group(1)) if found else total
            continue
        match = _LINE.fullmatch(line)
        if match is None:
            raise RulesError("confusables data holds a line that is not `src ; target ; MA`")
        src = _char(match.group(1))
        if src in mapping:
            raise RulesError("confusables data maps one code point twice")
        mapping[src] = "".join(_char(h) for h in match.group(2).split(" "))
    if total != len(mapping):
        raise RulesError("confusables data's total line disagrees with its data lines")
    return mapping


@functools.cache
def load() -> Mapping[str, str]:
    """The pinned mapping, checked (RulesError on a missing, edited or other-version file or sidecar)."""
    try:
        data, pin = _read_bytes(), _read_pin()
    except OSError:
        raise RulesError("confusables data or its pin file is missing") from None
    check_pin(pin)
    return MappingProxyType(parse_data(data))
