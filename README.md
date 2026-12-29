# YamahaMusicCastApp — Concento Linux

**A configurable, local multiroom audio controller for Yamaha MusicCast.**

**License:** [MIT](LICENSE)

Concento Linux was created to extend the useful life of an existing five-device Yamaha system. It replaces the everyday control interface with a compact, responsive web app that can be added to the iPhone or Android Home Screen. Yamaha still handles all actual playback and audio distribution.

**Latest release: [v4.0.1](https://github.com/mjtkeijsers/YamahaMusicCastApp/releases/tag/v4.0.1)** · Current version: `4.1.0rc1` (production release candidate)

Completed parity milestone: [4.1.0 plan and owner retest checklist](docs/4.1.0-parity.md).

[Installation and user guide](home-audio/README.md) · [4.0.0 consolidation notes](docs/4.0.0-release-notes.md) · [4.1.0 RC1 release notes](docs/4.1.0-release-notes.md)

## Screenshots — v4.0.1

*Live iPhone screenshots in Dutch, taken from the owner's installation.*



<p align="center">
  <img width="260" alt="Dutch interface, screenshot 1 of 6" src="https://github.com/user-attachments/assets/d70a68c6-b862-4956-9884-fef81e858255" />
  <img width="260" alt="Dutch interface, screenshot 2 of 6" src="https://github.com/user-attachments/assets/d5bb0863-5942-49af-841b-764efde22b3f" />
  <img width="260" alt="Dutch interface, screenshot 3 of 6" src="https://github.com/user-attachments/assets/78e3e1d7-173e-4dab-992c-fcf220c3c53c" />
</p>

<p align="center">
  <img width="260" alt="Dutch interface, screenshot 4 of 6" src="https://github.com/user-attachments/assets/71d494e9-a428-4738-b2ad-20546350ebaa" />
  <img width="260" alt="Dutch interface, screenshot 5 of 6" src="https://github.com/user-attachments/assets/89046f27-1cc0-4a01-8e65-cb89e10ef87d" />
  <img width="260" alt="Dutch interface, screenshot 6 of 6" src="https://github.com/user-attachments/assets/cbf9e199-c7e9-4029-bc24-ba7fb4d791f5" />
</p>

## Features

### Listening and playback

- Automatic discovery and control of MusicCast receivers and soundbars on the local network.
- **One source for the whole house.** Up to six configurable one-tap listening presets, each with a single source, ordered rooms and an exclusive listening group. Whole House and Resync use verified group membership.
- Room power automatically joins or leaves the active group, matching the leader's usable volume percentage when joining. The first active player starts at 25%. A follower is unlinked before standby; a leader stops only its own group.
- Now Playing shows artwork, artist and album metadata, scrolling track titles and supported playback controls. Its power button switches all active rooms to standby or explicitly restores the last verified listening selection, stored on the server.
- Leader-only source selection (radio and Spotify first). Explicit Spotify selection, presets and resume wait for confirmed playback readiness; background polling never starts playback.
- Optional RCA Vinyl shortcut, with a Main receiver and optional Satellite.

### Volume and room controls

- Individual and master volume, with the master following the current group or vinyl pair. Tapping the track moves at most one 5% step of each player's usable range; taps are spaced by at least 200 ms, and holding does not repeat. Deliberately dragging the thumb follows the pointer, sending the latest target as fast as the players confirm it. Numeric readouts report confirmed hardware volume.
- Independent mute beside power, supported sound-field controls, and speaker A/B switching with customizable local labels.
- Saved room order across power, grouping and connectivity changes; verified Yamaha names refreshed when opening Settings or manually refreshing the dashboard; only deliberately edited names are written on Save Settings.
- If another controller leaves MusicCast in an inconsistent state, Refresh reads the current state without changing the players. All off or an exclusive preset can recover configured, identity-verified players by detaching uncertain links and confirming standby and clean distribution. An unconfirmed group is never saved for resume.
- Automatic MusicCast group names in Spotify Connect: the configured preset name, or the leader plus the actual linked-room count.

### Internet radio

- Up to eight favourites and eight recent stations, with a searchable Yamaha Net Radio catalogue on compatible devices.
- Long-press editing, wobble, drag reorder, keyboard-accessible move buttons and removal using confirmed Yamaha preset slot operations. A ninth favourite is refused without overwriting an existing preset.
- Radio and playback controls target only a freshly verified active leader. Station logos use a bounded HTTPS artwork proxy with text fallback.

### Interface and personalization

- Five languages: Dutch, English, German, French and Traditional Chinese. See the [language section in the user manual](home-audio/README.md#interface-language).
- Four colour themes: Classic Green, Ice Blue, Soft Red and Classic Silver.
- Collapsible dashboard sections, with Now Playing always visible. Language, theme and section preferences are saved per browser or installed web app.
- Responsive layout and iPhone Home Screen support, with the gold Concento iOS artwork for production. A matching blue Concento icon distinguishes demo and explicit live-test mode. Dedicated 16×16 and 32×32 tab icons and an ICO fallback improve browser compatibility.
- Gold preset artwork, verified selection checkmarks, browser-local preset tile ordering, fixed Save/Cancel actions and direct preset-room reordering.
- Isolated simulated demo sessions from Settings, with separate example players and presets; no real-player commands.
- Forgetting a player also removes it from saved presets; a forgotten leader requires explicit reconfiguration.
- Local, dependency-free Python backend with HTML, CSS and JavaScript; no application framework or cloud backend.

## Architecture

```mermaid
flowchart TD
    subgraph LAN[Trusted home network]
        UI["Concento Linux web app<br/>Phone, tablet or computer<br/>Immediate feedback and coalesced volume commands"]
        SERVER["Local Python server<br/>Cached device capabilities and configuration<br/>Parallel device status polling"]
        RX["Yamaha receivers<br/>e.g. R-N602, R-N402D"]
        SB["Yamaha soundbars<br/>e.g. YAS-306"]
        UI <-->|Local HTTP| SERVER
        SERVER <-->|Yamaha Extended Control API| RX
        SERVER <-->|Yamaha Extended Control API| SB
    end
```

The server serves the web interface and handles device control and status information. Music is played and distributed by the Yamaha equipment; the server does not relay or process the audio stream. No cloud backend is required to control the devices.

### Yamaha MusicCast API

Concento uses the Yamaha Extended Control API (YXC), a local HTTP/JSON interface provided by MusicCast-compatible equipment. Player capabilities and available commands depend on the model and firmware.

- [Yamaha Extended Control API Specification (Basic, 2018)](https://manuals.plus/m/88274905cc7408510f59bfb64641f911363f689dfa454f3dd9100a1dc141681e.pdf) — device information, power, volume, sources, playback and status.
- [Yamaha Extended Control API Specification (Advanced, Rev. 2.00)](https://wiki.elvis.science/index.php?title=File%3AYamaha_Extended_Control_API_Specification_%28Advanced%29.pdf) — MusicCast linking and audio distribution.
- [Yamaha Custom Integration](https://usa.yamaha.com/audio/home-audio/explore/Custom-Integration/) — Yamaha's information on third-party control integrations.

The specifications are Yamaha-authored documents hosted by third parties. Concento is an independent project and is not certified or endorsed by Yamaha.

### Designed for responsive control

- The slider thumb responds to deliberate dragging, with coalesced latest-value commands and confirmed hardware readouts. Track taps are limited to one 5% step and never automatically repeat.
- Automatic device refresh is skipped while dragging volume sliders or while volume commands are pending. Normal polling pauses when the app is hidden.
- Device capabilities are cached in server memory; current volume limits are read from the receiver before issuing a volume command. The server does not maintain a persistent Yamaha connection pool.
- Device snapshots are retrieved in parallel using up to eight worker threads. The server remains available when the browser is closed, without continuously polling the devices.

## Configure it for your own home

The application is not tied to the owner's equipment, room names, IP addresses, network brand or listening habits. The installation below is an example of a real-world setup, not a required configuration.

Use Settings in the web interface to:

- Discover your own supported MusicCast devices or add them by IP address.
- Name rooms according to your preferences, and give supported speaker A/B outputs meaningful labels.
- Create up to six listening presets (initially empty on new installations) with your own names, icons, ordered rooms, one source from the first room and optional per-room starting volumes. Other rooms must enter standby before playback starts.
- Optionally configure the RCA Vinyl shortcut, or hide it entirely if you do not use it. You can also upload a personal image for vinyl playback.

Settings are saved locally; no source-code changes are needed to configure a different household. Available sources and controls depend on each Yamaha model and its firmware. The models below have been tested on real hardware; other MusicCast models may expose different capabilities.

## Example installation (the author's home)

| Room | Yamaha model |
| --- | --- |
| Woonkamer Receiver RN602 | R-N602 |
| Woonkamer Receiver RN402 | R-N402D |
| Kantoor Receiver RN602 | R-N602 |
| Woonkamer Soundbar | YAS-306 |
| Slaapkamer Soundbar TV | YAS-306 |

In this example, the controller runs on a 24/7 Ubuntu server connected to a Deco M9 Plus mesh network. Neither this server configuration nor the Deco system is required; the controller and MusicCast devices need to be reachable on the same trusted local network.

## Getting started

See the [English installation and usage guide](home-audio/README.md) for requirements, demo mode, Ubuntu service setup, device configuration, API details and troubleshooting.

## Development

For development, install [uv](https://docs.astral.sh/uv/getting-started/installation/) and Node.js. Run `make dev` to sync the local virtual environment with the committed `uv.lock`, `make hooks` to enable the repository's pre-commit lint/type checks, `make lint` and `make test` before proposing changes. The test target enforces at least 80% combined Python statement/branch coverage using coverage.py. The production server still runs with system Python, without uv or third-party packages. GitHub Actions uses uv with caching and runs lint and tests on pushes and pull requests using Python 3.10 and 3.12. See the [developer guide](home-audio/README.md#development-and-quality-checks) for details.

## How this project was made

This application was created with ChatGPT through conversational prompting. ChatGPT generated the source code, interface and incremental changes, and helped troubleshoot the installation.

The repository owner did not write application code by hand. Instead, the owner defined the requirements, made design decisions, applied the suggested commands, tested the app on the real hardware and iPhone, and gave feedback throughout the development process. The result is a genuine collaboration between a human and an AI coding assistant.

## Scope

This began as a personal project and is now a configurable controller for other MusicCast households. It is not a commercial product or an official Yamaha application. The documentation is in English. No new audio hardware was required.

Use only on a trusted local network. There is no user login or TLS, and the web app must not be exposed publicly.

For the 4.0.0 manual acceptance record, targeted retest procedure and 4.0.1 backlog, see [the test plan](docs/4.0.0-test-plan.md).

## License and disclaimer

The project's original software, documentation and artwork are available under the [MIT License](LICENSE), to the extent that the project holds the applicable rights. You are free to use, modify, share and sell the software, including for commercial purposes, provided you retain the copyright and license notice in copies or substantial portions of the software.

This is an independently developed personal project, supplied **as is**, without warranty or any promise of support. It sends commands to real audio equipment, so installation, configuration and use are at your own risk. Review the [MIT License](LICENSE) for the warranty disclaimer and limitation of liability, which apply to the extent permitted by applicable law. Back up your configuration, test with the simulated demo where possible, and use sensible listening levels before testing on real devices.

The MIT License does not grant rights to third-party trademarks, logos, station or album artwork, or other third-party content. Yamaha, MusicCast, Spotify and other third-party names and marks remain the property of their respective owners. This project is not affiliated with or endorsed by those companies.
