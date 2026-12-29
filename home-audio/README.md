# Concento Linux — Installation and usage guide

**Current version: 4.1.0rc1 (4.1.0 RC1)** · [Project overview and screenshots](../README.md)

Concento Linux is a local web interface for Yamaha MusicCast devices. It uses the Yamaha Extended Control (YXC) API directly over HTTP. The Ubuntu host serves the interface and sends control requests; it does not relay or process music.

## Requirements

- Python 3.10 or later (standard library only).
- Yamaha MusicCast devices already configured on the home network.
- A computer or server that remains available while the app is in use.
- A browser (including Safari on iPhone).
- A trusted local network with access between the server, phone and audio devices.

The original installation uses two R-N602 receivers, one R-N402D receiver and two YAS-306 soundbars on a seven-node Deco M9 Plus mesh. The general controls use reported device capabilities; other MusicCast models have not been tested.

## Installation on Ubuntu

Upgrading an existing installation? Read the [4.0.0 release notes and backup/rollback instructions](../docs/4.0.0-release-notes.md) first.

Clone the repository, then enter the application directory (authenticate if required):

```bash
git clone https://github.com/mjtkeijsers/YamahaMusicCastApp.git
cd YamahaMusicCastApp/home-audio
```

If necessary, install Python using `sudo apt install python3`. The server does not require pip packages or Node.js.

### Demo mode

```bash
python3 server.py --demo --host 127.0.0.1
```

Open http://127.0.0.1:8765 on the same computer. Demo mode simulates Yamaha devices and does not send commands to your real receivers or persist their configuration. Use Settings → Presets to create up to six listening presets in demo mode. Stop with Ctrl+C.

### Start the live service

Use the server's actual local IPv4 address. The example below is the address in the owner's installation:

```bash
bash install-ubuntu.sh 192.168.1.63
sudo loginctl enable-linger "$USER"
```

The installer creates a user systemd service named `home-audio` and binds it to the specified LAN address. The second optional argument is the TCP port (default 8765). Run it as your normal user. If systemd reports a unit-file error, inspect the generated service (`systemctl --user cat home-audio`) and correct its paths before reloading and starting it. If the project directory is moved, update the service paths or rerun the installer.

```bash
systemctl --user daemon-reload
systemctl --user enable --now home-audio
systemctl --user status home-audio --no-pager
journalctl --user -u home-audio -f
```

For manual operation, `python3 server.py --host 192.168.1.63 --port 8765` starts the live application in a terminal. On Windows, use `py -3 server.py` with the appropriate host argument; macOS and Linux can use `python3`. The default host is all interfaces, so specify a trusted LAN address where possible.

Use a local firewall rule restricted to the actual trusted subnet if needed. Do not forward the port to the internet.

### Parallel live testing

To test a development worktree with real Yamaha players, copy the production `home-audio/config.json` into that worktree's own `home-audio/config.json` (do not overwrite an existing test configuration), then launch the development server on another LAN port:

```bash
python3 home-audio/server.py --live-test --host 192.168.1.63 --port 8766
```

The blue icon and a persistent live-test banner distinguish the development server from the production gold Concento icon. Unlike demo mode, this sends real receiver commands. Although local configurations are independent, both servers control the same physical players and stored Yamaha radio presets. Avoid simultaneous commands from production and test; deleting or moving receiver favourites changes them for both servers.

## iPhone setup

1. Connect the iPhone to the same normal home Wi-Fi (not an isolated guest network).
2. Open `http://192.168.1.63:8765` in Safari, replacing the IP address as appropriate.
3. Use Share → Add to Home Screen; choose Open as Web App if offered.
4. Open Concento Linux from its gold Concento icon. In demo and live-test modes the matching Concento emblem is blue, both on the Home Screen and in browser tabs. If the Home Screen icon is cached, remove only that shortcut and add it again.

