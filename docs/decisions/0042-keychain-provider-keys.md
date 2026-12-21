# 0042 — Provider keys: the file-based login keychain through SecItem, read at each tree spawn, passed as environment only

**Status:** proposed (F107, 2026-12-18). Contract: docs/sprints/F107.md (Rev 1 + Rev 2).

**Context.** Spec S-11 says API keys live in the Keychain and reach the brain only as process environment. They
must never be in files, logs, fixtures, crash output or provider error messages.

F101's menu-bar app (ADR 0032) spawns `hc session` with an allowlisted environment
(`HOME, TMPDIR, LANG, LC_ALL, LC_CTYPE` + two fd numbers). So the app's brain had no provider key, and app tasks
couldn't plan (batch B, Part 4).

The human already keeps the Anthropic key in a generic-password item made with
`security add-generic-password -s handcuffs-anthropic -a $USER -w`.

## Decision

**Which keychain.** The file-based login keychain, through the SecItem API.
- `SecItemAdd`, `SecItemCopyMatching` and `SecItemDelete` are available from macOS 10.6 and are not deprecated.
- TN3137 says SecItem targets the file-based keychain by default on macOS.
- The data protection keychain needs keychain-access-group entitlements "authorized by a provisioning profile".
  An ad-hoc build (today) or a self-signed build (F106) can't have one, so that keychain is out of reach. Trying
  would fail with `errSecMissingEntitlement`.
- TN3137 also says programs that read existing file-based items must target the file-based keychain, and the
  human's item is one.
- Queries never set `kSecUseDataProtectionKeychain`, `kSecAttrSynchronizable` (never iCloud), `kSecAttrAccessGroup`
  or `kSecAttrAccess`.
- Revisit when the app is signed with a team ID and a profile: then move to the data protection keychain with an
  access group.

**Items.** One `kSecClassGenericPassword` item per provider.
- `service` is `handcuffs-<provider>`, using the eight provider ids the brain uses:
  `anthropic, gemini, openai, openrouter, ollama, lmstudio, vllm, whisper_cpp`.
- So the existing `handcuffs-anthropic` item is read as is, with no re-entry.
- Items the app writes use `NSUserName()` as the account.
- A read is two steps:
  1. An attributes-only count by service (`kSecReturnAttributes` + `kSecMatchLimitAll`). It returns no data, so it
     shows no prompt.
  2. Only if exactly one item matched: that item's data, by service and its account (`kSecReturnData` +
     `kSecMatchLimitOne`). Apple says `kSecReturnData` can't be combined with `kSecMatchLimitAll` for passwords.
- If more than one item matches, nothing is injected for that provider. A planted second item never wins.

**Access control.** The app relies on the default access only.
- When an item is created without an explicit access, the default access's decrypt entry trusts only the calling
  app (`SecAccessCreate` docs). `SecAccessCreate` itself is deprecated (10.10) and never called.
- Any other app that tries to read gets the system prompt: Deny / Allow / Always Allow ("Access Control Lists").
- `set` deletes every item for the service, then adds. It never updates, because an update would keep the old
  item's ACL.

**When keys are read.** At every tree spawn, never cached, so rotating or deleting a key takes effect at the next
spawn. A running tree keeps the environment it was spawned with: Stop, and the next tree gets the new key.
- The SecItem calls block (Apple: "can cause your app's UI to hang if called from the main thread"). They run on
  the key store's private serial queue, which a background queue calls into.
- The host keeps working while a load is pending:
  - `.starting` is published.
  - Stop is the no-tree no-op.
  - Quit replies at once.
  - No second load starts.
  - The ready timeout is armed only after the spawn.
  - A stale or post-Quit completion is dropped.
- A missing brain is found before any load, so it never causes a keychain prompt.

**Validation.** Spaces, tabs, CR and LF are trimmed at both ends. The value must then be 8–4096 printable ASCII
characters with no spaces. That is the brain's `_KEY_CHARS`, plus the redactor's 8-character floor so the brain
always masks the value. Anything else is skipped as `invalid`.

