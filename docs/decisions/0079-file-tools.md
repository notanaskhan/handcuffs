# 0079 — File tools (`files`)

Status: accepted for the slice (builder, 2026-12-24; ship-fast mode, merged on green tests per the human). Builds
on ADR 0076 (custom tools beside `computer_toolset_20260801`) and ADR 0074 (the policy table). Branch `file-tools`,
protocol v1.18 (v1.17 is the media/window tools branch; the coordinator renumbers at merge).

## Context

The voice suite (docs/scenarios.md; tests/live/scenarios `i-*`, `p-delete-downloads`) needs file work: "find the
contract I downloaded yesterday", "make a folder Taxes on the Desktop and move the PDFs into it", "zip the Photos
folder", "clear my Downloads", "screenshot this window to my Desktop". Clicking Finder pixels is slow and fragile
(list views, sort orders, rename fields, the Trash confirmation). Build for the capability: one tool.

## Decisions

1. **One custom tool `files`** (hc.providers.cu_tools, strict schema; hc.cu.files parses and bounds it):
   `list {folder}` (names, kinds, sizes, dates added and modified, newest first, at most 200 plus a count),
   `reveal {path}`, `open {path}`, `new_folder {path}`, `move {from, to}`, `rename {path, name}`, `zip {path}`
   (a .zip next to it, `ditto -c -k --keepParent`, a fresh name), `trash {paths}` (1–100; to the Trash, never a
   permanent delete), `screenshot {to_folder = ~/Desktop, window = front | screen}` (a PNG file). The prompt says
   to use it instead of clicking in Finder.
2. **Paths are resolved and confined in the client** (`FileConfine`), again right before every effect (never cached
   from the stat): `~`, `~/…` and relative paths are under home; the deepest existing ancestor goes through
   realpath(3) (every symbolic link, `.` and `..`), missing components are appended as plain names (a dangling
   link among them is refused); the result must be home or under it (home itself only for list / reveal / a move's
   destination folder / a screenshot folder), with no hidden component below home, not `~/Library` or under it, and
   not handcuffs' own app bundle (`Bundle.main.bundlePath`; its data lives under ~/Library). Comparisons are
   casefolded (APFS is case-insensitive by default). Off limits is checked before existence, so nothing off limits
   is ever probed. The effect always runs on the resolved path (a link inside home acts on its target, and the
   card names the target's folder). The brain's parse is only a first fence (text: one line, printable, no `.`,
   `..`, hidden or empty component, no `Library` right under home, no `~user`).
3. **The gate.** A runtime-only verb `Verb.FILE` ("file"; like `bring_forward`, never parsed). The Action's app is
   the front app (the user's context: a password manager, System Settings or handcuffs in front still denies);
   the wire app is `com.apple.finder` with no pid. Its args are the full fixed set: op, paths (one per line),
   dest, name, window, and the read-only stat step's facts (count, folder, overwrite, runnable) plus the card's
   summary built from them; the decision's digest binds them, `hc.safety.cu_body.file_args` rebuilds the wire
   `files` args from them (the body is refused when they differ), and the client re-reads the judged facts at post
   time (`stale` when they changed). Changes that need facts (trash, move, rename, open) first run `stat`, itself a
   gated (`file_read`), ticketed input.
4. **Policy table changes (docs/policy.md regenerated):**
   - New kinds `file_read` (list, reveal, stat), `file_open`, `file_change` (new_folder, move, rename, zip,
     screenshot), `file_trash`. An unknown operation reads as `file_trash` (the strictest).
   - `ordinary` × `file_trash` = **ask** (fail-closed default); `delete_control` × `file_trash` = **ask**: every
     trash is in the delete row (`always_confirm.delete`, "deletes"), whatever the count; the card names the count
     and the folder: "Move 12 items from Downloads to the Trash?".
   - New situation `file_overwrite` (`always_confirm.overwrite`, "replaces an existing file"): a move or rename onto
     an existing item = **ask**; the approved overwrite trashes the old item first (undoable).
   - `grant_control` × `file_open` = **ask**: opening an app bundle, installer, disk image, script or executable
     (extension list, or any execute bit on a regular file; human 2026-12-23: Install / Run ask).
   - Everything else in home just runs (list, reveal, open of a document, new_folder, move, rename, zip, screenshot).
   - Every other row × file kind is `na` (no element is touched); password manager, system security and handcuffs
     rows stay **deny** for every kind (the floor). Ask floors pinned in code (`ASK_FLOOR`): ordinary and
     delete_control × file_trash, file_overwrite × file_change, grant_control × file_open.
   - Stages: the policy stage decides every file step (the ordinary row included); the name floor exempts it (no
     element); the labels stage treats it like launch (types, sends and spends nothing; Reads off still denies).
5. **Client checks** (CuChecks, then `CuService.runFiles`): stopped, Live, ticket, arm id, task fence, expiry, replay,
   Private mode, a private browsing window in front, the user's hands; `files` args only on the `files` member, and
   only with app Finder and no pid. `FileTools` re-reads the latch, Live and the fence before every single effect
   (between the items of a trash too; a stop part way returns what was moved). Refusals: `off_limits`,
   `not_found`, `exists`, `stale`.
6. **Screenshot.** Through the service's own capture backend with the capture exclusions (handcuffs' own windows,
   password managers and hard-deny apps left out); refused (nothing captured) when stopped, without Screen
   Recording, in Private mode, or with an excluded app or a private browsing window in front. `front` crops to the
   front app's frontmost layer-0 window (CGWindowListCopyWindowInfo); a window across displays isn't captured.
   Retina (2×), long edge ≤ 6,144 px, written with ImageIO to a fresh name; nothing goes to the model.
7. **Undo record.** Every change's `undo` (src → dst; src null: created; a trash's dst is its place in the Trash)
   comes back in `input_result.files` and is kept on the session (`Session.file_undo`, newest 200). "Undo that" itself
   is not built here.