The server must remain available. This is a local web app, not an offline or native iOS application. Music continues playing on Yamaha devices even if the web app closes.

## Device configuration

1. Power on the Yamahas and enable Network Standby where supported.
2. Scroll down to Concento Linux & Settings (gear icon). Select **Discover devices** to discover devices using SSDP multicast (UDP 1900).
3. If discovery misses a device, enter its local IPv4 address manually.
4. Give each device a unique, recognisable room name.
5. Assign Main (turntable input) and Satellite (RCA cable to the second receiver), and save the settings.

Settings groups Appearance, Rooms, Vinyl, and all six Presets. Room/Vinyl/speaker edits are saved with **Save settings**; browser language and colour theme, preset edits and Vinyl artwork keep their existing immediate-save behavior. Draft room and Vinyl fields are retained when discovering, adding or forgetting devices or visiting the preset editor. A stale shared settings form must be reopened before saving. An empty player list links directly to the discovery/manual-IP setup.

Yamaha owns the room names. Opening Settings or tapping the dashboard's Refresh control reads names independently from verified configured players, without waking or changing any player. Unreachable or mismatched devices retain their cached display names. Ordinary background status polling does not perform the extra name reads.

Edit names in Settings and tap **Save settings** to write only the names deliberately changed. Every edited name must contain 1–64 UTF-8 bytes and no control characters. Validate all edited identities and current names before writing, then recheck each receiver immediately before a write and verify its name afterwards. If a batch fails, confirmed edits remain saved; the failed field is identified, outstanding edits stay in the form, and no write is automatically retried. A stale edit from another browser or an external rename is refused rather than silently overwritten. A focused unchanged field is not overwritten by late reads; after leaving that field it follows the latest read. Speaker labels and listening presets are independent of Yamaha names.

Other browsers and current Concento iOS installations read the same Yamaha names on explicit refresh. Local configuration caches the last verified name and device identity; discovery still preserves known positions and preset assignments. Newly added devices read the direct main-zone name, with aggregate-name/model fallback when unavailable. The old manual name import and synchronization switch are no longer needed.

Reserve the server and device IP addresses in your router, especially on a mesh network. The local `config.json` stores the device list and assignments; it is intentionally excluded from Git. Back it up separately; never commit your runtime configuration. Device controls and available inputs depend on firmware capabilities.

## Searching Internet radio

When the active receiver or soundbar is playing Net Radio, tap **Search radio stations** in its own row below the favourites grid. The compact search dialog dismisses the keyboard on submission and leaves margins on small screens. Enter a station name or keyword, such as `christmas` or `lounge`. Results come from the device’s Net Radio catalogue, not the saved or recently played stations. Station thumbnails are displayed when supplied by the device. Use **More results** to browse the next page, and select a station to start playback without altering the current group. The query is case-insensitive; results depend on the Yamaha firmware and catalogue service. If the device does not advertise a search entry, the app reports that search is unsupported. Saved favourites and recent history remain available in separate grids of up to eight favourites and eight recent stations. To store the currently playing station, use **+ Save current** above the favourites grid. After eight radio favourites, saving another station is refused with a localized message; delete an unwanted radio favourite first. Non-radio slots do not count toward the radio limit, and no existing preset is removed automatically.

## Colour theme

In Settings, directly below Language, choose **Colour theme**: Classic Green (default), Ice Blue, Soft Red or Classic Silver. The entire dark interface changes immediately, including backgrounds, buttons, volume accents and dashboard cards. The choice is saved locally in the browser or installed web app, independently of language and layout. No need to press Save Settings; playback and shared server settings are unaffected.

## Interface language

Open Settings (gear icon). The first option is **Language** (Taal in Dutch): Nederlands, English, Deutsch,
Français or 繁體中文 (Traditional Chinese). The change is immediate, no Save Settings button is needed, and the preference is stored in local
browser storage. Dutch remains the default; each browser or installed web app can use its
own language without changing shared device settings. User-defined names, preset names,
music metadata, station names, protocol identifiers, and custom input labels are not
translated (PHONO uses a fixed label). Native operating-system dialogs and unrecognized technical device errors
retain their original language.