**Statuses and the denial memo.** A provider's status is one of `present`, `missing`, `denied`, `ambiguous`,
`invalid`, `locked` or `error(<OSStatus>)`. A status never holds a value.
- Only `errSecAuthFailed` and `errSecUserCanceled` are remembered, in memory, until relaunch or `resetDenials()`.
  So a respawn loop can't re-prompt.
- `errSecInteractionNotAllowed` (a locked keychain) is never remembered, and is tried again at the next spawn.
- **Recovering from a denial (security review L2).** After a denied or cancelled keychain prompt, relaunch the app.
  This includes `errSecUserCanceled` (-128) from an unlock or partition-list (keychain password) dialog, and
  `errSecAuthFailed` (-25293). Stop does **not** clear the memo. Since F154 (ADR 0050), "Try the keychain
  again" (menu) and "Try again" (model setup) call `resetDenials()` and reload, so a relaunch is no longer needed.

**What reaches the brain.** Since F154 (ADR 0050), only the key of the **routed** cloud provider, and only if it
has exactly one valid item. The routed provider is the choice saved in model setup, or, with nothing saved, the
strictly scanned `[planner] provider` of `routing.toml`. Before F154, every known provider's key went to the
brain. The key goes under its fixed `HC_<PROVIDER>_KEY` name, which is the routing default the brain reads and a
name its redactor masks.
- Nothing else is added: never another name, and never a key from the app's own environment.
- `BrainEnvironment.keep` and the client's `CLIENT_ENV_KEEP` are unchanged, so `hc-client` never gets a key.
- Guardrail G-K7 keeps `hc-client`, with a filtered env, as the only process the session tree spawns.
- Narrowing the keys to routed providers: **done in F154 (ADR 0050)**. Only the routed provider is read from the
  keychain at all, so other items can't prompt.

**Where a key exists.**
1. The keychain item.
2. The `KeySet` handed from the key queue to the host queue.
3. The `SessionSpec` passed to the launcher for one spawn.
4. The launcher's envp buffers, which are wiped with `memset_s` and then freed.
5. The brain's environment, and from there only the auth headers of its provider requests.

The host keeps `spec.withoutKeys()`. Key types render as `<redacted>` and have empty Mirrors. Guardrails:
- G-K1: only `RealKeychain.swift` imports Security.
- G-K2: the bytes reach a C string only in `withEnvp`, and only the launcher calls it.
- G-K3: no logging, file, UserDefaults or `AppText` call in the key files.
- G-K5: tests never build `RealKeychain` or name SecItem.
- G-K6: AppDelegate wires `KeychainKeySource(store: KeyStore(backend: RealKeychain()))`.

**Stop while a load is pending (security review L4).** The load's keys are dropped unspawned. As after any Stop,
the next tree gets a fresh load.

**Setting a key until F154.** F107 has no UI and no app argv. F154 gets `KeyStore.set`, `delete`, `status` and
`resetDenials`. Until then:
- set: `security add-generic-password -U -s handcuffs-<provider> -a "$USER" -w` (`-w` last makes it prompt, so the
  key is never in shell history);
- delete: `security delete-generic-password -s handcuffs-<provider>`;
- then Stop in the menu, or relaunch.

## The human's existing item (expected, not verified)

The existing item was made by `/usr/bin/security`.
- `man security` says "By default, the application which creates an item is trusted to access its data without
  warning". So any same-user process can read it silently with `security find-generic-password -w`. This is how
  the batch B `hc()` shell function works.
- **Partition lists** (`man security`, `set-generic-password-partition-list`): "an extra parameter in the ACL which
  limits access to the item based on an application's code signature. You must present the keychain's password to
  change a partition list."
- We expect a `security`-made item's partition list to name Apple-signed tools only (`apple-tool:`/`apple:`).
- So the app's first read may ask for the **login keychain password** (to add the app to the partition list),
  rather than offering a plain Allow / Always Allow. Items the app adds itself get a partition list for its own
  signature.
- F107 never calls `set-generic-password-partition-list` and never handles the keychain password.
- Batch B K1 records which prompt appears, and K4 records the item's ACL and partition list.
- The human decides whether to re-create the item so only the app can read it: `-T <app path>`, or let F154 `set`
  it. After that, the `hc()` shell function would prompt instead of reading silently.

