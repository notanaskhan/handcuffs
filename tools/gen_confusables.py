"""Generate brain/hc/core/data/confusables.json from Unicode confusables.txt (UTS #39, pinned version).

    curl -o /tmp/confusables.txt https://www.unicode.org/Public/security/16.0.0/confusables.txt
    uv run python tools/gen_confusables.py /tmp/confusables.txt

Keeps single non-ASCII code points whose prototype is a single ASCII letter or digit (what keyword matching
needs; ASCII-to-ASCII entries such as 1 -> l are skipped). Latin small capitals, which confusables.txt does
not list, are added from SUPPLEMENT.
The input file is data only; nothing in it is executed.
"""

import hashlib
import json
import sys
from pathlib import Path

VERSION = "16.0.0"
SHA256 = "95bd0aad6dced5ebc63436f459c06ab21a8d107cd842fb57f5c3a1e91bca8611"
SUPPLEMENT = dict(zip("ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘʀꜱᴛᴜᴠᴡʏᴢ", "abcdefghijklmnoprstuvwyz", strict=True))
OUT = Path(__file__).parents[1] / "brain/hc/core/data/confusables.json"


def main(path: str) -> int:
    raw = Path(path).read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA256:
        print(f"refusing: {path} is not confusables.txt {VERSION} (sha256 mismatch)")
        return 1
    table: dict[str, str] = {}
    for line in raw.decode("utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        source, target, _ = (part.strip() for part in line.split(";"))
        src = source.split()
        dst = "".join(chr(int(cp, 16)) for cp in target.split())
        if len(src) == 1 and len(dst) == 1 and dst.isascii() and dst.isalnum():
            char = chr(int(src[0], 16))
            if not char.isascii():
                table[char] = dst
    for char, dst in SUPPLEMENT.items():
        table.setdefault(char, dst)
    OUT.write_text(json.dumps({"version": VERSION, "map": dict(sorted(table.items()))}, ensure_ascii=False,
                              separators=(",", ":"), sort_keys=True) + "\n", encoding="utf-8")  # fmt: skip
    print(f"wrote {len(table)} mappings to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
