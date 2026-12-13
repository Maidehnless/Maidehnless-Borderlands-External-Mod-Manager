# Maidehnless' Borderlands External Mod Manager

**MBEMM v0.2.2 · Portable Windows preview**

Manage separate Steam profiles for Borderlands 2 (49520), Borderlands: The Pre-Sequel (261640) and Tiny Tina's Assault on Dragon Keep: A Wonderlands One-shot Adventure (1712840).

## Portable storage and upgrades

Extract the full ZIP to a writable folder such as `Desktop\MBEMM`. Run **Run MBEMM.bat** there. MBEMM keeps its files in **Data** beside the launcher. Settings → Open data folder opens this location. You can move the entire folder with MBEMM closed.

| Location | Contents |
| --- | --- |
| `Data\49520`, `Data\261640`, `Data\1712840` | Per-game profiles, cached files, inactive mods and new console-key backups |
| `Data\Backups` | Default destination for backup ZIPs and mod lists |
| `Data\settings.json` and `Data\manager.log` | Window placement, last selected game and manager log |
| `Data\runtime` | Python environment and dependencies |
| `Data\versions` | Cached MBEMM updates that share the same Data folder |
| `Data\Temp` | Temporary download and setup files |

**Upgrading from v0.2.1** — Close MBEMM and extract the updated program files into the same MBEMM folder. Keep the existing Data folder.

**Upgrading from v0.1.0 or v0.2.0** requires the full ZIP because the launcher has changed. Close the games and the old manager. Keep a backup of important profiles outside MBEMM. Launch the new batch file once. When the local Data folder is absent or empty, MBEMM moves recognised files from `%LOCALAPPDATA%\MBEMM`. On another drive it checks the copies with SHA-256 before removing originals. Keep the manager closed during the move and allow space for the copy. Unknown top-level files remain where they are. A populated local Data folder is never merged with the old folder.

Use only the new launcher after upgrading. Running an old launcher can recreate the old folder. Separate installations have independent profiles, so avoid using two copies to manage the same game directory.

**Removing MBEMM** — Disable the loader and DXVK for each game first if you want to remove the deployed files. To also revert a tracked console key, use Reset profile before removal. Save any backups you want to keep outside the manager folder. Close MBEMM and delete the extracted folder, including Data. Deleting the folder alone leaves game files, previous INI backups created by older versions, any separately saved exports and the system Python installation in place.

## First launch

