"""F106 (docs/sprints/F106.md § 2.0): the only way tests run app/Support/sign.sh, sign-check.sh and make-dev-
identity.sh. Every run is isolated: a temp conf, HC_SIGN_TEST_ROOT, a fake `security` (and a fake
`codesign` unless a test ad hoc signs with the real one), HOME and TMPDIR under tmp_path. No test ever
reaches a keychain: the scripts refuse HC_SECURITY without a test root and refuse a test root without
HC_SECURITY."""

import os
import plistlib
import subprocess
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).parents[3]
SUPPORT = ROOT / "app/Support"
SIGN = SUPPORT / "sign.sh"
SIGN_CHECK = SUPPORT / "sign-check.sh"
MAKE_IDENTITY = SUPPORT / "make-dev-identity.sh"
LIB = SUPPORT / "signing-lib.sh"
ENTITLEMENTS = SUPPORT / "HCMenuBar.entitlements"
CLIENT_ENTITLEMENTS = SUPPORT / "HCClient.entitlements"  # ADR 0085: hc-client's own (calendars, contacts)

NAME = "handcuffs dev"
SHA1 = "568166E17F46563BF77A9D89870C49B1A468115E"  # the probe's certificate hash, as find-identity prints it
BUNDLE_ID = "dev.handcuffs.app"
# Verbatim shape of `codesign -d -r-` stdout for a self-signed leaf (builder probe 2026-12-21, macOS 27.2.1,
# docs/sprints/F106.md § 0): no "# " prefix, hash in lower case. Only the identifier is ours.
STABLE_DR = f'designated => identifier "{BUNDLE_ID}" and certificate leaf = H"{SHA1.lower()}"'
CLIENT_ID = BUNDLE_ID.rsplit(".", 1)[0] + ".client"  # sign.sh: the app's prefix + .client (F159)
CLIENT_DR = f'designated => identifier "{CLIENT_ID}" and certificate leaf = H"{SHA1.lower()}"'
CDHASH_DR = '# designated => cdhash H"1fef3971d548b15f29804dda2294106e4e016278"'
RUNTIME_FLAGS = "CodeDirectory v=20500 size=272 flags=0x10000(runtime) hashes=2+3 location=embedded"
ADHOC_FLAGS = "CodeDirectory v=20500 size=272 flags=0x10002(adhoc,runtime) hashes=2+3 location=embedded"


def listing(*rows: tuple[str, str, str]) -> str:
    """A `security find-identity -p codesigning` listing; rows are (hash, name, suffix)."""
    lines = ["", "Policy: Code Signing", "  Matching identities"]
    for i, (sha, name, suffix) in enumerate(rows, 1):
        lines.append(f'  {i}) {sha} "{name}"' + (f" ({suffix})" if suffix else ""))
    lines += [
        f"     {len(rows)} identities found",
        "",
        "  Valid identities only",
        "     0 valid identities found",
    ]
    return "\n".join(lines) + "\n"


ONE = listing((SHA1, NAME, "CSSMERR_TP_NOT_TRUSTED"))


@dataclass
class Fakes:
    tmp: Path
    security: Path
    codesign: Path
    security_log: Path
    codesign_log: Path
    identities: Path
    build_root: Path
    home: Path
    tmpdir: Path

    def set_identities(self, text: str) -> None:
        self.identities.write_text(text)

    def set_codesign(
        self,
        dr: str = STABLE_DR,
        flags: str = RUNTIME_FLAGS,
        entitlements: Path | None = ENTITLEMENTS,
        client_entitlements: Path = CLIENT_ENTITLEMENTS,
        authority: str = NAME,
        sign_code: int = 0,
        verify_code: int = 0,
        dr_code: int = 0,
    ) -> None:
        (self.tmp / "fake-dr.txt").write_text(dr + "\n" if dr else "")
        (self.tmp / "fake-flags.txt").write_text(flags + "\n")
        ent = self.tmp / "fake-ent.plist"
        if entitlements is None:
            ent.write_text("")
        else:
            ent.write_bytes(entitlements.read_bytes())
        (self.tmp / "fake-client-ent.plist").write_bytes(client_entitlements.read_bytes())
        (self.tmp / "fake-client-dr.txt").write_text(CLIENT_DR + "\n")
        (self.tmp / "fake-codes.txt").write_text(f"{sign_code} {verify_code} {dr_code} {authority}\n")


