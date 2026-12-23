# One-time setup: a macOS VM for the live scenario suite

Status: **draft, 2026-12-23** (launch.md § V, ADR 0073 § 8). For the human, run once at the Mac.
**Time:** about 45–75 minutes. Most of it is the ~25 GB image download; your own hands-on time is about 20 minutes.

The plan: the live suite runs the real handcuffs app inside a macOS VM. Each run starts from a fresh copy of a clean
**base VM**, which you set up once here: macOS, handcuffs, the privacy grants and the Anthropic key. A copy takes
seconds and almost no disk, because APFS copies on write.

Tool: **Tart** (Apple's Virtualization framework under the hood). Checked 2026-12-23:
https://tart.run/quick-start/ and https://tart.run/faq/. The project now lives at
https://github.com/openai/tart, latest release **2.43.0** (2026-12-10). The pre-built macOS images are still
published as `ghcr.io/cirruslabs/macos-<version>-<variant>`. We pin the version: write the one you installed into
the progress log.

## Before you start

- **Disk:** this Mac has about **56 GB free**, and the download (~25 GB) plus the unpacked VM need about **50–60 GB**
  at peak. Free at least 70 GB first, or point Tart at an external SSD with `export TART_HOME=/Volumes/<ssd>/tart`
  in every terminal you use for Tart. Step 5 gives back the ~25 GB download cache.
- **Memory:** this Mac has 18 GB. The VM gets 8 GB and 4 CPUs. Close heavy apps (and builds) while a run goes.
- **macOS version in the VM:** macOS 26 Tahoe. That's the newest pre-built image, and handcuffs needs 26.0 or later.
- **No Apple ID** is needed. Skip every sign-in prompt in the VM.
- **Only one VM at a time.** Apple's licence and the Virtualization framework allow at most two macOS VMs running on
  one Mac.
- **GPU:** the VM has a virtual GPU, so video plays and pages render, but YouTube may stutter. That's fine for the
  suite: it checks that the video plays, not how smoothly.

## Steps

1. **Install Tart.** In Terminal on your Mac:
   ```
   brew install openai/tools/tart
   tart --version
   ```
   You'll see a version number like `2.43.0`.

2. **Download the macOS base image and make your VM** (the long step):
   ```
   tart clone ghcr.io/cirruslabs/macos-tahoe-base:latest handcuffs-base
   ```
   You'll see layer download progress for roughly 10–40 minutes, depending on your connection. It ends with a
   prompt and no error.

3. **Size the VM:**
   ```
   tart set handcuffs-base --cpu 4 --memory 8192 --display 1440x900
   ```
   Memory is in megabytes. `1440x900` is in points, like a 13–14" MacBook screen. Nothing is printed on success.

4. **Start it with a window:**
   ```
   tart run handcuffs-base
   ```
   A window opens with the macOS desktop. The image logs in by itself as user `admin`; the password is `admin` for
   any prompt. If you see the login screen, type `admin`.
   Inside the VM, check System Settings › General › Sharing › **Remote Login is on**, and Lock Screen › "Require
   password" is **Never** and the screen saver is **Never**. The base image normally has all three already.

5. **Give back the download cache.** In a second Terminal on your Mac:
   ```
   tart prune --entries=caches
   ```
   This frees about 25 GB. Your VM is not touched.

6. **Let the Mac log in to the VM without a password** (the harness uses this). On your Mac:
   ```
   ssh-keygen -t ed25519 -f ~/.ssh/handcuffs_vm -N ""        # only if the file doesn't exist yet
   ssh-copy-id -i ~/.ssh/handcuffs_vm.pub admin@$(tart ip handcuffs-base)
   ssh -i ~/.ssh/handcuffs_vm admin@$(tart ip handcuffs-base) sw_vers
   ```
   The copy step asks for the password once (`admin`). The last line prints `ProductVersion: 26.x` with no prompt.

7. **Build handcuffs on your Mac:** `make dmg` in the repo. It leaves
   `app/.build/dmg/handcuffs-<version>-not-notarized.dmg`.

8. **Put the DMG in the VM.** Stop the VM (Apple menu › Shut Down inside it), then start it with the build folder
   shared read-only:
   ```
   tart run handcuffs-base --dir=build:$(pwd)/app/.build/dmg:ro
   ```
   In the VM, Finder shows the folder at **/Volumes/My Shared Files/build**. Open the DMG and drag **handcuffs** to
   Applications.

9. **Open handcuffs once.** Double-click it in Applications. The build isn't notarized, so macOS says it can't be
   checked. Go to System Settings › Privacy & Security, scroll down, click **Open Anyway**, then confirm. The
   handcuffs character appears in the VM's menu bar.

10. **Store the Anthropic key in the VM.** Click the handcuffs menu-bar character › **Model setup…**, choose
    Provider Anthropic, paste the key under **API key**, click **Save**. You'll see "A key is saved (hidden)." It goes into the **VM's** Keychain only. Don't put it in a file, a shell profile or the shared folder.
    When macOS asks whether handcuffs may use the Keychain item, click **Always Allow**.

11. **Grant the privacy permissions** (System Settings › Privacy & Security), turning on **handcuffs** in each:
    - **Accessibility:** needed.
    - **Input Monitoring:** needed (the stop tap and "yield to the user").
    - **Screen & System Audio Recording:** needed (screenshots). macOS may ask you to quit and reopen handcuffs.
      Do it.
    - **Microphone:** not needed. The suite types its tasks. Leave it off.
    - **Automation:** the first harness check may ask whether Terminal / `sshd-keygen-wrapper` may control Chrome or
      Finder. Allow it. The harness reads end states that way, only inside the VM.
    Then quit and reopen handcuffs. The menu shows no missing-permission warnings.

12. **Prepare the apps the suite uses** (inside the VM): open Safari and Chrome once each (install Chrome from
    google.com; skip sign-in, make no default-browser change), open Notes, Calendar, Finder and Music once so their
    first-run screens are gone. Accept nothing that asks for an account. For the live suite also (inside the VM):
    - **Chrome:** menu View › Developer › **Allow JavaScript from Apple Events** (the "video is playing" check uses
      it). Open youtube.com and google.com once and dismiss their cookie/consent banners.
    - **Safari:** Settings › Advanced › show features for web developers, then Develop › **Allow JavaScript from
      Apple Events**.
    - **Music / Spotify:** sign in only if you want the "play an artist" scenarios to run; otherwise they're skipped.
    - **Terminal:** System Settings › Privacy & Security › turn Terminal on in **Screen Recording** and
      **Automation** (for Finder, Chrome, Safari, Notes, Calendar, Music) — the harness checks run from Terminal.
    - **Mark this VM as the harness VM** (only ever inside the VM; `hc run --harness-confirm` refuses anywhere else):
      ```
      printf 'handcuffs live harness vm\n' | sudo tee /var/db/handcuffs-harness-vm >/dev/null
      sudo chown root:wheel /var/db/handcuffs-harness-vm && sudo chmod 644 /var/db/handcuffs-harness-vm
      ```

13. **Make it clean, then save the base.** Close every app window except Finder, empty Downloads and the Trash, and
    shut down the VM. On your Mac:
    ```
    tart clone handcuffs-base handcuffs-clean
    tart list
    ```
    `tart list` shows both VMs as `stopped`. **handcuffs-clean is the snapshot.** Never run it directly: each run
    copies it. Keep handcuffs-base for future changes, then re-clone. Never `tart push` either VM: they hold your
    key.

14. **Tell the agent you're done.** Say "VM ready" and paste the output of `tart --version` and `tart list`.

## How the harness drives it (built next, launch.md § V step 4)

For every run, the host harness (`make live`, CLI first, then the menu-bar app):

1. `tart clone handcuffs-clean run-<id>`: seconds, near-zero disk.
2. `tart run run-<id> --no-graphics &`, wait for `tart ip run-<id>`, then wait until ssh answers (about 30–60 s
   boot).
3. Over ssh (`-i ~/.ssh/handcuffs_vm`), `open -a handcuffs` starts the app **in the VM's logged-in GUI session**, so
   the grants from step 11 apply. Then the typed task goes in through a **local control socket** that the app opens
   only when a harness marker file exists in the VM. That's a small `hc-harness submit "<task>"` command. A CLI-only
   mode (`hc run --live` over ssh) is possible too, but macOS credits permissions to `sshd-keygen-wrapper` for
   processes started from ssh, and the typed Live phrase needs a terminal. The control socket avoids both.
4. When the task ends (or its time cap passes), the harness copies the **run record** back with `scp`: the steps
   log, the timing and cost lines, one screenshot per step, the actions, time per step and the final state.
   Screenshots are written only in harness mode and only inside the VM. Then it runs the scenario's **end-state
   check** over ssh (for example, Chrome's front tab URL, a note's text, Finder's front window path).
5. `tart stop run-<id>` and `tart delete run-<id>`. The next run starts clean.

**After you install a new handcuffs build** (steps 7–9 on handcuffs-base, then step 13 again), macOS forgets the
grants for an ad hoc signed build (ADR 0057). Until the harness signs VM builds with a fixed VM-only identity
(planned with the harness), redo step 11 after each install: about one minute.

## Limits and notes

- Disk: the base VM uses about 30–40 GB of real disk. `tart get handcuffs-base` shows its virtual disk size. Growing
  a macOS guest's disk is awkward (FAQ "Disk resizing"), so we keep the image's default. Run copies cost only what
  they write.
- Network: the VM uses the Mac's connection through NAT. It needs the internet for the Anthropic API and the sites
  the scenarios use.
- If `tart run` fails with "Failed to generate keypair" when you start it from a non-GUI session, your Mac's login
  keychain is locked: log in at the Mac, or run `security unlock-keychain login.keychain` (Tart FAQ "Headless
  machines").
- Spend: each run's cost line comes back with the run record. The harness stops before a run would pass $25 for a
  sign-off or $100 for the week.
