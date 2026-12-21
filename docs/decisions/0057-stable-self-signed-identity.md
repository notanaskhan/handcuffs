# 0057 — A stable self-signed signing identity keeps privacy grants across rebuilds

**Status:** accepted (F106, 2026-12-21). This is the ADR that features.json calls "ADR 0007" (that number is taken).
Contract: `docs/sprints/F106.md`.

## Context

macOS remembers a privacy grant (Accessibility, Microphone, Input Monitoring) by recording the app's **designated
requirement** (DR). Each later launch must satisfy that DR. Apple TN3127 *Inside Code Signing: Requirements*
(https://developer.apple.com/documentation/technotes/tn3127-inside-code-signing-requirements) says ad hoc signed
code "has a DR but it's tied to that specific version of the code".

Until now `make app-dev` signed ad hoc. An ad hoc DR is a list of `cdhash H"…"` terms, so every rebuild produced a
different DR, and **ad hoc re-signing reset the TCC grants on every rebuild**. The human had to re-grant
Accessibility, Microphone and Input Monitoring each time. The same applies to every user update of an ad hoc
release, which matters because v1.0 ships without a Developer ID (launch.md L27).

What else we checked:
- **TN2206** *macOS Code Signing In Depth* (https://developer.apple.com/library/archive/technotes/tn2206/_index.html):
  "Stability is determined through the designated requirement (DR) mechanism, and does not depend on the nature of
  the certificate authority used … Self-signed identities and homemade certificate authorities (CA) work by default
  for this case". Gatekeeper and the Application Firewall are the exceptions, because they need trust.
- **TN3127** also advises against hand-writing DRs: use the default that codesign generates.
- **`man codesign`** (macOS 27.2.1):
  - A 40-hex-digit identity "is interpreted as the SHA-1 hash of the certificate", and the subject name is not
    considered.
  - `--keychain` limits the identity search to one keychain.
  - `-d -r-` prints the DR.
- **`man security`**:
  - `find-identity -p codesigning` lists untrusted identities as well, as long as `-v` is not given.
  - `import -x -T <app>` imports the key as non-extractable, usable only by the named app.
  - `add-trusted-cert` raises an authentication dialog.
- **Probe** (builder, 2026-12-21, macOS 27.2.1, LibreSSL 3.3.6). It used a throwaway keychain file in the session
  scratchpad, which was never on the search list and was deleted afterwards. Findings:
  - A self-signed certificate with CA:false and the codeSigning EKU is listed as `CSSMERR_TP_NOT_TRUSTED`.
  - `codesign --sign <SHA-1> --keychain <kc>` still signs with it, and `codesign --verify --strict` passes, so
    **no trust change is needed**.
  - Two bundles with different executables and the same bundle id got the identical DR:
    `designated => identifier "dev.hcprobe.app" and certificate leaf = H"<sha1>"`, with the hash in lower case.
  - With that keychain **locked**, codesign blocked on a GUI password dialog. That dialog reached the human's
    screen, which is why nothing in this feature runs a keychain command unattended.

## Decision

1. **The identity.** The dev bundle is signed with one self-signed code-signing identity, `handcuffs dev`.
   `app/Support/signing.conf` holds `mode=self-signed:handcuffs dev`. Signing stays switchable by config with no
   code change: `adhoc`, `self-signed:<name>`, and later `developer-id` (F158). `HC_SIGNING_MODE` in the
   environment overrides the conf.
2. **One-time creation by a human.** `make sign-identity` (`app/Support/make-dev-identity.sh`) creates the identity.
   A human runs it once, in Terminal at the Mac; it needs a TTY and the name typed back. It makes:
   - an RSA 3072 key with a sha256 self-signed certificate, valid for 10 years;
   - extensions `CA:false`, `digitalSignature` and `codeSigning`, all critical, with a random serial.

   The key is encrypted on disk and packaged as a PKCS#12. All of this happens in a 0700 directory under the
   system `$TMPDIR` (never under `~/Documents`, `~/Desktop` or the repo), which is deleted on every exit, including
   INT, TERM and HUP. It is then imported into the **login keychain** with `-x -T /usr/bin/codesign`: no `-A`, and
   no trust-settings change. A second run reports `already present` and changes nothing, since a new certificate
   would reset every grant.
3. **Signing by hash.** `sign.sh` resolves the name to the SHA-1 of exactly one identity with that exact name in
   the login keychain. It passes codesign that hash and `--keychain`, never the name.
   - **No `-r` and no `--identifier`.** The DR is codesign's default,
     `identifier "<bundle id>" and certificate leaf = H"<sha1>"`. It depends only on the bundle id and the
     certificate, so it is the same for every build.
   - **Checks after signing.** Before the bundle is swapped into place, sign.sh requires all of these:
     - the real DR equals that form exactly (hash case aside);
     - the hardened runtime flag is set;
     - the entitlements are exactly the committed file (audio-input only, ADR 0043 § 6).

     If any check fails, the build fails and the previous bundle stays.
4. **Fail fast, no silent fallback.** `make app-dev` runs `sign.sh --preflight` before the release build, after
   unsetting every test-only override. A missing identity fails with the instruction (a human runs
   `make sign-identity` once, or build with `HC_SIGNING_MODE=adhoc`). There is no silent fallback to ad hoc.
5. **Checking a build.** `make sign-check` reports, for each bundle in `app/.build`: mode, authority, team, runtime,
   DR, and a verdict of `stable: self-signed <SHA-1>` or `resets on rebuild: ad hoc (cdhash)`. It exits non-zero
   when the dev bundle doesn't match the configured mode or the current identity.
6. **Login keychain, not a dedicated one.** A dedicated keychain locks after sleep or a reboot, and a locked
   keychain makes codesign block on a password dialog (seen in the probe). The login keychain is unlocked at login.
7. **Tests never touch a keychain.** They use fakes only. The scripts refuse `HC_SECURITY`/`HC_OPENSSL` without
   `HC_SIGN_TEST_ROOT`, refuse a test root without a fake `security` (and a system path as the fake), and require
   `HOME`/`TMPDIR` inside the test area. A guardrail fails on any tracked key or certificate material.

## The one-time human step

1. `make sign-identity` in Terminal, and type `handcuffs dev`.
   - If the login keychain is locked, macOS asks for its password: type your Mac login password.
   - Nothing asks you to trust the certificate.
   - Note the SHA-1 it prints.
2. `make app-dev`. The first time, macOS may say "codesign wants to sign using key 'handcuffs dev'". Type the login
   password and click **Always Allow**; see (a) below for what that allows.
3. `make sign-check` should end with `stable: self-signed <that SHA-1>`.
4. Re-grant Accessibility, Microphone and Input Monitoring to handcuffs-dev **once**. They then survive rebuilds.

**Removal:** Keychain Access → login → My Certificates → delete `handcuffs dev` (the key goes with it), then build
with `HC_SIGNING_MODE=adhoc`.

**Expiry and re-creation:** after 10 years codesign refuses the expired certificate (the resolver reports
`CSSMERR_TP_CERT_EXPIRED`). Re-creating the certificate changes its hash, so the DR changes and every grant resets
once.

## Threat model and accepted risks

- **(a) Same-user code can borrow the grants.** With `-T /usr/bin/codesign` plus "Always Allow", any process
  running as the user can sign its own bundle with id `dev.handcuffs.app` using this hash, and inherit the
  Accessibility, Input Monitoring and Microphone grants. Ad hoc DRs can't be borrowed this way.
  - We accept this as a dev-machine risk: the dev app already runs `.venv/bin/hc` from a user-writable venv, so
    same-user code can already act as it.
  - The alternative is to decline Always Allow, and then every build prompts.
- **(b) Transient files.** The key is encrypted on disk, and the PKCS#12 is deleted within seconds. Deletion on
  APFS is not secure erase.
- **(c) The passphrase on argv.** The transient PKCS#12 passphrase reaches openssl only through its environment,
  never its argv. It reaches `security import` as `-P`, the only non-GUI way to pass it. Same-user processes can
  see it for under a second, but those processes could read the 0700 directory anyway, so this adds no exposure.
- **(d) A planted identity.** A same-user process could plant an identity named `handcuffs dev` before the first
  run. `make sign-identity` then prints the existing hash and asks the human to delete it if they didn't create it.
- **(e) Release boundary.** `handcuffs dev` is a per-machine dev identity and **must never sign a release
  artifact**. A per-machine key can't be the shared release identity proposed in L27 without distributing the key.
  F158 creates a separate release identity:
  - a different CN;
  - the key in a dedicated keychain, or with an ACL that prompts on every use;
  - an encrypted offline backup;
  - the SHA-1 pinned in the release config;
  - the real bundle id in the DR, so a `dev.handcuffs.app` build can never satisfy a user's release grant;
  - a rotation and compromise procedure: users re-grant, and the README says so.

  A self-signed certificate can't be revoked. Gatekeeper still needs "Open Anyway" for an unsigned/self-signed
  download (L27).
- **(f) Non-interactive builds.** If the login keychain is locked, a non-interactive `make app-dev` (over SSH, or
  run by an agent) can hang on the codesign dialog.

## Consequences

- Rebuilds keep the human's grants: batch B B1/B2 confirm this on the real Mac.
- Existing grants reset **once**, because they belong to the old ad hoc DR.
- Until a human has run `make sign-identity`, `make app-dev` fails at preflight. Builder worktrees and batch B
  lists use `HC_SIGNING_MODE=adhoc` until then.
- FixtureApp and ElectronLike stay ad hoc: their grants don't matter.
- Tools and versions: `/usr/bin/codesign` and `/usr/bin/security` on macOS 27.2.1, and `/usr/bin/openssl`
  (LibreSSL 3.3.6) with its default PKCS#12 algorithms. No `-legacy`; `security import` accepted the result in
  the probe. No new dependencies.