def install(tmp: Path) -> Fakes:
    """Writes the fake tools into tmp. They log argv (one line per call) and env, and touch nothing else."""
    home, tmpdir, build_root = tmp / "home", tmp / "tmp", tmp / "build"
    for d in (home, tmpdir, build_root):
        d.mkdir(parents=True, exist_ok=True)
    security, codesign = tmp / "fake-security", tmp / "fake-codesign"
    slog, clog, ids = tmp / "security.log", tmp / "codesign.log", tmp / "identities.txt"
    ids.write_text(ONE)
    security.write_text(
        "#!/bin/sh\n"
        f'printf "%s\\n" "$*" >> "{slog}"\n'
        f'env >> "{tmp}/security.env"\n'
        'case "$1" in\n'
        f'  find-identity) cat "{ids}" ;;\n'
        f'  import) [ -n "$HC_FAKE_IMPORT_SLEEP" ] && sleep "$HC_FAKE_IMPORT_SLEEP"\n'
        f'    mkdir -p "{tmp}/seen"; cp "$2" "{tmp}/seen/id.p12"\n'
        f'    /usr/bin/stat -f "%Lp %N" "$(dirname "$2")" > "{tmp}/seen/dir.txt"\n'
        f'    [ -f "{tmp}/identities.after" ] && cp "{tmp}/identities.after" "{ids}"\n'
        '    exit "${HC_FAKE_IMPORT_CODE:-0}" ;;\n'
        "  *) exit 64 ;;\n"
        "esac\n"
    )
    codesign.write_text(
        "#!/bin/bash\n"
        f'printf "%s\\n" "$*" >> "{clog}"\n'
        f'read -r sign_code verify_code dr_code authority < "{tmp}/fake-codes.txt"\n'
        'for a in "$@"; do [ "$a" = "--verify" ] && exit "$verify_code"; done\n'
        'last="${!#}"\n'
        'case " $* " in\n'
        f'  *" -r- "*) echo "Executable=$last" >&2\n'
        f'    case "$last" in */hc-client) cat "{tmp}/fake-client-dr.txt" ;;\n'
        f'    *) cat "{tmp}/fake-dr.txt" ;; esac; exit "$dr_code" ;;\n'
        # ADR 0085: hc-client's entitlements answer from their own file
        f'  *" --entitlements - "*) case "$last" in */hc-client) cat "{tmp}/fake-client-ent.plist" ;;\n'
        f'    *) cat "{tmp}/fake-ent.plist" ;; esac; exit 0 ;;\n'
        f'  *" -dv "*|*" -dvv "*) echo "Executable=$last" >&2; cat "{tmp}/fake-flags.txt" >&2\n'
        '    [ "$authority" = "-" ] || echo "Authority=$authority" >&2\n'
        '    echo "TeamIdentifier=not set" >&2; exit 0 ;;\n'
        "esac\n"
        # signing: the mode must already be in the plist (F101 M28)
        f'/usr/bin/plutil -extract HCSigningMode raw "$last/Contents/Info.plist" >> "{clog}"\n'
        'exit "$sign_code"\n'
    )
    security.chmod(0o755)
    codesign.chmod(0o755)
    fakes = Fakes(tmp, security, codesign, slog, clog, ids, build_root, home, tmpdir)
    fakes.set_codesign()
    return fakes