## Dashboard layout

**Editing radio favourites:** Long-press a favourite (or select **Edit favourites**) to enter edit mode without playing the station. The favourites wobble unless reduced motion is enabled. Drag a favourite to another tile and release to move it; the preview is local and only the drop sends a receiver command. On touch browsers that cancel dragging during the first long press, release to leave edit mode active and then drag. Keyboard and mouse users can also use the arrow buttons to move one position at a time. The grey minus button removes the favourite from its actual receiver slot. Tap **Done**, press Escape or tap outside the grid to leave edit mode; an outside tap is consumed rather than playing another station or operating a control. The receiver list is checked before every edit and read back afterwards. A move crossing a non-radio preset is rejected rather than shifting it; stale edits and unconfirmed writes are reported and the favourites are refreshed without retrying the write. Demo mode includes three simulated stations for safe testing.

Tap a section heading or its chevron to expand or collapse Presets, Radio favourites and Media Players. Recently played radio stations have their own independent disclosure. Collapsed sections use compact themed cards. Expanded sections have no surrounding card, allowing their controls to use the full available width. These sections start expanded. Now Playing and master volume always remain visible. Tap the always-visible Settings row at the bottom of the dashboard (theme-coloured gear icon) to open the settings dialog directly. Each browser remembers its own layout locally, even after reloading or switching languages. Collapsing a section hides its controls without changing playback, device settings, or polling behaviour.

## Everyday controls

| Control | Behaviour |
| --- | --- |
| Now Playing | Uses the verified active leader when available. Shows track, artist, album and artwork when metadata is available. |
| Playback | Previous, play/pause and next when the source reports support for the command. Spotify Connect can still be used to select music. |
| Master volume | Adjusts the current linked group, the active RCA vinyl pair or the selected playback device. Relative per-room volume offsets are preserved where possible, within device limits. |
| Media Players | Automatic power/group lifecycle, individual volume, mute and the verified active leader’s source list. Sliders send coalesced updates while being moved. Room cards keep the saved device order across power, grouping, and connectivity changes; rediscovery at a new IP preserves the same position. Capability-aware mute sits beside power and verifies the target identity and actual mute status. |
| Sound Field | Choose firmware-reported modes when supported (for example Stereo on the YAS-306). |
| Speakers A/B | Independently switch supported stereo receiver outputs. Highlighted buttons indicate the active speaker outputs; status is read from the receiver. Unavailable or standby controls are disabled. |
| Radio favourites | When the playback target is on Net Radio, select one of up to eight saved or eight recent stations, or use **Search radio stations** to find new stations. Save the playing station in an available Yamaha preset slot, up to eight radio favourites. No existing preset is overwritten. |

Long titles scroll only when necessary; short titles stay still. The interface respects the operating system's Reduce Motion preference. Now Playing and the active leader’s room card have separate source menus; followers and standby rooms have no source selector. The player card independently checks the reported distribution role, and a change of source or group replaces even a focused obsolete selector. After upgrading, fully reload any already-open home-screen app.


### Automatic player power

