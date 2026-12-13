# Maidehnless' Borderlands External Mod Manager

**MBEMM v0.2.6 · Portable Windows preview**

Manage separate Steam profiles for Borderlands 2 (49520), Borderlands: The Pre-Sequel (261640) and Tiny Tina's Assault on Dragon Keep: A Wonderlands One-shot Adventure (1712840).

## Standalone Windows app

**Players** can download `MBEMM-Windows-x64.zip` from [Releases](https://github.com/Maidehnless/Maidehnless-Borderlands-External-Mod-Manager/releases) once published. Extract the whole ZIP to a writable folder and run **MBEMM.exe**. Keep the `_internal` folder beside the executable. The ZIP includes Python and the Qt browser. See **Portable Readme.txt** for upgrade instructions.

**To create a shareable build on Windows x64**

1. Extract the source ZIP to a short writable path such as `C:\MBEMM-build`. Use 64-bit Python 3.12, 3.13 or 3.14 with the Python launcher. Only the builder needs a Python installation.
2. Double-click **Build Windows.bat**. The first run downloads build dependencies into `.build-env`. Allow several minutes. The script uses PyInstaller in one-folder mode, checks the icons, Settings window and embedded browser, and verifies the ZIP.
3. Test **dist\MBEMM-Windows-x64.zip** in a separate folder, preferably on a Windows PC without Python. The build is unsigned. Retain the printed SHA-256 for the release post.
4. Share that ZIP through a GitHub Release. Link to the release from forums. Never zip your working installation or include your Data folder. Before publishing, review the bundled notices and [Qt distribution guidance](https://www.qt.io/development/open-source-lgpl-obligations), including [Qt WebEngine and Chromium](https://doc.qt.io/qt-6/qtwebengine-licensing.html).

The executable checks for a newer release and shows a notice under Settings. To upgrade it, extract the new app to a clean directory and move your previous Data folder beside the new executable with MBEMM closed. The existing source launcher retains its separate automatic updater.

**GitHub Actions alternative** — Commit the project including `.github/workflows/release.yml` to your repository. Under **Actions → Test and package MBEMM → Run workflow**, select the branch and run the workflow. Download the **Windows-x64** artifact and unpack it to obtain the shareable ZIP. A manual workflow run does not publish a release. Pushing a matching version tag builds and publishes both ZIPs.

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

## First launch

1. Install [64-bit Python 3.12, 3.13 or 3.14](https://www.python.org/downloads/windows/) with the Python launcher. Install the [Microsoft Visual C++ x86 runtime](https://aka.ms/vs/17/release/vc_redist.x86.exe) for Willow2. Run the game once to create its INI files, then close it.
2. Extract the entire ZIP to a writable folder outside the game. Run **Run MBEMM.bat**. It sets up a private Python environment under `Data\runtime` and downloads Qt and the other dependencies. The first start requires internet access.
3. Choose a game. MBEMM checks the standard Steam directory, registry locations, libraryfolders.vdf and Steam manifests. Browse to the root containing Binaries if needed. The beta detector starts Steam with `-nolauncher`, watches for a new matching executable under a Steam library and terminates that process after verifying its app manifest. Steam can ask for confirmation or ignore launch arguments.
4. MBEMM automatically installs the latest [Willow2 SDK](https://github.com/bl-sdk/willow2-mod-manager/releases/latest) on first detection or manual selection. If the download fails, use **Install loader** to retry. Use **Refresh** to register existing mods. Loader and DXVK installation replaces existing files at matching package paths. Back up any customised DLLs and loader configuration before choosing a game. A failed file operation rolls back, but a successful overwrite is permanent.
5. Open **Browse Mods** or **Import mod**. Download any dependencies listed on the mod page separately. Move trusted mods to the right and click **Play**. Some mods also require enabling or configuring in the in-game MODS menu.

Back up saves before changing mod sets. Keep characters that depend on modded items separate from vanilla characters. SDK mods run code with your user permissions. Only use sources and backups you trust.

## Controls

- Choose **Import mod → Select files or folders**. Click a folder to select it or double-click to browse it. Use Ctrl or Shift to select folders, ZIPs, RARs and .sdkmod files together. Click **Import selected**. MBEMM extracts ZIPs and RARs automatically and leaves the originals untouched. Inside an unpacked mod, you can also click **Import this folder**.
- You can also drop folders, ZIPs, RARs or .sdkmod files on Mods. Imported packages start disabled. ZIP and RAR archives must contain one identifiable Python package with `__init__.py`. An .sdkmod stays packed with its matching module name. Import multi-mod bundles one inner package at a time. Text/BLCMM mods are outside this manager's scope.
- Use **Import mod** to paste a GitHub repository, file page or raw link. In **Browse Mods**, click a GitHub ZIP, RAR or .sdkmod link to import it directly. Single-part, unencrypted RARs use Windows tar or 64-bit 7-Zip in its standard location. If Windows cannot read a RAR, install 7-Zip and try again.
- Click outside a mod row to clear the selection. The centre arrows act on the selection before clearing it. Use **Del** or right-click a selected row and choose **Delete** to remove all highlighted mods after a single confirmation. Hidden rows are excluded.
- Right-click a row for **Properties**. Enabling mods is immediate. Edit the name, repository, version, URL or description. The source filename and checksum are read-only. Choose **Redownload Mod** to replace the local package. When an update is detected the button changes to **Update Mod**. Either action keeps the mod in its current list, even with the loader off. Back up custom file edits before replacing a package. The button is disabled until a repository or download URL is supplied.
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

Refresh recognises Python package folders, .sdkmod archives and single-mod ZIPs and RARs. It keeps the original archive and records its hash to avoid repeated imports. Only place trusted files in the active folder. The SDK's bundled modules, settings and support files are excluded. Inspect MBEMM Logs for skipped packages or duplicates. To remove a managed item permanently use **Delete**. Missing managed files can be restored from cache.

## Launch modes and settings

**Settings → Mod Loader** shows **Install Loader** when Willow2 is absent. Once installed the row shows GitHub, **Check updates**, **Remove Loader** and **Reinstall Loader**. **Check updates** checks Willow2 for the selected profile. When installed, **Reinstall Loader** downloads the latest release again even if the version matches, keeping the current on/off state. **Remove Loader** asks for confirmation and removes managed loader files. It keeps downloaded mods, active selections, mod settings and DXVK. Removing the loader prevents automatic installation on restart for that directory. Use **Install Loader** to restore it.

**Loader on/off** on the Mods tab controls what MBEMM leaves deployed between sessions. The active selection survives disabling the loader. Disabling a mod captures the current contents of its managed package. Shared sdk_mods/settings files stay available to the SDK and are cached when switching the loader off. Loader components are identified from the release archive and excluded from the mod lists.

**Play** follows the loader switch. The arrow beside Play overrides it for one session. Unmodded launches temporarily remove the managed loader, mods and DXVK. Keep MBEMM running while playing. After the process exits, MBEMM restores the previous deployment. A 120-second timeout applies while waiting for startup. If interrupted, reopen MBEMM after closing the game. Launching directly from Steam uses whatever files are currently deployed. Manual third-party files remain outside MBEMM's control.

**Game Config** changes ConsoleKey in `Documents/My Games/<game>/WillowGame/Config/WillowInput.ini` and saves the previous INI to `Data\<AppID>\WillowInput.ini.bak`. Reset restores the original key when tracked. The optional [DXVK](https://github.com/doitsujin/dxvk) patch starts off. It installs only the x32 versions of d3d9.dll and dxgi.dll. Add `-nolauncher` in Steam launch options before enabling it. Performance and compatibility depend on hardware and drivers.

**Settings** contains profile backup, restore, export and reset. Backup ZIPs include profile settings, active flags, package contents, loader, DXVK, console key when available and the configured path. Backups exclude save games, logs and unowned files. Restore replaces the selected profile. Check the target directory first. Reset deletes managed data for that profile and retains backup archives, saves and unrelated files.

Each AppID has profile.json, an objects cache and an Available Mods folder. Keep them together. Changes use an undo journal. If recovery encounters a changed file, stop and review the conflict before continuing. The Settings button opens the data folder containing manager.log. The embedded browser never writes mods to Downloads.

## Updates and development

The source launcher checks the latest stable [MBEMM GitHub Release](https://github.com/Maidehnless/Maidehnless-Borderlands-External-Mod-Manager/releases) and accepts an asset named **MBEMM.zip** with a matching GitHub SHA-256 digest. It stages compatible application files in the local Data/versions directory. Branch commits alone do not trigger client updates. Dependency or bootstrap changes require a new full installation. Use `python main.py` in the prepared environment to run the extracted version directly.

Installed SDKs and enabled DXVK patches check for stable releases at startup. Games must be closed for updates to apply. Mod updates are offered for review. Recheck individual sources from Mods. If a GitHub check fails, the cached installation remains usable.

To publish from source, put the contents of this directory at the repository root, including .github. Update VERSION in packages.py, commit and push a matching tag such as `v0.2.6`. The included workflow runs Windows tests and attaches the source update MBEMM.zip and the standalone MBEMM-Windows-x64.zip to a GitHub Release for version tags. Run `python -m unittest -v` locally for offline tests or `python release.py` to package manually.

**Removing MBEMM** — Disable the loader and DXVK for each game first if you want to remove the deployed files. To also revert a tracked console key, use Reset profile before removal. Save any backups you want to keep outside the manager folder. Close MBEMM and delete the extracted folder, including Data. Deleting the folder alone leaves game files, previous INI backups created by older versions, any separately saved exports and the system Python installation in place.

## Preview verification

Tested with temporary installations and real Willow2 v3.8, DXVK v3.2.1 and Commander archives. The test environment was Linux with offscreen Qt. Migration was tested with temporary data and a simulated cross-drive move. The Windows batch launcher and migration of a live Windows Python environment still need testing on Windows. Windows Steam process detection, installation permissions, live gameplay, the standard web rendering path and a published self-update still require Windows verification. For a first test, use a clean installation, back up saves, try one mod, then launch unmodded once and confirm the previous state returns.

Unofficial community tool. The three supplied Steam community icons identify their respective games. Willow2, DXVK and third-party mods are downloaded separately.
