# Maidehnless' Borderlands External Mod Manager (MBEMM)

**An unofficial, all-in-one external mod manager for Borderlands SDK mods.**

MBEMM simplifies downloading, installing, organising and updating mods without needing to manually manage game files. Easily switch between modded and vanilla gameplay, manage the Willow2 SDK and maintain separate mod collections for each supported game.

## Supported Games

- Borderlands 2
- Borderlands: The Pre-Sequel
- Tiny Tina's Assault on Dragon Keep: A Wonderlands One-shot Adventure

Supports Steam installations on Windows.

## Screenshots

Select a screenshot to see it at full size. These examples show the Borderlands 2 profile in MBEMM v0.2.6.

<table>
  <tr>
    <td rowspan="2" width="50%" align="center">
      <strong>Mods</strong><br>
      <a href="./screenshots/1.1.jpg"><img src="./screenshots/1.1.jpg" alt="Borderlands 2 profile with Available Mods on the left and Active Mods on the right"></a>
    </td>
    <td width="25%" align="center">
      <strong>Mod Properties</strong><br>
      <a href="./screenshots/1.2.jpg"><img src="./screenshots/1.2.jpg" alt="Loot Collision properties showing the version, GitHub repository and Redownload Mod button"></a>
    </td>
    <td width="25%" align="center">
      <strong>Browse Mods</strong><br>
      <a href="./screenshots/2.1.jpg"><img src="./screenshots/2.1.jpg" alt="Downloading Item Lights from the Willow2 Mod Database inside MBEMM"></a>
    </td>
  </tr>
  <tr>
    <td align="center">
      <strong>Game Config</strong><br>
      <a href="./screenshots/3.1.jpg"><img src="./screenshots/3.1.jpg" alt="Game directory detection, console key and optional DXVK patch settings"></a>
    </td>
    <td align="center">
      <strong>Settings</strong><br>
      <a href="./screenshots/3.2.jpg"><img src="./screenshots/3.2.jpg" alt="Profile backups, Willow2 loader controls and mod list export options"></a>
    </td>
  </tr>
</table>

## Main Features

### Mod Management

- Easily enable and disable mods using the Available Mods and Active Mods panels.
- Import mods through drag and drop, local files, folders or GitHub links.
- Automatically extract supported ZIP and RAR archives.
- Support for Python SDK mod packages and `.sdkmod` files.
- Select, move or delete multiple mods simultaneously.
- Automatically detect existing mods within the game directory.
- View and edit individual mod properties, including names, versions, descriptions and source links.

### Integrated Mod Browser

- Browse the [Willow2 Mod Database](https://bl-sdk.github.io/willow2-mod-db/) directly within the application.
- Import supported mod downloads without manually extracting or moving files.
- Check linked GitHub sources for mod updates.
- Update or redownload individual mods while retaining their active or inactive status.

### Mod Loader Management

- Automatically install the latest [Willow2 SDK](https://github.com/bl-sdk/willow2-mod-manager) when configuring a game for the first time.
- Enable or disable the mod loader without losing your selected mods.
- Check for loader updates, reinstall or remove the loader directly from Settings.
- Preserve downloaded mods and mod settings when removing the managed loader.

### Modded and Vanilla Gameplay

- Launch your game directly from the mod manager.
- Switch between modded and unmodded gameplay without manually removing files.
- Temporarily remove managed mods, the SDK and DXVK for an unmodded session.
- Automatically restore the previous managed configuration after closing the game.

### Game Configuration

- Automatically detect supported Steam game installations.
- Manually configure game directories when required.
- Change and restore the in-game console key.
- Install and manage the optional [DXVK](https://github.com/doitsujin/dxvk) graphics compatibility layer.
- Maintain independent configurations and mod collections for each game.

### Backups and Portability

- Back up and restore individual game profiles.
- Export mod lists and reset managed game profiles.
- Keep application data, inactive mods and settings in a portable `Data` folder.
- Move the application between directories while retaining its configuration.
- Remember window placement and the last selected game.

### Updates and Diagnostics

- Check for new MBEMM releases.
- Check for Willow2 SDK, enabled DXVK and linked mod updates.
- View, copy and clear both application and SDK logs.
- Access the Willow2 FAQ directly from the application.

## Download and Installation

1. Download `MBEMM-Windows-x64.zip` from the [GitHub Releases](https://github.com/Maidehnless/Maidehnless-Borderlands-External-Mod-Manager/releases) page once available.
2. Extract the entire archive into a writable folder outside your game directory.
3. Run `MBEMM.exe`.
4. Select your game and allow MBEMM to detect its installation and install the mod loader.
5. Browse or import mods, enable your desired mods and click **Play**.

The standalone Windows application includes its Python runtime and browser dependencies. A separate Python installation is not required. Keep the `_internal` folder alongside the executable. The Willow2 SDK requires the [Microsoft Visual C++ x86 Redistributable](https://aka.ms/vs/17/release/vc_redist.x86.exe).

Run your game at least once before configuring it in MBEMM.

## Supported Mod Formats

| Format | Supported |
| --- | --- |
| Python SDK mod folders | Yes |
| `.sdkmod` | Yes |
| `.zip` | Yes |
| `.rar` | Yes, subject to archive compatibility |
| GitHub mod links | Yes, for supported packages |
| Text / BLCMM mods | No |

Multi-mod archives must be imported one package at a time. Some RAR archives may require [7-Zip](https://www.7-zip.org/).

## Updating MBEMM

The standalone application checks GitHub Releases for newer versions and displays an update notice in Settings. To upgrade, close MBEMM, extract the new release into a clean directory and move your existing `Data` folder alongside the new executable.

The source-based launcher has a separate automatic updater.

## Important Notes

- MBEMM is currently a preview release (v0.2.6). Full Windows and live gameplay verification is still pending.
- Back up your game saves before installing or changing mods. Profile backups do not include save games.
- Only install mods from trusted sources. SDK mods can execute code with your user permissions.
- Keep MBEMM running during gameplay when using its temporary unmodded launch option.
- Files installed manually outside MBEMM's management may remain active during unmodded launches.
- Some mods require additional dependencies or configuration through the in-game MODS menu.
- Back up customised loader files and DLLs before installation or replacement.
- DXVK is optional and requires `-nolauncher` in your Steam launch options. Performance and compatibility vary by system.

## Useful Links

- [Download MBEMM](https://github.com/Maidehnless/Maidehnless-Borderlands-External-Mod-Manager/releases)
- [Report an Issue](https://github.com/Maidehnless/Maidehnless-Borderlands-External-Mod-Manager/issues)
- [Willow2 SDK](https://github.com/bl-sdk/willow2-mod-manager)
- [Willow2 Mod Database](https://bl-sdk.github.io/willow2-mod-db/)
- [Willow2 FAQ](https://bl-sdk.github.io/willow2-mod-db/faq/)
- [DXVK](https://github.com/doitsujin/dxvk)

## Acknowledgements

MBEMM is an unofficial community project and is not affiliated with Gearbox Software, 2K or Valve.

Thanks to the Willow2 SDK, DXVK and Borderlands modding communities for the tools and mods that make this project possible. Third-party mods, Willow2 and DXVK are downloaded separately.