- From all standby, power on one room: its verified usable volume range starts at 25%, rounded to its advertised step and current maximum.
- With exactly one active MusicCast source, power on another room to link it to that leader at the leader’s current usable-range percentage. Power off a follower to unlink it before standby without adjusting volume; power off a leader to detach and stop only its own group.
- Power acts on a fresh identity, power and distribution snapshot. A stale dashboard, missing device, incompatible link capability, external AirPlay source or competing active sources can prevent automatic linking before any write. When the house begins with competing standalone sources (for example after a physical control or failed join), select an exclusive listening preset, use Now Playing all-off, or turn off the extra rooms before joining another player.
- On wake, the server confirms power with up to 21 read attempts and waits two seconds for Yamaha control readiness, matching the native RC1. Whole-number volume settings are encoded as integers; fractional steps are preserved. No volume command is sent if the receiver already has the desired volume. The same wake grace is used by exclusive presets, explicit resume, Whole House and Resync.
- The individual player power button opens a centered, localized dialog with the player name immediately for both wake and standby; the spinner is above the message. Now Playing all-off and explicit resume, preset activation, Vinyl, Whole House and Resync also use a dialog with dimmed background. Power progress stays visible through the command and a fresh status read (including when an older poll is in flight), then closes without an additional generic success toast. The dialog prevents conflicting interaction while the request is in flight, supports reduced motion, and leaves errors visible. Mute and volume updates do not open a dialog or move the player cards. The former manual Link/Unlink buttons are no longer in the player cards.
- Dormant standalone client IDs are cleared only for the player explicitly being woken. Power and distribution writes are not retried automatically; if confirmation fails, inspect the actual state before trying again. The manual Create group panel and All off shortcut are no longer displayed; use player power, presets or the explicit Now Playing power action.


### Verified Now Playing standby and resume

The Now Playing power button switches all verified active scopes to standby, including a configured RCA Vinyl pair or independent players activated by physical controls. The app follows the one-source simplicity paradigm: app room power joins the single verified active source rather than creating independent playback, a room can leave the group, and an exclusive preset restores the one-source configuration by putting unselected rooms in standby. Competing sources block automatic joining, source selection and radio/transport commands, not the explicit whole-house standby action. Unknown identities, inconsistent topology or unsupported required power controls still block unsafe operations. Only a single valid listening selection is remembered when all players are confirmed off; when independent sources were active, no selection is guessed and any previous resume selection is cleared. A last leader's individual power-off also remembers a verified selection when the entire household enters standby.