8. **Privacy.** File and folder names are the user's data: the listing and created paths are fenced as `file` data
   for the model; the dispatcher never prints or logs `paths`, `dest`, `name`, `folder` or `summary` (redacted to a
   length); the Swift `InputResultBody` repr shows counts only.
9. **Protocol v1.18** (protocol/CHANGELOG.md): `input.member` `files`, `input.args.files`, `input_result.files`,
   reasons `off_limits`, `not_found`, `exists`.

## Apple docs and tools checked (2026-12-24)

- FileManager.trashItem(at:resultingItemURL:) — https://developer.apple.com/documentation/foundation/filemanager/trashitem(at:resultingitemurl:)
- FileManager.moveItem(atPath:toPath:) — https://developer.apple.com/documentation/foundation/filemanager/moveitem(atpath:topath:)
- FileManager.createDirectory(atPath:withIntermediateDirectories:attributes:) — https://developer.apple.com/documentation/foundation/filemanager/createdirectory(atpath:withintermediatedirectories:attributes:)
- FileManager.contentsOfDirectory(at:includingPropertiesForKeys:options:) with `.skipsHiddenFiles`; URLResourceKey
  `addedToDirectoryDateKey`, `contentModificationDateKey`, `fileSizeKey` — https://developer.apple.com/documentation/foundation/urlresourcekey
- FileManager.displayName(atPath:) — https://developer.apple.com/documentation/foundation/filemanager/displayname(atpath:)
- NSWorkspace.activateFileViewerSelecting(_:) and open(_:) — https://developer.apple.com/documentation/appkit/nsworkspace
- CGWindowListCopyWindowInfo(_:_:) — https://developer.apple.com/documentation/coregraphics/cgwindowlistcopywindowinfo(_:_:)
- CGImageDestinationCreateWithURL / AddImage / Finalize — https://developer.apple.com/documentation/imageio/cgimagedestination
- realpath(3) and ditto(1): the macOS man pages on this Mac (`ditto -c -k --keepParent src archive.zip`).

## Not done here / needs a live check

- Live (VM): trash to the real Trash (and an external volume without one: `failed`), Finder reveal, `open` of a
  document vs an installer card, `ditto` on a large folder (the step waits 3 s, then the archive keeps being written in the background), the front-window screenshot crop on a
  Retina and a non-Retina display, the case-only rename on the VM's volume, added-date sorting in Downloads.
- "Undo that" for file changes (the record is kept; the action isn't built).
- A move of several items in one call (one `from` per call today); trash takes up to 100.
- Security review of the finished code (launch speed mode: risky feature); not run in this slice.
