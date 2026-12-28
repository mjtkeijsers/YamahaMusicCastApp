# YamahaMusicCastApp — Home Audio

**A configurable, local multiroom audio controller for Yamaha MusicCast.**

Home Audio was created to extend the useful life of an existing five-device Yamaha system. It replaces the everyday control interface with a compact, responsive web app that can be added to the iPhone Home Screen. Yamaha still handles all actual playback and audio distribution.

**Development version: 4.0.1.dev4** · [Release notes and upgrade guidance](docs/4.0.0-release-notes.md)

## Screenshots — v3.0.1

<p align="center">
  <a href="docs/iphone-now-playing.png"><img src="docs/iphone-now-playing.png" alt="Spotify Now Playing with album artwork, master volume and one-tap presets" width="245"></a>
  <a href="docs/iphone-radio-playing.png"><img src="docs/iphone-radio-playing.png" alt="Internet radio Now Playing with station artwork and linked-group master volume" width="245"></a>
</p>

<p align="center">
  <a href="docs/iphone-speaker-controls.png"><img src="docs/iphone-speaker-controls.png" alt="Linked media players, receiver speaker A/B controls and individual volume" width="245"></a>
  <a href="docs/iphone-radio-favourites.png"><img src="docs/iphone-radio-favourites.png" alt="Internet radio favourites, dedicated station search and recently played stations" width="245"></a>
</p>

*Live iPhone screenshots of v3.0.1 in English, taken from the owner's installation. Top row: Spotify and internet radio playback. Bottom row: individual media player controls, radio favourites and station search. Device names, speaker labels and listening presets are examples of a user-configured setup. Click any screenshot to view it full size.*

## Features

- Five interface languages: Dutch, English, German, French and Traditional Chinese. Choose the language at the top of Settings; changes take effect immediately and are saved per browser or installed web app. See the [language section in the user manual](home-audio/README.md#interface-language).

- Discover and control MusicCast receivers and soundbars on the local network.
- Now Playing with album artwork, artist and album metadata, compact scrolling track titles and playback controls where supported. In standby, Now Playing remains visible with idle controls disabled; its power button explicitly restores the last verified listening selection, persisted on the server.
- Four colour themes (Classic Green, Ice Blue, Soft Red and Classic Silver), selected only in Settings and saved per browser.
- Collapsible dashboard sections with compact themed cards when closed and a full-width layout when open; preferences are browser-local and Now Playing always remains visible.
- Responsive individual volume and mute controls, plus a master volume that follows the current group or vinyl pair. Tapping either slider track makes at most one 5% step of each player’s usable volume range, with at least 200 ms between tap writes; holding never repeats or jumps the thumb. Deliberately grabbing and dragging the thumb follows the pointer, sends the latest target as fast as players confirm it, and retains native increments, identity/power/source checks and each current maximum. Numeric readouts report confirmed hardware volume; no automatic ramp or intermediate target queue is kept. Explicit player power now automatically joins the verified active MusicCast leader, matching its usable volume percentage, or starts the first player at 25%. A follower is unlinked before standby; a leader stops only its own group.
- Verified active-leader source selection (radio and Spotify first), sound-field control and independent receiver mute beside power. Explicit Spotify selection, presets and resume wait for confirmed playback readiness; polling never starts playback.
- Room cards remain in the saved device order across power, grouping and connectivity changes.
- Independent speaker A/B switching on receivers that report those outputs, with customizable local labels (e.g. Inside and Terrace).
- Local room aliases, optional Yamaha device renaming and on-demand name import; listening presets retain their device identities.
- Up to six configurable one-tap listening presets, each using one source and an exclusive listening group, plus verified Whole House and Resync, and explicit Now Playing standby/resume. Room power replaces the former manual grouping panel; the Now Playing power button switches every active scope to standby, including externally activated rooms with verified topology. Vinyl supports a Main receiver alone or an optional RCA-connected Satellite. If a third-party controller leaves distribution inconsistent, Refresh reads the current state without changing the players. Explicit All off or a listening preset can recover the configured, identity-verified players: detach uncertain local links, confirm standby and clean distribution, and only then activate the chosen preset. An unconfirmed group is never saved as a resumable selection.
- Automatic MusicCast group names in Spotify Connect: configured preset names or the leader plus the actual linked-room count.
- Internet radio favourites and recent stations (up to eight favourites and eight recent stations), plus searchable Yamaha Net Radio catalogue on compatible receivers and soundbars.
- Radio favourites support long-press editing, wobble, drag reorder, keyboard-accessible move buttons and removal, using confirmed Yamaha preset slot operations. Radio and playback controls target only a freshly verified active leader; station logos use a bounded HTTPS artwork proxy with text fallback. Saving a ninth radio favourite is refused without overwriting any Yamaha preset.
- iPhone Home Screen and browser icon inspired by classic silver Hi-Fi equipment with a small penguin badge for the Linux server, and a blue background in demo or explicit live-test mode to distinguish the test environment from production.
- Local, dependency-free Python backend with HTML, CSS and JavaScript; no application framework or cloud backend.

## Architecture

```mermaid
flowchart TD
    subgraph LAN[Trusted home network]
        UI["Home Audio web app<br/>Phone, tablet or computer<br/>Immediate feedback and coalesced volume commands"]
        SERVER["Local Python server<br/>Cached device capabilities and configuration<br/>Parallel device status polling"]
        RX["Yamaha receivers<br/>e.g. R-N602, R-N402D"]
        SB["Yamaha soundbars<br/>e.g. YAS-306"]
        UI <-->|Local HTTP| SERVER
        SERVER <-->|Yamaha Extended Control API| RX
        SERVER <-->|Yamaha Extended Control API| SB
    end
```

The server serves the web interface and handles device control and status information. Music is played and distributed by the Yamaha equipment; the server does not relay or process the audio stream. No cloud backend is required to control the devices.

### Designed for responsive control

- Volume sliders update immediately in the browser. The latest requested value per device is queued in 200 ms intervals, avoiding unnecessary intermediate commands.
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

This entire application was created with ChatGPT through conversational prompting (GPT-6.2 is the model used in the current development session). ChatGPT generated the source code, interface and incremental changes, and helped troubleshoot the installation.

The repository owner did not write application code by hand. Instead, the owner defined the requirements, made design decisions, applied the suggested commands, tested the app on the real hardware and iPhone, and gave feedback throughout the development process. The result is a genuine collaboration between a human and an AI coding assistant.

## Scope

This began as a personal project and is now a configurable controller for other MusicCast households. It is not a commercial product or an official Yamaha application. The user interface supports Dutch, English, German, French and Traditional Chinese; the documentation is English. No new audio hardware was required.

Use only on a trusted local network. There is no user login or TLS, and the web app must not be exposed publicly.




For the 4.0.0 manual acceptance record, targeted retest procedure and 4.0.1 backlog, see [the test plan](docs/4.0.0-test-plan.md).
