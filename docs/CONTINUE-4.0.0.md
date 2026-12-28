# YamahaMusicCastApp 4.0.0 — historical development handover

**Consolidation (2026-12-28):** the owner approved the 4.0.0 version, merge to main, release and production upgrade. This is the historical handover; do not resume development on the old feature branch after merge. Start new fixes from main, with the [release notes](4.0.0-release-notes.md) and the [acceptance record and 4.0.1 backlog](4.0.0-test-plan.md). The old checkpoint text below is retained for traceability.

**Checkpoint: 2026-12-28.** The owner requested a pause to conserve the remaining budget. This is a working development checkpoint, not a release or production deployment.

## Repositories and branch

- Web/server implementation: [YamahaMusicCastApp](https://github.com/mjtkeijsers/YamahaMusicCastApp).
- Continue on `feature/4.0.0-parity`, using the existing [draft PR #17](https://github.com/mjtkeijsers/YamahaMusicCastApp/pull/17).
- Last application-code commit: `73034355dd8276841ec38f5305690db68dc86fda` (the handover is a documentation-only follow-up).
- Read-only requirements reference: [YamahaMusicCastApp-iOS](https://github.com/mjtkeijsers/YamahaMusicCastApp-iOS), pinned to `6035b48` (4.0.0 RC1). Read the current reference and compare behaviour; do not modify that repository.
- Current server development version: `4.0.0.dev1`. Production remains on its existing version.
- [Detailed requirements roadmap](4.0.0-parity.md), [repository conventions](../AGENTS.md), [server guide](../home-audio/README.md).

## What has been implemented

| Code checkpoint | Work |
| --- | --- |
| `1d161cf` | Six stable preset slots, migration to one source and an exclusive listening group, confirmed standby of unused players before playback, identity checks, optional RCA satellite for Vinyl, full-width saved preset tiles and simplified editor. |
| `01339e8` | Blue-background Classic Silver icon for the demo environment, for browser and iPhone Home Screen. |
| `4608bda` | Radio favourites: long press/edit, wobble, minus removal, local drag preview and one move on drop, accessible move buttons, outside-tap dismissal, reduced motion. Receiver-slot mapping, stale-list validation, non-radio slot protection and readback after mutation. Three simulated favourites, Internet Radio directly below Now Playing, eight recent stations. |
| `7303435` | Explicit `--live-test` mode: blue icon and localized real-player warning, separate test configuration, live Yamaha control. |

All new copy is localized in Dutch, English, German, French and Traditional Chinese. No new runtime dependency was added.

## Validation and known limitations

- On the last application-code checkpoint: `make lint` and `make test` passed (92 Python tests, 24 JavaScript tests; 93% combined Python statement/branch coverage; required minimum 80%).
- The owner reported that the basics and the separate live-test environment work on the actual Yamaha players. This is a smoke-test confirmation, **not** full hardware or feature acceptance.
- The development workspace's Chromium launcher could not locate its browser binary; actual iPhone Safari touch gestures, mobile widths (especially long German/French labels), keyboard/mouse interaction and live receiver reorder/delete readback require owner acceptance.
- The long press can enter edit mode and the subsequent drag may require a second touch gesture on Safari. Do not equate the simulated JavaScript tests with a physical-device test.
- The radio artwork loader still needs HTTPS-only URL validation, no redirects, 512 KiB limit, caching/fallback and the compact artwork tile redesign.
- Existing manual grouping, legacy source controls, All off, standby behaviour and Spotify behaviour are still largely unchanged. Do not claim full iOS parity or mark the PR ready for merge.

## Next implementation order

1. **Power and automatic grouping:** first standalone player starts at 25% of its usable range; additional players join the active leader at its percentage, respecting each device's range/step/current maximum. A follower is unlinked before standby without adjusting volume; leader off stops the group without touching unrelated players. Verify topology and power readback; reject ambiguous groups, incompatible devices and identity changes. Handle isolated standby players with stale client group IDs safely. Preserve the existing volume coalescing.
2. **Verified standby/resume:** remember the last verified preset, manually assembled group or Vinyl configuration on the server. Keep Now Playing visible in standby with disabled idle controls. Explicit dashboard power restores the selection only when valid; polling must never wake devices. Validate all identities, capabilities and topology before any resume.
3. **Sources and Spotify:** only the leader selects sources; radio and Spotify first, capability-aware linked sources, exclude AirPlay and Napster from selectable sources, fixed PHONO display. Supported explicit presets may supersede external AirPlay. Spotify autoplay only after explicit selection or preset activation and confirmed source/readiness, never on refresh, polling, external selection or paused Spotify.
4. **Remaining GUI and Settings parity:** stable saved player order, mute next to power, remove manual group creation/link/unlink and All off from the dashboard, Whole House and Resync based on the verified active leader/group, Settings at bottom, discovery/manual entry guidance and Yamaha name synchronization (read all configured names; write/read back actual differences only). Named wake/preset progress and no volume-induced layout jumps. Finish compact radio artwork tiles, independent disclosures, artwork safety and accessibility.
5. **Acceptance and release:** run the complete quality gates; compare every requirement in the roadmap and iOS reference; owner checks actual mobile and desktop UI and physical receivers. Document config rollback before upgrading. No merge, release or production deployment without explicit owner approval.

Keep each batch small enough to test and commit independently. Never contact actual receivers from automated tests, never copy or commit household configuration, and never write to the iOS reference repo. Keep production Python dependency-free and preserve the existing user systemd service.

## Local testing workflow (owner's Linux server)

Production checkout: `~/git/YamahaMusicCastApp`, user service `home-audio.service`, port 8765. The separate detached development worktree `~/git/YamahaMusicCastApp-4-dev` is already set up on port 8766. The assistant does not have direct access to that server; it implements and tests in a separate workspace and commits to GitHub. The owner updates and starts the worktree.

Stop the test process with Ctrl+C, then:

```bash
cd ~/git/YamahaMusicCastApp-4-dev
git fetch origin
git switch --detach origin/feature/4.0.0-parity
```

The test worktree already has its own ignored `home-audio/config.json` copied from production. Do not overwrite or share that file. The old mode/exclusive fields and follower sources are migrated on save; retain the production backup for rollback.

For safe simulation:

```bash
python3 home-audio/server.py --demo --host 192.168.1.63 --port 8766
```

For real-player acceptance:

```bash
python3 home-audio/server.py --live-test --host 192.168.1.63 --port 8766
```

Both test modes use the blue icon; live-test explicitly controls the real Yamaha players and shows a warning. The separate configuration does **not** isolate the physical receivers, shared Yamaha favourite slots or playback state. Avoid simultaneous commands from production and test. Radio removal is a real deletion; exercise caution with valuable presets.

## Copy/paste into a new chat

```text
Please continue the YamahaMusicCastApp web/server synchronization with
YamahaMusicCastApp-iOS 4.0.0 RC1 (reference commit 6035b48).

Read docs/CONTINUE-4.0.0.md, docs/4.0.0-parity.md and AGENTS.md on the
existing feature/4.0.0-parity branch of mjtkeijsers/YamahaMusicCastApp.
Continue on this branch and draft PR #17; do not create a new project
or modify the iOS reference repository. Start by inspecting the latest
branch head and any changes since the handover.

The prior work implemented six single-source exclusive presets,
optional Vinyl satellite, radio favourites long-press/wobble/drag/delete,
and a separate blue-icon live-test environment. The development version
is 4.0.0.dev1. Last application-code commit 7303435 passed make lint and
make test (92 Python tests, 24 JavaScript tests, 93% Python coverage).

The next priority is automatic player power/group lifecycle and verified
standby/resume, then Spotify/source rules and remaining GUI/Settings
parity. Follow the detailed pending items and acceptance boundaries in
the handover. Work in small, tested checkpoints, with all five locales.
I have a detached development worktree on my Linux server at port 8766
and can test on my real Yamaha players using --live-test. Production
is on port 8765 and must not be changed. Do not merge, release or deploy
without my explicit approval; no commands to real devices from your
automated tests. Give me update instructions after each tested checkpoint.
```

## Continuation checkpoint 3

The feature branch now includes the automatic **player power** lifecycle, with observed-context rejection, fresh identity/capability and complete-topology preflight, usable-range volume matching, confirmed unlink before standby, leader-only group shutdown and targeted dormant-client cleanup. The roadmap contains validation and owner acceptance steps. The next batch is verified standby/resume (server persistence, preset/manual/Vinyl selection, explicit Now Playing power); the existing legacy source, manual group and preset paths remain pending for their respective parity work. Version remains 4.0.0.dev1; no production change.

## Continuation checkpoint 4

Verified explicit Now Playing standby/resume now persists the prior listening selection in the development server's private configuration and checks identities, capabilities and topology before restore. The user must explicitly press power; polling and startup never wake players. Saved preset edits/deletion, changed Vinyl assignment, ambiguous topology and identity/capability changes prevent unsafe resume. Now Playing stays visible with disabled idle transport. All five locales are included. The next implementation step is leader-only source selection and confirmed Spotify readiness/autoplay, including preset activation/resume; then complete remaining dashboard, radio artwork safety and Settings parity. Legacy manual group controls and legacy preset activation topology handling still need their remaining parity checks. See the roadmap for validation and owner acceptance instructions. Production remains unchanged.

## Continuation checkpoint 5

The owner reported the prior power/standby tests were generally OK with some checks skipped; treat as partial hardware acceptance. Verified leader-only source menus, fixed PHONO, source capability/context verification, explicit Spotify readiness with single play write and readback, and shared exclusive preset/Vinyl/resume topology activation are now implemented. Quality gates passed: 127 Python tests, 29 JavaScript tests and 91% combined Python statement/branch coverage. Review checkpoint 5 in the roadmap for validation and owner acceptance steps. Version remains 4.0.0.dev1; production on port 8765 is untouched.

Next: remaining dashboard and Settings parity (stable saved room order, mute beside power, remove legacy grouping/All off, verified Whole house and Resync, name sync and discovery guidance, progress feedback), followed by safe compact radio artwork. Retain all five locales and automated synthetic-only testing. Do not mark draft PR #17 ready, merge, release or deploy without explicit approval.

## Continuation checkpoint 6A

Owner confirmed the follower source-selector correction and agreed to dashboard parity. The player cards now keep saved order, have independent mute beside power, remove per-player manual Link/Unlink, suppress empty source rows, and show localized named wake progress independently of volume. Mute is identity/capability/readback verified and only targets one player. Quality gates passed: 129 Python, 34 JavaScript, 91% combined coverage. Check actual iPhone layout and mute/wake/volume on port 8766. Next: checkpoint 6B removes the manual group panel and All off and verifies Whole House/Resync and preset feedback. No change to production or the version.

## Continuation checkpoint 6B

The owner reported 6A works and requested removal of the lingering Create group panel. The panel and All off are now absent from dashboard markup and handlers. Whole House/Resync derive the target from verified current topology and source rather than Main or browser-supplied peers; named preset progress and Settings document order are updated. Group shortcuts preserve source/volumes and do not auto-start paused Spotify, and Resync preserves unrelated distributions. Quality gates passed: 138 Python tests, 36 JavaScript tests and 90% combined coverage. See checkpoint 6B in the roadmap for live acceptance and exact boundaries. Next: checkpoint 7 Settings including all-configured-device name comparisons and empty-list setup guidance, then checkpoint 8 compact independent radio panels and secure artwork. Keep draft PR #17 and development-only port 8766; no production changes.

## Continuation checkpoint 6C

Owner live feedback: soundbar wake returned a volume error, subsequent receiver joining was rejected as competing sources, and Now Playing all-off was disabled. Match pinned native firmware startup grace and whole-number wire encoding; preserve fractional volumes and no-op matching values. Explicit Now Playing all-off can now safely stop every verified active scope while ambiguous resume remains unavailable. The owner reaffirmed one logical source for the whole house under app controls (including optional RCA Vinyl); physical controls may create competing scopes, and an exclusive preset must restore simplicity. Do not introduce independent app playback or blindly retry/undo mutations. Review the roadmap for validation and live acceptance. Next: Settings, then remaining radio/playback eligibility and artwork checks. Draft PR #17 and development-only port 8766 remain unchanged; no production, version or release change.

## Continuation checkpoint 6D

Owner accepted checkpoint 6C live and reported the activation dialogue was missing. Replace the former small progress banner with an app-owned, centered modal progress dialog for named player wake and other explicit media activation/resume operations, with dimmed background, accessible and localized status, reduced-motion support and closure after command/readback/refresh. No dialog for volume, mute or individual standby. Quality gates: 145 Python tests, 38 JavaScript tests, 90% combined coverage. Owner visual acceptance on port 8766 pending. Next: checkpoint 7 Settings, then remaining radio/playback eligibility and artwork verification. Keep PR #17 draft, no release/merge/deployment or production changes.

## Continuation checkpoint 6E

Owner requested feedback immediately on both receiver on/off actions, not the generic success toast at the end. Use a separate centered spinner-above-message dialog for power in both directions and Now Playing all-off/resume; dismiss only after the actual command and a fresh status refresh, without a trailing power success toast. Wait out an overlapping poll before forcing the fresh status read. Retain error and non-power feedback, all five locales and no dialog for volume or mute. Quality gates: 145 Python tests, 43 JavaScript tests, 90% combined coverage. Owner visual/live acceptance remains pending. No device-control semantics, production, version or release changes. Keep PR #17 draft; next checkpoint is Settings.

## Continuation checkpoint 7

Owner accepted 6E and confirmed the existing radio interface was the original basis for iOS; preserve layout and interactions. Settings now has Appearance/Rooms/Vinyl/Presets sections, direct six slots, empty-player guidance, visible feedback, stale form protection and retained draft fields when changing the device directory or visiting the existing preset editor. Name synchronization reads and validates every configured identity/name before writes, never writes matching names, confirms each actual change and preserves confirmed partial results. The web keeps immediate browser preferences, presets and artwork rather than copying the iOS all-settings draft transaction. Quality checks: 148 Python, 46 JavaScript, 90% combined coverage. Owner requested completion before thorough hardware testing; continue final technical artwork security/playback eligibility audit, without redesigning radio, then provide one combined test plan. No merge, release or production changes.

## Continuation checkpoint 8 — owner acceptance

Completed the remaining technical radio artwork and one-source media command
audit; retained the owner's accepted radio layout. All planned implementation
checkpoints are now available for combined owner testing. Quality gates passed:
156 Python, 47 JavaScript, 90% combined Python coverage. Follow
[4.0.0-test-plan.md](4.0.0-test-plan.md) on the detached port 8766 worktree;
hardware, Safari and skipped checks remain pending. Keep 4.0.0.dev1 and draft
PR #17 until explicit approval. Do not touch production on port 8765 or the
read-only iOS reference.

## Continuation checkpoint 9 — owner manual acceptance follow-up

The owner approved a targeted 4.0.0 finalization roadmap after recording
manual acceptance in 4.0.0-test-plan.md. Implemented eight-radio-favourite
limit (no special migration per owner), explicit confirmed Yamaha name feedback,
direct main-zone name discovery for new devices and guidance for importing names
in other apps (local aliases are retained during rediscovery, including iOS RC1).
Production icon is silver with a discreet penguin; both test environments
remain blue. Automated validation passed: 158 Python tests, 48 JavaScript tests,
90% combined coverage. Targeted real-player and icon acceptance is still pending.
Use the appended checklist in 4.0.0-test-plan.md. The 4.0.1 backlog starts with
volume safety (10 percentage points per 200 ms) and then explicit removal of
forgotten identities from presets; defer both until 4.0.0 is approved.
No release/version change, merge, or deployment; keep port 8765 and iOS repo
untouched and PR #17 draft.