def openssl_wrapper(tmp: Path) -> Path:
    """HC_OPENSSL for T7: logs argv, copies the -keyout file aside after `req`, then is the real openssl."""
    path, log, seen = tmp / "fake-openssl", tmp / "openssl.log", tmp / "seen"
    path.write_text(
        "#!/bin/bash\n"
        f'printf "%s\\n" "$*" >> "{log}"\n'
        '/usr/bin/openssl "$@"; code=$?\n'
        'if [ "$1" = req ]; then prev=""; for a in "$@"; do\n'
        f'  [ "$prev" = -keyout ] && mkdir -p "{seen}" && cp "$a" "{seen}/key.pem"; prev="$a"; done; fi\n'
        "exit $code\n"
    )
    path.chmod(0o755)
    return path


def bundle(
    parent: Path, name: str = "handcuffs-dev.app", mode: str = "", exe: bytes = b"one", **extra: object
) -> Path:
    app = parent / name
    (app / "Contents/MacOS").mkdir(parents=True, exist_ok=True)
    info: dict[str, object] = {
        "CFBundleIdentifier": BUNDLE_ID,
        "CFBundleExecutable": "HCMenuBar",
        "HCSigningMode": mode,
        **extra,
    }
    (app / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
    (app / "Contents/MacOS/HCMenuBar").write_bytes(exe)
    return app


def run(
    script: Path,
    fakes: Fakes,
    args: list[str],
    conf: str | None = f"mode=self-signed:{NAME}\nnotarize=off\n",
    env: dict[str, str] | None = None,
    real_codesign: bool = False,
    stdin: str | None = None,
    timeout: float = 60,
) -> subprocess.CompletedProcess[str]:
    """Runs a signing script fully isolated (§ 2.0). `env` adds or overrides variables."""
    conf_path = fakes.tmp / "signing.conf"
    if conf is not None:
        conf_path.write_text(conf)
    elif conf_path.exists():
        conf_path.unlink()
    full = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(fakes.home),
        "TMPDIR": str(fakes.tmpdir),
        "LC_ALL": "en_US.UTF-8",
        "HC_SIGNING_CONF": str(conf_path),
        "HC_SIGN_TEST_ROOT": str(fakes.build_root),
        "HC_SECURITY": str(fakes.security),
        "HC_CODESIGN": "/usr/bin/codesign" if real_codesign else str(fakes.codesign),
        **(env or {}),
    }
    return subprocess.run(
        ["/bin/bash", str(script), *args],
        env=full,
        input=stdin,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def run_outside_test_root(
    script: Path, args: list[str], tmp: Path, env: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    """The F101 exception (§ 2.0): no test root, adhoc only, no HC_SECURITY/HC_OPENSSL. Ad hoc never calls
    `security`; the assertions keep it that way."""
    assert env.get("HC_SIGNING_MODE") == "adhoc"
    assert "HC_SECURITY" not in env and "HC_OPENSSL" not in env and "HC_SIGN_TEST_ROOT" not in env
    full = {"PATH": "/usr/bin:/bin", "HOME": str(tmp), "TMPDIR": str(tmp), **env}
    return subprocess.run(
        ["/bin/bash", str(script), *args], env=full, capture_output=True, text=True, timeout=60
    )


def lib_call(
    fakes: Fakes, snippet: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Sources signing-lib.sh and runs a snippet (pure functions; the fakes stand in for every tool)."""
    full = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(fakes.home),
        "TMPDIR": str(fakes.tmpdir),
        "HC_SIGN_TEST_ROOT": str(fakes.build_root),
        "HC_SECURITY": str(fakes.security),
        **(env or {}),
    }
    for key in [k for k, v in full.items() if v == ""]:
        del full[key]
    return subprocess.run(
        ["/bin/bash", "-c", f'. "{LIB}"\n{snippet}'],
        env=full,
        capture_output=True,
        text=True,
        timeout=30,
    )


def tree_bytes(path: Path) -> dict[str, bytes]:
    return {str(p.relative_to(path)): p.read_bytes() for p in sorted(path.rglob("*")) if p.is_file()} | {
        "__dirs__": "\n".join(sorted(str(p) for p in path.rglob("*") if p.is_dir())).encode()
    }


def env_without(*names: str) -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k not in names}
