# Changelog

Newest first. The latest entries are copied into the Unraid template (shown in Community Applications) each time an image is published.

### 2027-01-02
- Security: changing `UI_PASSWORD` or `UI_USERNAME` now signs out every browser that was signed in (before, they stayed signed in for up to 30 days). **After this update you need to sign in once again.** The pages also tell browsers not to let other websites show them inside a frame.

### 2027-01-01
- **Update notices and What's New:** the app checks GitHub every 12 hours for a newer build. When there is one, a button next to the build number and a notice at the top say so; **What's new** lists the changes in every build since yours. After you update, a notice offers the changes since the build you had. Settings has a new **Updates** section: Check now, What's new (works without internet) and a switch to turn the checks off. Nothing is ever installed by the app.

### 2026-12-28
- Tailscale: behind *Serve* or *Funnel* (Unraid's *Use Tailscale* on the container) each device now has its own failed-login count and shows up with its own address in the log, instead of all visitors sharing one. The README explains both ways to reach the app over Tailscale.

### 2026-12-22
- Fixed: the container exited right after starting when **Use Tailscale** was turned on in Unraid. Unraid's Tailscale option re-runs the image's start command in a way that broke it; the app now starts from a small script that works with and without Tailscale.

### 2026-12-21
- Security: the image is now built on Python 3.15 (was 3.12) with the latest Debian security updates and the newest Flask/Waitress. pip is removed from the finished image (nothing installs packages at runtime), which clears the pip vulnerabilities that scanners reported.

### 2026-11-30
- **Three new looks** in the Appearance panel (new **Style** chooser at the top): **Console** (industrial control panel: hard borders, block type, segmented progress bars, numbered tabs, terminal log), **Cockpit** (side rail, radial progress gauge, LED status, each thread as a lane that fills as the folder is compressed, readout counters; a bottom tab bar on phones) and **Editorial** (the morning paper: serif masthead with the date, columns instead of cards, print tables, log as a column of dispatches). The colour theme still sets the accent colour, light/dark/auto works in all of them, and **Classic** is unchanged and stays the default. Corners, spacing, font and shadows are set by the style and are greyed out while one of the new looks is on. The sign-in page now follows the saved look on a first visit too (it reads the look from the new open `GET /api/ui/look`, which holds only cosmetic fields).
- **Fix (all looks):** the archive-level figures on the Stats tab wrap under their bar, so the page no longer scrolls sideways on a phone. Long paths and error messages in **Failed folders** wrap too.

### 2026-11-21
- **Permissions:** archives and `.sfv` files now get your permissions (and owner) before they appear in the output folder, and the hidden work folder is no longer root-only. Syncthing and other apps running as 99:100 reported permission errors on them.
- **Also set the owner** (99:100, nobody:users) is now on for new installs. Existing installs keep their setting - turn it on in Settings if other apps (e.g. Syncthing) work on the archives.

### 2026-11-06
- The folder pickers now only show the folders mapped into the container. They open on a list of those folders (without the app data folder), cannot browse anywhere else, and hide links that lead out of them. **Compress folder…** refuses a folder outside them.
- New **Cancel** button on every folder that is being compressed. It cancels just that folder: the unfinished archive is deleted, the folder is left exactly as it was and the other folders carry on. Scheduled scans leave a cancelled folder alone until it changes; Run now tries it again. Stop still ends the whole run.
- **Compress folder…** now scans the folder you pick: if it has sub-folders, each sub-folder is compressed into its own archive (instead of the whole folder as one archive). A folder without sub-folders is compressed as a whole.
- A folder that fails with a RAR out-of-memory, write or disk-space error is retried once on its own after the other folders finish.
- Cancelling a job just as it starts finishing is no longer ignored, cancel also stops the file-count check, and the Status page shows "cancelling…".
- The `.Recycle.Bin` folder is never compressed, even if it is removed from the exclude list.
- A dry run no longer deletes leftover work folders.
- With the Recycle Bin action, the log shows the bin's path on the server. A delete that fails partway now says the folder was partly removed.
- The list of failed and cancelled folders can no longer lose entries when several jobs finish at once, and it drops folders that no longer exist.
- Settings are refused if an output or move folder is inside the app data folder, if a source is inside the output folder, or if a folder is not inside a mapped folder. Invalid saved folders are reset when the settings load; valid ones are kept, and only the invalid source folders are dropped.
- **Compress folder…** checks the paths you type as you type, and shows a clear message when no folders are mapped.
- The Waiting list no longer flickers, History shows cancelled counts, the "Folders deleted" statistic is now called "Originals deleted", and the Status tables scroll on narrow screens.
- Security: HTTP basic auth now counts toward the lockout and failures are logged, malformed requests get a clear error, and parallel statistics saves can no longer corrupt the stats.

### 2026-11-04
- Fix: files dated in the future (for example from a timezone mix-up on the computer that wrote them) no longer keep a folder waiting for hours. Their date is ignored and the time they arrived on the server is used. The Waiting card and the log now name the newest changed file, and warn about future-dated items.
- New **Waiting** card on the Status page: folders skipped because they changed too recently are listed with their size and a countdown to when they are old enough, soonest first. It stays until the next scan starts.
- The Status page now shows what happens to the original folders (Recycle Bin, delete, move or keep) and where: the Recycle Bin folder on your server and how many items it holds. The log names the Recycle Bin folder at the start of a run and for every folder moved there, and Stats has a Recycle Bin tile.
- The folder locations box in Settings is now live: it follows the folders you type or pick (sources, output, move folder, Recycle Bin) and shows where each one is on your server, instead of only checking the four template paths.
- The original folder now goes to the share's **`.Recycle.Bin`** by default (the place the Unraid Recycle Bin plugin uses for files deleted over SMB). Delete, move and keep are still available; existing settings are unchanged. If the share's root is not mapped into the container, Settings says so and a fresh install keeps the folders instead.
- New optional path **All shares** (`/mnt/user`, under advanced settings in the template): with it mapped, the folder pickers and **Compress folder…** can reach any share, not only the mapped folders.
- New **Compress folder…** button: pick any folder and compress it now as a one-off job, either as a single archive or as one archive per sub-folder. It ignores the scanned folders and the schedule, uses your compression settings, and lets you choose for that run only what happens to the folder afterwards and where the archive goes.

### 2026-11-03
- First release: every sub-folder of the folders you choose is compressed into its own RAR archive on a schedule or on demand.
- Settings for the compression level, solid archives, dictionary size, recovery record, RAR threads, split volumes, password (with optional file name encryption) and files to leave out.
- Each archive is tested and compared with the folder before anything is removed; a folder that changed while it was being compressed is never touched.
- CRC32 in the file name (`Show [14337E9B].rar`) or in an SFV file, for new and for existing archives; a Check CRCs button verifies them later.
- Original folders can be deleted, moved to a trash folder or kept; archives can go next to the folders or to a separate output folder.
- Web UI with live status, settings, history, statistics, 11 themes, optional login and a build number.