## Residual risks
1. **Same-uid environment reads.** While a tree runs, a same-uid process can read the brain's environment
   (`ps eww`, `KERN_PROCARGS2`). This is inherent to S-11's "process environment" choice.
2. **The count → read race (TOCTOU).** Between the count and the data read, a same-uid process could add or
   delete items.
   - The read matches service **and** the counted account.
   - So the worst case is a missing key, or another item for that same account written by a same-uid process,
     which could already change the item anyway.
3. **`set` (delete, then add) is not atomic.** A failure between the two steps leaves no item. F154 must show the
   failure and keep the entered value in its field for a retry, never on disk.
4. **"Allow" vs "Always Allow".** "Allow" grants one access, so every spawn (each Stop, then respawn) prompts
   again. With ad-hoc signing, an "Always Allow" grant is expected to be lost at each rebuild, because the trusted
   app is tied to the code signature. F106 (stable self-signed identity) is the fix. Batch B K1/K2 record both.
5. **Memory.** The host retains no **reference** to a key after the spawn. The envp buffers are wiped. Other Swift
   copies (`[UInt8]`, `Data` from the keychain) are freed without zeroing. Swift can't guarantee zeroing them.
6. **The user can always click Allow** for another app that asks for the item.
7. **Custom `key_env` names** (`HC_ANTHROPIC_WORK`) get nothing from the app.

## Alternatives rejected
- **The data protection keychain:** it needs a provisioning profile (see above).
- **Parsing `routing.toml` in Swift to inject only the routed providers:** that would be a second parser for a
  security-relevant file, without the brain's ownership checks. F154 (ADR 0050) reads one field instead. It uses
  the same descriptor checks as the brain and a strict TOML-subset scanner that fails closed, so it can only
  narrow the injection.
- **The brain reading the keychain itself** (through `security` or ctypes): S-11 puts keys in the environment, and
  it would give the brain Keychain access.
- **Copying keys from the app's own environment:** a Finder-launched app has none, and it would widen the
  allowlist.
- **Caching keys across spawns:** rotation and deletion would then lag.

## API references (checked 2026-12-18; CLT 27.3, `MacOSX27.3.sdk` Security.framework headers; macOS 27.2.1)
- SecItemAdd: https://developer.apple.com/documentation/security/secitemadd(_:_:)
- SecItemCopyMatching: https://developer.apple.com/documentation/security/secitemcopymatching(_:_:)
- SecItemDelete: https://developer.apple.com/documentation/security/secitemdelete(_:)
- kSecClassGenericPassword: https://developer.apple.com/documentation/security/ksecclassgenericpassword
- kSecUseDataProtectionKeychain (macOS 10.15+): https://developer.apple.com/documentation/security/ksecusedataprotectionkeychain
- TN3137, "On Mac keychain APIs and implementations": https://developer.apple.com/documentation/technotes/tn3137-on-mac-keychains
- Access Control Lists: https://developer.apple.com/documentation/security/access-control-lists
- kSecAttrAccess: https://developer.apple.com/documentation/security/ksecattraccess
- SecAccessCreate (deprecated 10.10): https://developer.apple.com/documentation/security/secaccesscreate(_:_:_:)
- `security(1)` on macOS 27.2.1: `add-generic-password` (`-T`, `-U`, `-w`) and
  `set-generic-password-partition-list`.
- Result codes (`SecBase.h`): `errSecItemNotFound` -25300, `errSecDuplicateItem` -25299, `errSecAuthFailed`
  -25293, `errSecUserCanceled` -128, `errSecInteractionNotAllowed` -25308, `errSecMissingEntitlement` -34018.
  `RealKeychain` checks that `KeychainCode` equals the SDK constants.
- Raw query key values, printed from the SDK constants and used by KeychainQueryTests without importing Security:
  - `class` / `genp`, `svce`, `acct`, `r_Data`, `r_Attributes`;
  - `m_Limit` (`m_LimitOne` / `m_LimitAll`), `v_Data`;
  - the keys that must be absent: `sync`, `nleg`, `acls`, `agrp`.
- No new dependencies. Security is a system framework, already linked by HCClient.