The server remembers a matching saved preset (including the selected preset's starting volumes), an unsaved manual group and source without guessed starting volumes, or the original Main/optional Satellite Vinyl identities. Presets that have been edited or deleted, unknown/replaced devices, changed Vinyl assignments and incompatible capabilities prevent resume. The button restores only by explicit request; reloading the browser, starting the server or polling devices never wakes players.

The optional `standby_selection` field is stored in the worktree's own `config.json` only after a confirmed shutdown. Keep this file private and retain a backup before using the development version. A failed write/readback is reported and never retried automatically: check the real devices and refresh before retrying. Older versions ignore the new field; restore the pre-upgrade backup if rolling back the configuration.

### Verified source selection and Spotify

Source changes are available only for the verified active leader. Now Playing offers radio and Spotify first; in a linked group it additionally offers only the supported network/media inputs (Juke, Qobuz, Tidal, Deezer, server, Bluetooth and USB). A standalone player and the leader’s room card offer all supported selectable inputs; AirPlay, Napster and MusicCast Link are never offered. PHONO is a fixed label in Now Playing, while the leader's room card can select a different supported source. Current external AirPlay is still displayed, and an explicit supported preset may replace it. The radio panels sit directly below Now Playing.

The observed household context and freshly read capabilities must still match when a source selection is submitted. Selecting a different source explicitly, activating a Spotify preset or explicitly resuming a Spotify selection waits for the selected input and Spotify play-info readiness. Already playing Spotify needs no play command. Otherwise the server sends at most one play command after readiness and verifies readback; a timeout or changed topology is reported, not silently retried. Selecting the already active source is a no-op, so paused Spotify is not restarted by selecting the same input, polling, refresh or an external source change. Use play/pause for an intentional playback change. An explicit preset or resume may start paused Spotify.

Vinyl, saved presets and standby resume share the verified exclusive activation path: matching active linked groups are retained, affected distributions are detached and only targeted dormant clients have stale IDs cleared. All unused rooms must be confirmed in standby before new playback. The receiver/service can still decline or fail to confirm playback; check actual state before retrying.

## Speaker A/B outputs

Receivers that return boolean `speaker_a` and/or `speaker_b` status in `system/getFuncStatus` display independent controls in their room card. The R-N602 and R-N402D in the example installation report both outputs; YAS-306 soundbars do not. In **Settings → Speaker names (A/B)**, give each output a meaningful local name (for example Inside or Terrace) and save Settings. Labels are stored by Yamaha device ID rather than IP or room name. Clearing a label restores its default. Both outputs play the same receiver source at the receiver's shared volume; switching does not change sources, volume, groups or presets. No output is switched automatically when saving labels or activating a preset. Controls are disabled while the receiver is in standby or the output status is unavailable. The app verifies the device identity and reads back the result after a switching command. A/B support is detected from the actual Yamaha API, not a hardcoded model list.

## One-tap presets

| Preset | Behaviour |
| --- | --- |
| Vinyl | Detaches known MusicCast groups and puts unused rooms into confirmed standby before powering on Main and the optional Satellite, selecting PHONO on Main and CD (`line_cd` where advertised, otherwise `cd`) on Satellite. The RCA cable carries the sound; no digital Link is created between the pair. |
| Whole house | Links all configured compatible rooms to the verified active leader. From all standby, uses the first eligible saved player with a supported source. Its subtitle displays the active source. |
| Resync | Rebuilds the verified active group only, preserving its source, membership, name and volumes. It does not measure or change Yamaha's audio buffering or timing. |

Both group shortcuts require a fresh observed household context and verified identities, supported inputs and complete distribution topology. Unavailable, incompatible, ambiguous or externally changed sources are refused rather than silently switching the leader. A supported preset can resolve competing active sources. A complete Whole House group is retained; Resync deliberately rebuilds only its current group. Targeted stale standby client IDs are released with confirmation before wake. Neither shortcut writes volumes, changes the leader input or starts Spotify. A failed write is not automatically repeated or rolled back; inspect actual player state before retrying. Preset activation has a named progress notice throughout the command and refresh. The retired manual grouping API commands remain for isolated legacy compatibility but have no dashboard controls.

Example user-configured presets (not built-in defaults):

| Preset | Behaviour |
| --- | --- |
| Morning Mood | Detaches existing groups and activates only Slaapkamer Soundbar TV with Spotify; other rooms are placed in standby. |
| Daily Spots | Woonkamer Receiver RN602 as leader, linked to Woonkamer Receiver RN402 and Woonkamer Soundbar, with Spotify selected; all other configured rooms go into standby. |
| Daily Net | Same three-room group, with Net Radio selected; all other configured rooms go into standby. |

The six listening preset slots are editable under **Settings → Presets**. Set a name, icon, ordered room list, source for the first room and optional starting volume for each room (percentage of the advertised device volume range, subject to the receiver's current maximum). Leave volume blank to retain existing levels. The first room is the leader; other selected rooms join it through MusicCast Link. Saving or deleting a preset does not send audio control commands. Activation validates room identities and capabilities, detaches affected groups, and confirms unused rooms are in standby before starting the selected rooms. A matching active linked group is retained. If standby fails, every unused room receives an independent attempt, no write is retried, and the new playback is not started. MusicCast streaming sessions still depend on the receiver/service.

New installations start with six empty slots; the application does not infer presets from room names. On upgrade, legacy slot IDs are normalized without changing the preset name, icon, room order, first source, device IDs or starting volumes. Older separate-source/non-exclusive presets are migrated to a single exclusive source: follower sources and the legacy mode and exclusive fields are discarded in memory. A legacy first source that is no longer selectable must be changed in the editor before activation. **Back up `config.json` before upgrading.** The migrated configuration is written on the next normal save; to roll back to an older version, restore the backup rather than loading the migrated file. Device IDs rather than names or IP addresses are persisted in local `config.json`; rediscover devices after an IP change. Forgetting a device does not silently rebind its presets. Deleted presets are not recreated.

Vinyl is a separate, exclusive optional shortcut with Main alone or the optional Main/Satellite RCA configuration. It does not change A/B speaker selection or volume. If any unused room fails to enter standby, the controller attempts the other unused rooms and refuses to start new Vinyl playback. Hide or show it under **Settings → Vinyl → Show Vinyl preset**, then save Settings. Hiding it does not change the receivers or delete their assignments. It defaults to visible when Main is configured. Whole House and Resync use the verified active leader.

For a personal vinyl image, open **Settings → Vinyl → Vinyl artwork**, choose a photo, and the app immediately saves it locally. A preview and remove button are available in the same section. The browser converts supported images to JPEG (up to 512 pixels on the longest side); no additional Python dependencies or external image services are needed. The image is stored in the local configuration and appears when the configured Main is on and using PHONO. Spotify and internet radio artwork remain unchanged. As with other local settings, keep your configuration file private.

## API and implementation

Control requests use the `/YamahaExtendedControl/v1/` prefix. The app discovers advertised capabilities using system and main endpoints, then uses distribution and netusb endpoints for groups and media.

- `system/getDeviceInfo`, `system/getFeatures`, `system/getNameText`, `system/setNameText`
- `system/getFuncStatus`, `system/setSpeakerA`, `system/setSpeakerB`
- `main/getStatus`, `main/setPower`, `main/setInput`, `main/setVolume`, `main/setMute`, `main/getSoundProgramList`, `main/setSoundProgram`
- `dist/getDistributionInfo`, `dist/setClientInfo`, `dist/setServerInfo`, `dist/startDistribution`
- `netusb/getPlayInfo`, `netusb/setPlayback`, `netusb/getRecentInfo`, `netusb/getPresetInfo`, `netusb/recallRecentItem`, `netusb/recallPreset`, `netusb/storePreset`
- `netusb/getListInfo`, `netusb/setListControl`, `netusb/setSearchString` (internet radio catalogue search)

Use Settings → API diagnostics per device to see detected inputs, firmware, volume limits and available sound fields. The app checks reported capabilities and displays errors from the API rather than assuming success.

Reference documentation used during development:

- [Yamaha MusicCast compatibility list](https://nl.yamaha.com/nl/download/files/2916045/)
- [Yamaha Extended Control API — Basic specification (public copy)](https://ccforum.userecho.com/uploaded/file/16006/4/1087/366923bcf3af8bdc3a78d534d7f9162a.pdf)
- [Yamaha Extended Control API — Advanced specification (public copy)](https://community.symcon.de/uploads/short-url/vRXaJXAn6vI2DSQYMHF0aqLbdir.pdf)

## Security and privacy

The app is intended for a trusted private LAN only. It has no user login, no TLS and no cloud application backend. A request token and Host/Origin checks provide limited protection against ordinary cross-site requests, not against other users on the same LAN. Do not use public Wi-Fi, port forwarding or a public tunnel to expose this service. Spotify and internet radio still rely on their respective online services; radio tile and search artwork is fetched by the local server from static.airable.io over HTTPS only, with no redirects, a 512 KiB image limit, raster checks and a bounded in-memory cache. Unavailable logos retain station text; receiver-served Now Playing artwork is unchanged.

## Troubleshooting

- **App unreachable:** check the systemd service, LAN IP, firewall and Wi-Fi client isolation.
- **Device not discovered:** add its current address manually and check multicast reachability.
- **Device offline in standby:** check Network Standby or wake it manually.
- **Playback command unavailable:** use a source that supports the command, or use Spotify Connect / the original MusicCast app to choose content.
- **Audio out of sync:** try Resync. The app cannot fundamentally repair Yamaha's internal audio clocks or buffers. The analogue RCA Vinyl preset avoids network distribution between the two connected receivers.
- **Configuration reset:** stop the service, make a private backup of `config.json` outside the repository, then remove or rename the local config and start the service again. Reconfigure the room assignments.

## Project structure and tests

| Path | Purpose |
| --- | --- |
| `server.py` | Thin compatibility entry point, used by the existing systemd service. |
| `home_audio/transport.py` | HTTP requests, local IP validation and SSDP discovery. |
| `home_audio/devices.py` | Device capabilities, configuration, status and controls. |
| `home_audio/groups.py` | Group topology, linking, unlinking and rollback. |
| `home_audio/presets.py` | Vinyl and generic listening preset preparation. |
| `home_audio/listening.py` | Verified exclusive listening activation shared by presets, Vinyl and resume. |
| `home_audio/sources.py` | Leader-only source selection and explicit Spotify readiness. |
| `home_audio/speakers.py` | Speaker A/B capability detection, switching and local label validation. |
| `home_audio/preset_config.py` | Preset validation, persistence and neutral slot-ID normalization. |
| `home_audio/room_names.py` | Stable preset assignments, local and Yamaha names, read-back verification. |
| `home_audio/media.py` | Transport commands and radio favourites. |
| `home_audio/radio_search.py` | Yamaha catalogue browsing, search, pagination and validated station selection. |
| `home_audio/controller.py` | Routes browser actions to business logic. |
| `home_audio/http.py` | HTTP interface, request validation and CLI. |
| `home_audio/demo.py` / `types.py` | Device simulator and shared type definitions. |
| `static/index.html` | Application structure. |
| `static/app.js` | Interface, state refresh, live controls and interaction. |
| `static/style.css` | Responsive visual design. |
| `static/concento.png`, `static/concento-blue.png` | Gold production and matching blue demo/live-test Home Screen artwork. Dedicated `*-tab-16.png`, `*-tab-32.png` and `*-tab.ico` assets serve browser tabs, including the conventional `/favicon.ico` fallback. Legacy silver assets are retained. |
| `install-ubuntu.sh` | User systemd installation. |
| `test_home_audio.py`, `test_business.py`, `test_transport.py` | Automated regression tests using simulated Yamaha devices and local HTTP requests. |

## Spotify Connect group names

Linked listening presets use their configured name, and Whole house uses its own label. Manual grouping and quick Link/Unlink use the leader name and actual number of additional rooms. Verified dashboard Resync retains its current confirmed non-empty group name; otherwise it recalculates the room count. Yamaha firmware must support `dist/setGroupName`. Naming errors are logged without interrupting playback or undoing grouping.

## Development and quality checks

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and Node.js
for development only. uv can use an existing Python 3.10+ installation or
manage a compatible interpreter. From the repository root:

```bash
make dev                      # sync .venv from uv.lock (Ruff, Pyright, coverage.py)
make hooks                    # activate local Git pre-commit checks
make lint                     # Ruff lint/format, Pyright, JavaScript syntax
make test                     # Python and JavaScript tests; 80% Python coverage gate
make clean                    # remove generated Python and coverage caches
make install HOST=192.168.1.63 PORT=8765  # install/restart the Ubuntu user service
```

`make install` defaults to the owner's LAN address and port; change HOST for other
installations. It does not install development tools. Run as a normal user.
Enable linger separately if the service must run after log-out.

Development dependencies are declared in `pyproject.toml` and the complete
Python dependency resolution is committed in `uv.lock`. `make dev` uses
`uv sync --locked` so unexpected lockfile changes fail rather than silently
updating dependencies. You can also use `uv run --locked ruff check home-audio`
or `uv run --locked pyright` directly. If migrating an existing development
checkout, `make dev` synchronizes its existing `.venv`; no activation is needed.
To intentionally update tools, edit their versions in `pyproject.toml`, run
`uv lock`, then run lint and tests and commit both files. The lockfile covers
Python dependencies, not Node.js itself.

The application has no third-party runtime dependencies. The Ubuntu systemd
service continues to use system Python; neither uv nor a virtual environment is
required for production. Development-tooling-only updates require no restart.

The local hook runs lint and type checking before each commit after `make hooks`.
The GitHub Actions workflow runs the same checks and unit tests on push and pull
request, on Python 3.10 and 3.12. The Python type configuration uses Pyright's
standard mode, typed configuration records, a transport protocol and annotations
for function signatures. External Yamaha and browser JSON is intentionally typed
as a dynamic mapping at that boundary, not a claim that arbitrary device payloads
are fully statically validated.

Coverage measures all application Python files, including the HTTP and transport
layers, entry point and simulator; test files are excluded. Branch coverage is
enabled, with the combined statement/branch score failing below 80%. Tests
exercise actual control decisions and API commands, including volume limits,
source activation, config persistence, device identity migration, group rollback,
incremental unlinking, personal presets, radio slot selection, network failures
and request validation. Radio search tests cover catalogue navigation, pagination
and validated station selection. There is no physical hardware or Spotify account in CI.

The owner has tested the live installation on receivers, soundbars and iPhone,
including internet radio catalogue search and the compact mobile search dialog.
JavaScript is syntax-checked and covered by dedicated Node.js regression tests
for room ordering, translations, dashboard disclosure and radio search. JavaScript is not included in
Python coverage.

## Updating the installed copy

From the repository root, review local changes and pull the latest committed version:

```bash
git status --short
git pull --ff-only
```

Restart the service after changes to the Python backend; refresh the browser after frontend changes. Documentation-only updates require no restart. Keep your local configuration separate from Git history.

## Project credits

Created with ChatGPT through prompting and iterative collaboration, without manual application coding by the repository owner. GPT-6.2 is the model used in the current development session. The owner defined the requirements, made design decisions, deployed changes and verified them on real hardware. See the [project overview](../README.md).

## License and responsible use

The project is distributed under the [MIT License](../LICENSE). You may use,
modify and redistribute the project software, including commercially, subject
to retaining the license and copyright notice. The software is supplied as is,
without warranty or promised support; the license's limitation of liability
applies to the extent permitted by applicable law.

Concento Linux is an independent, unofficial project that controls real audio
equipment. Back up your settings, start at a safe listening level and use demo
mode for simulated testing. Run the application only on a trusted local
network. Third-party marks and externally supplied artwork are not licensed
by this project; see the [project license notice](../README.md#license-and-disclaimer).




## Maintaining translations

All five languages share one source of truth: `static/translations.json`. Its `ui` section
uses stable Dutch source-text keys; each entry must contain `nl`, `en`, `de`, `fr`, and
`zh-Hant`. Use a `data-i18n` attribute for static HTML, `data-i18n-aria-label` (or
`data-i18n-alt`, `data-i18n-placeholder`) for accessible attributes, and `t("key", {name: value})`
for JavaScript. Keep placeholders such as `{n}` and `{name}` identical across languages;
never concatenate translated word fragments when word order may differ.

Controller messages and errors belong in the catalogue's `server` section. The HTTP
response layer localizes known message templates based on the client language header.
Use a full message or a template with named placeholders; never translate Yamaha protocol
values or user-supplied names. For a new message template, add a regression test with
realistic parameters. New static UI text, direct controller errors, missing translations
and placeholder mismatches are checked by `make test`. Review dynamic GUI text and
all five translations as part of every UI change. Test long labels at iPhone width.



### Try the interface without Yamaha hardware

Open **Settings → About → Open demo mode** for a temporary, browser-scoped
review session with three simulated rooms and two listening presets. It has
its own in-memory controller and isolated browser preferences; it does not
send commands to or modify the real household. Choose **Exit demo mode** to
return to the original dashboard. The existing command-line `--demo` is
also available for a standalone synthetic server.