1. Install [64-bit Python 3.12, 3.13 or 3.14](https://www.python.org/downloads/windows/) with the Python launcher. Install the [Microsoft Visual C++ x86 runtime](https://aka.ms/vs/17/release/vc_redist.x86.exe) for Willow2. Run the game once to create its INI files, then close it.
2. Extract the entire ZIP to a writable folder outside the game. Run **Run MBEMM.bat**. It sets up a private Python environment under `Data\runtime` and downloads Qt and the other dependencies. The first start requires internet access.
3. Choose a game. MBEMM checks the standard Steam directory, registry locations, libraryfolders.vdf and Steam manifests. Browse to the root containing Binaries if needed. The beta detector starts Steam with `-nolauncher`, watches for a new matching executable under a Steam library and terminates that process after verifying its app manifest. Steam can ask for confirmation or ignore launch arguments.
4. MBEMM automatically installs the latest [Willow2 SDK](https://github.com/bl-sdk/willow2-mod-manager/releases/latest) on first detection or manual selection. If the download fails, use **Install loader** to retry. Use **Refresh** to register existing mods. Loader and DXVK installation replaces existing files at matching package paths. Back up any customised DLLs and loader configuration before choosing a game. A failed file operation rolls back, but a successful overwrite is permanent.
5. Open **Browse Mods** or **Import mod**. Download any dependencies listed on the mod page separately. Move trusted mods to the right and click **Play**. Some mods also require enabling or configuring in the in-game MODS menu.

Back up saves before changing mod sets. Keep characters that depend on modded items separate from vanilla characters. SDK mods run code with your user permissions. Only use sources and backups you trust.

## Controls

- The three header icons switch profiles. Hover for a second to see a title. The last selected profile reopens on Mods.
- Use Up/Down to navigate, Shift for a range, Ctrl for independent selections, Ctrl+Shift to extend a range and Ctrl+A for the full list. Tab changes lists. Right enables and Left disables. Double-click, drag between lists or use the centre arrows. Lists are alphabetical. MBEMM does not change SDK load order.
- Drop folders, ZIPs or .sdkmod files on Mods. Imported packages start disabled. ZIPs must contain one identifiable Python package with `__init__.py`. An .sdkmod stays packed with its matching module name. Import multi-mod bundles one inner package at a time. Text/BLCMM mods are outside this manager's scope.
- Right-click a row for **Properties** or **Delete**. Enabling mods is immediate. Deletion asks for confirmation. Edit the name, repository, version, URL or description. The source filename and checksum are read-only. A fresh download replaces the local package and disables it. Back up custom edits first.
- A blue circle indicates a linked source, a green tick indicates a match, an amber arrow means a change, a grey dash means manual updates, and a red exclamation means a check failed. Checks use GitHub release assets or the linked file's SHA-256. Tags and internal versions can differ. Raw links can require a full download to compare. API limits, short-lived links and ambiguous assets can prevent detection.
- The browser uses an off-the-record Qt WebEngine profile. Click the address to copy it. Back, Forward, mouse navigation buttons and Alt+Left/Right navigate. The circular arrow or F5 refreshes the current page. Alt+Home returns to the [database](https://bl-sdk.github.io/willow2-mod-db/). If Chromium cannot reach it, MBEMM attempts a simplified view with limited scripts and filters. Links and selections persist across tabs during the session. Downloads are staged privately and imported into the profile selected at download time.
- The left **Logs** button reads MBEMM’s `manager.log`. The right **Logs** button reads the current game’s `Binaries/Win32/Plugins/unrealsdk.log`. Both have Clear Logs, Copy Logs and Close. Close the game before clearing the Willow2 log. The footer also links to the [FAQ](https://bl-sdk.github.io/willow2-mod-db/faq/).

## Refresh local mods

Close the game and click **Refresh** beside **Import mod**. This scans the selected profile only. It is separate from **Check updates**, which checks online sources.

| Folder | Result |
| --- | --- |
| `<game>\sdk_mods` | Active Mods |
| `Data\<AppID>\Available Mods` | Available Mods |

Use **Settings → Open data folder** and open the numbered profile folder. AppIDs are listed at the top of this guide. Moving a mod between panels moves its managed files between the folders. If the loader is off, active packages are cached until it is turned on. Refreshing a new package in the game's folder while the loader is off also moves it into that cache.

Refresh recognises Python package folders, .sdkmod archives and single-mod ZIPs. It keeps the original ZIP and records its hash to avoid repeated imports. Only place trusted files in the active folder. The SDK's bundled modules, settings and support files are excluded. Inspect MBEMM Logs for skipped packages or duplicates. To remove a managed item permanently use **Delete**. Missing managed files can be restored from cache.

## Launch modes and settings

**Loader on/off** controls what MBEMM leaves deployed between sessions. The active selection survives disabling the loader. Disabling a mod captures the current contents of its managed package. Shared sdk_mods/settings files stay available to the SDK and are cached when switching the loader off. Loader components are identified from the release archive and excluded from the mod lists.

**Play** follows the loader switch. The arrow beside Play overrides it for one session. Unmodded launches temporarily remove the managed loader, mods and DXVK. Keep MBEMM running while playing. After the process exits, MBEMM restores the previous deployment. A 120-second timeout applies while waiting for startup. If interrupted, reopen MBEMM after closing the game. Launching directly from Steam uses whatever files are currently deployed. Manual third-party files remain outside MBEMM's control.

**Game Config** changes ConsoleKey in `Documents/My Games/<game>/WillowGame/Config/WillowInput.ini` and saves the previous INI to `Data\<AppID>\WillowInput.ini.bak`. Reset restores the original key when tracked. The optional [DXVK](https://github.com/doitsujin/dxvk) patch starts off. It installs only the x32 versions of d3d9.dll and dxgi.dll. Add `-nolauncher` in Steam launch options before enabling it. Performance and compatibility depend on hardware and drivers.

**Settings** contains profile backup, restore, export and reset. Backup ZIPs include profile settings, active flags, package contents, loader, DXVK, console key when available and the configured path. Backups exclude save games, logs and unowned files. Restore replaces the selected profile. Check the target directory first. Reset deletes managed data for that profile and retains backup archives, saves and unrelated files.

Each AppID has profile.json, an objects cache and an Available Mods folder. Keep them together. Changes use an undo journal. If recovery encounters a changed file, stop and review the conflict before continuing. The Settings button opens the data folder containing manager.log. The embedded browser never writes mods to Downloads.

## Updates and development

The launcher checks the latest stable [MBEMM GitHub Release](https://github.com/Maidehnless/Maidehnless-Borderlands-External-Mod-Manager/releases) and accepts an asset named **MBEMM.zip** with a matching GitHub SHA-256 digest. It stages compatible application files in the local Data/versions directory. Branch commits alone do not trigger client updates. Dependency or bootstrap changes require a new full installation. Use `python main.py` in the prepared environment to run the extracted version directly.

Installed SDKs and enabled DXVK patches check for stable releases at startup. Games must be closed for updates to apply. Mod updates are offered for review. Recheck individual sources from Mods. If a GitHub check fails, the cached installation remains usable.

To publish from source, put the contents of this directory at the repository root, including .github. Update VERSION in packages.py, commit and push a matching tag such as `v0.2.2`. The included workflow runs Windows tests and attaches MBEMM.zip to a GitHub Release for version tags. Run `python -m unittest -v` locally for offline tests or `python release.py` to package manually.

## Preview verification

Tested with temporary installations and real Willow2 v3.8, DXVK v3.2.1 and Commander archives. The test environment was Linux with offscreen Qt. Migration was tested with temporary data and a simulated cross-drive move. The Windows batch launcher and migration of a live Windows Python environment still need testing on Windows. Windows Steam process detection, installation permissions, live gameplay, the standard web rendering path and a published self-update still require Windows verification. For a first test, use a clean installation, back up saves, try one mod, then launch unmodded once and confirm the previous state returns.

Unofficial community tool. The three supplied Steam community icons identify their respective games. Willow2, DXVK and third-party mods are downloaded separately.
