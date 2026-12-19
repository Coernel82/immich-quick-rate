# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [1.12.2] - 2026-12-19

### Fixed
- Heart = 5 stars: after marking a photo with the heart the app now moves on to the next photo (also in compare mode), like after any rating. Removing the heart or undo stays on the photo.

## [1.12.1] - 2026-12-16

### Changed
- Child lock: the maths problem is shown right away when the lock is switched on (and after a reload) and always stays in front; no extra tap on the lock button is needed any more. The lock layer and toasts sit above every other overlay.

## [1.12.0] - 2026-12-16

### Added
- **Child lock** (menu): a transparent layer locks the screen, the rest of the page becomes inert and the keyboard shortcuts stop, so a small
  child cannot rate or trash photos. Unlocking needs a fresh maths problem each time (12-19 × 6-9). Every 3 wrong answers start a pause that
  doubles each round (1, 2, 4, 8 minutes, at most 10). The lock and the pause are kept in the browser and survive a reload. It does not keep a
  child from closing the tab: use the device's own lock (iOS Guided Access, Android screen pinning) for that.

## [1.11.1] - 2026-12-15

### Fixed
- Phone and tablet: after a tap, the trash button (and the other buttons of the rating bar) no longer stay tinted pink / highlighted.
  The hover colours now apply only to devices with a real pointer; on touch screens the browser kept `:hover` until the next tap elsewhere.
- Compare mode: the magnet button no longer switches itself off. After a mouse click it kept the keyboard focus, so the next press of
  `Space` (skip) pressed the button again. It now drops the focus after a click, like the other buttons.

## [1.11.0] - 2026-12-14

### Added
- Option **Heart gives 5 stars** (menu, default: on): marking a photo with the heart (`H` or the button) also rates it with 5 stars, unless
  it has them already. It works one way only: 5 stars never set the heart. `U` takes back the heart and the stars together; removing the
  heart leaves the stars alone. The photo stays on the screen (the heart does not move on to the next one). The choice is kept in the
  browser.

## [1.10.1] - 2026-12-14

### Changed
- Phone: the strip of neighbours below the photo shows where the photo on the screen stands in the row. Between the previous and the
  next photo there is now a small gap with an arrow pointing up to the big photo; before, the two halves of the strip ran into each
  other and looked like one unbroken row. The desktop is unchanged, there the photo itself stands between the two grids.

## [1.10.0] - 2026-12-14

### Changed
- Preloading for fast rating: the previews of the next 8 photos to rate (before: 2) are fetched in the background, 3 at a time and decoded
  ahead, so that rating key after key does not wait for a picture. The preloads have low priority and start only when the photo on the
  screen has arrived, so they never delay it or the saving queue. Near the end of a folder the first photos of the next folder are
  warmed up as well, so the switch does not start cold. In a test with 350 ms per preview, the longest wait fell from 374 ms to 62 ms.

## [1.9.1] - 2026-12-14

### Fixed
- The release `v1.9.0` was published before the changes of 1.6.5 to 1.9.0 were merged into `main`, so its tag holds the code of 1.6.4
  and installs as 1.6.4. This release holds the intended code (the same as described for 1.9.0); use it instead of `v1.9.0`.

## [1.9.0] - 2026-12-14

### Added
- Trash view as a special filter: in the filter panel, tick **Trash** to see the photos you moved to Immich's trash with Quick Rate, the
  newest first. **Restore** (button or `R`) takes a photo out of the trash again; it leaves the screen at once and Immich is told in the
  background queue, like the trash button. The other filters rest while the view is on; rating, heart, trash, compare mode and undo are off.
- The list is read from the protocol (`ratings.csv`): it needs no Immich search (which has no list of the trash that works across versions)
  and shows exactly the photos this app threw away, not what was deleted in Immich itself. A photo Immich no longer knows (its trash was
  emptied) is taken off the list when restoring it is tried (new protocol row `gone`, no rating of the day).

## [1.8.0] - 2026-12-14

### Added
- Compare mode: every tile shows the quality of the photo, its resolution in megapixels and its file size, and the larger value of
  the group is in bold. The resolution exposes cropped and scaled-down copies, the file size separates shots of one camera
  (a burst). The folder listing now carries the pixel count (`px`) of each photo; it is taken from Immich's width and height, else
  from the EXIF size.

## [1.7.1] - 2026-12-14

### Changed
- Compare mode: as soon as everything to do in a group is rated (or the last photo to do went to the trash), the next group comes up
  by itself, as before 1.6.4. The stop on a photo rated before, with the hint "Everything here is rated", is gone. To correct such a
  photo, press `U`: it brings the group back with that photo open.

## [1.7.0] - 2026-12-14

### Changed
- The trash button no longer waits for Immich: the photo leaves the screen at once and you go on with the next one, also on a slow
  connection. The call to Immich runs in the background queue, in order with ratings. Before, the whole screen was locked until Immich answered.
- The heart goes through the same queue (it was sent on its own, without protection against closing the page and not in order with trash).
- Undo of a trash that Immich has not been told about yet takes the order back from the queue; no round trip to Immich is needed.

### Added
- Status icon in the header (turning arrows, with the number of open changes) while something is not saved yet. It appears after half a
  second, so a quick connection shows nothing. It turns red if saving failed. The browser already warned before closing or reloading
  with unsaved changes; now it is visible why, and it covers the trash and the heart too.
- The help explains the icon.

### Fixed
- Reloading a folder (or loading a compare group) while a trash order was still waiting in the queue could show the photo again.

## [1.6.5] - 2026-12-14

### Added
- The sign-in page shows the installed version as well, in small print below the language links.

## [1.6.4] - 2026-12-14

### Changed
- The trash button is always shown. Without the right `asset.delete` in the API key it is greyed out and says why: on hover, in a
  message when tapped (tablets and phones have no hover) and when `Del` / `X` is pressed. Before, it was hidden without a word.

### Fixed
- Compare mode: after the last photo to do in a group was rated or sent to the trash, the app left the group at once, so a photo of the
  group that was rated before (typical for a pair: one new photo and one already rated) could not be changed any more. The group now
  stays open on such a photo, with a hint; `Space` / Skip or the same rating again goes on to the next group.

## [1.6.3] - 2026-12-14

### Added
- The menu (three dots) shows the installed version at the bottom, in small print.

## [1.6.2] - 2026-12-14

### Fixed
- Undo after a restart of the app went to the parent folder: a rating of a photo that was not in the folder cache was written to
  `ratings.csv` without its file name, and the undo list took the last part of the folder for it. The protocol now always holds
  `folder/name` (`folder/` when the name is unknown). Rows written by older versions stay as they are.
- Progress numbers with stacks: non-primary stack members were taken off in full, also those in excluded folders (counted twice) and
  rated ones from the unrated number. Only the members the statistics really counted are taken off now, using their path and rating.
- A rating of 0 (accepted by Immich before v3, it means "no stars") counts as unrated instead of as a rating.
- Rating or trashing a video that was not opened yet changed the photo numbers; the numbers are now counted anew in that case.
- `SESSION_DAYS=1`: an active session was never extended and ended after one day. Short lifetimes are now extended after half of it.
- A session extended by a video request did not get the new cookie lifetime.
- `HOST` with an IPv6 address (`::`, `::1`) could not be used; the health check now reaches such an address, too.
- Undo of the favorite heart: when saving failed, the heart was shown as set whatever its real state.
- "Today" in the progress did not go down at once when a rating made on the page was removed (`0`, undo).
- The locks of the filter searches were kept forever (a small memory leak).

## [1.6.1] - 2026-12-14

### Fixed
- Compare mode with a rating filter (revision, e.g. only 5 stars): the group of similar photos also showed unrated photos and photos
  with other ratings. It now holds only photos whose rating matches the filter. Without a revision the group still shows the rated
  photos as context.
- With a filter, the app could stand on a folder without any match, showing only dimmed photos (after a reload it reopened the last
  folder even if nothing in it matched any more; after the last match it could jump to a folder with nothing left, because the folder
  it had looked up in advance was out of date). A rating key then rated a dimmed photo that is not part of the filter. Now a reload goes
  to the next folder with matches, the looked-up folder is checked again, and a notice says "nothing in this folder matches" (button
  *Next match*) or "no photo matches any more" (button *Change filters*).

## [1.6.0] - 2026-12-14

### Added
- Favorite heart: button in the rating bar and key `H` set or clear Immich's favorite (`isFavorite`) on the photo or the active
  compare tile; shown next to the file name and in the compare captions. `U` undoes it. No new permission (`asset.update`).
- Installable as an app (web app manifest, icons 192 / 512 px): "Install app" in Chrome / Edge, "Add to Home Screen" in Safari opens
  Quick Rate in its own window without the browser bar. No service worker: the app needs Immich anyway.

### Changed
- The menu item "Keyboard shortcuts" is now a short **Help**: what each button does (trash included), the touch gestures, and the
  shortcuts (shown only where there is a mouse / keyboard).

## [1.5.0] - 2026-12-14

### Added
- Trash button left of the stars (`Del` or `X`): moves the photo (in compare mode the active tile) to Immich's trash instead of marking
  it with a low rating to delete later, so tools that learn from ratings never see duplicates as training labels. `U` restores it, also
  after a reload. Needs the new optional right `asset.delete`; without it there is no trash button. A key with `all` keeps the right
  when the app reduces it.
- Menu setting "Stars from" (1, 2 or 3; remembered in the browser): hides the rating buttons below it and ignores their keys.

### Changed
- The rating bar is a flex row, so hidden stars and the trash button leave no gaps (desktop and phone).
- Sign-in help and READMEs: a key reduced by the app can get rights back by editing it in Immich (the text said it could never be widened).

## [1.4.0] - 2026-12-13

### Added
- Compare mode: magnet button above the grid. With the carousel (zoomed in), slide left or right to look at the neighbours; on letting go the active tile glides back to the middle. Greyed out when everything fits on the screen; remembered in the browser.

### Fixed
- Compare mode: the start photo was marked with a dot in the accent colour, the same colour as the frame of the active tile, so it was unclear which tile a rating goes to. The start photo now carries a neutral "Start" label; only the accent frame marks the active tile.

### Security
- Sign-in brake behind a reverse proxy (`TRUST_PROXY=true`): the client address is now the **last** entry of `X-Forwarded-For` (the one the proxy added). The first entry comes from the client, so a fresh fake address per attempt bypassed the limit of 5 failed sign-ins per 10 minutes.
- Rating protocol (`ratings.csv`): a cell that starts like a spreadsheet formula (`=`, `+`, `-`, `@`) is stored with a leading `'`, so opening the file in Excel or LibreOffice runs nothing. The previous rating sent by the browser is only kept if it is 1-5, and a folder path longer than 2000 characters is refused.

## [1.3.0] - 2026-12-13

### Added
- Folder exclusions: in the filter panel, any number of rules (a term or a pattern with `*` / `?`) hide folders whose path matches, from the folder list, navigation, neighbours, compare mode and progress. They show as chips with ×, are saved per Immich user (`excludes.json`) and survive signing out; "Reset all" keeps them. They need no Immich search, so the filter button is now always shown.
- Zoom buttons (− / +) in the header: they resize the thumbnail grid next to the photo and the compare grid, live and remembered in the browser.
- Compare mode: when zoomed in, the group becomes a carousel that slides sideways.

### Fixed
- Compare mode on phones: tiles could overlap; phones now use the same fixed grid as the desktop.

## [1.2.0] - 2026-12-12

### Added
- Owner filter: with several accounts the filter panel has a section "Owner of the photos" (the accounts whose photos are shown, not people in the photos). It is the same choice as the users menu; a chip shows it while not everybody is selected, and removing the chip selects all again.

### Added
- `tools/pi/`: optional updater (systemd timer) that installs new GitHub releases automatically, with health check and roll-back.

## [1.1.1] - 2026-12-12

### Changed
- Compare mode skips photos and folders without similar photos after a finished group (it stops with a hint when it has been round the whole library).
- Sessions renew themselves on use (default `SESSION_DAYS` 365, up to 400): an active browser is never signed out, also not after closing it.

## [1.1.0] - 2026-12-12

### Added
- Easier API key: on the sign-in page and in "add account" there are now two ways. **Easy:** tick "Select all" in Immich, and Quick Rate
  reduces the key to exactly the rights it needs right after sign-in (`PUT /api-keys/{id}`, made with the key itself; the key stays
  the same, but it can never be widened again). **Manual:** tick exactly the listed rights and untick "Remove the rights the app does
  not need". The app only changes a key that has "all" and only if the box is ticked; if Immich refuses, sign-in goes on and says so.
- Sign-in by QR code: a "Scan QR code" button next to the key field (login page and "add account") reads the API key with the
  camera, or from a picture, using the browser's own QR reader (`BarcodeDetector`: Chrome, Edge, Safari 17+; the camera needs https or localhost).
  The code is only read in the browser; the key is still checked by Immich when you sign in.
- Compare mode (`C`, button next to the filter button): the stage shows the current photo together with the photos that are similar to it
  as a grid and the rating keys act on the active tile; when all are rated the app goes on to the next photo that is not in the group.
  Similarity: Immich's smart search (CLIP; the 200 most similar photos of the library, own photos only) combined with a time window
  (`SIMILAR_WINDOW_MINUTES`, default 15); without smart search, bursts of the same folder (`SERIES_GAP_SECONDS`, default 10). The group
  holds at most `SIMILAR_MAX` (default 8) photos. New endpoint `GET /api/similar`; no new API key permission is needed (`asset.read`).
  The demo has a burst folder (City break) to try it.
- Revision: the rating filter is now a dropdown in which any combination of 1-5 stars and "rejected" can be ticked
  (for example 4 + 5 stars, or 1 star + rejected), to go through photos that are already rated. "Only unrated" stays the
  default, "all" stays available. The API accepts the choice as a list or as text (`"4,5"`); a single value works as before.

## [1.0.0] - 2026-12-07

First public release.

### Rating
- Rate photos and videos 1-5 with a click, the keyboard (`1`-`5`) or a tap; the next unrated photo opens immediately,
  folder after folder. `Space` skips, `0` / the clear button removes a rating, undo works also after a reload.
- Arrow keys / swipe to browse, folder search (`O`), progress for "today" and overall, shortcut overview (`?`).
- Background save queue with error banner and retry; unsaved ratings survive a reload.
- Videos play in the app (`K` or the play button, never by itself; `J` / `L` seek by 10 seconds). The server streams Immich's
  transcoded version with Range support.

### Neighbours
- Desktop: the big photo stays in the middle, and the rest of the window width is filled with neighbour thumbnails
  (as many columns and rows as fit, in reading order: the previous photo directly left of the photo, the next one directly right).
  The photo column is as wide as the current photo needs, so portrait phone photos leave room for more thumbnails. Phones show a
  strip of three per side.
- At the start / end of a folder the neighbours continue into the previous / next folder (marked with the folder name),
  so single-photo day folders still show their surroundings.

### Filters
- Media type, rating status (unrated, all, exactly 1-5 stars, rejected), file size, date taken, camera, place, people,
  albums, tags, favorites and file name. Active filters are shown as removable chips with a live hit count; navigation and
  progress follow the filtered set, non-matching neighbours stay visible but dimmed. Needs Immich 3.2 or newer.

### Sign-in and security
- Every user signs in with their own Immich API key; the login page explains step by step how to create it and which
  permissions it needs, and names missing permissions. Further accounts (for example a partner's) can be added to a session.
- Server-side sessions (`sessions.json`, mode 0600); the cookie holds only a signed random id (HttpOnly, SameSite=Strict,
  Secure behind HTTPS). CSRF checks, a brake against key guessing and a strict Content-Security-Policy.
- Strict separation between sessions: every request to Immich uses a key of the requesting session, every cache is kept per
  Immich user, and a rating is written with the key of the photo's owner. The app needs no delete permission and cannot delete.

### Interface and operation
- Dark and light theme (follows the system, switch in the menu), English and German (browser language or `APP_LANG`).
- Python standard library only, no build step, no CDN, no database of its own.
- Configuration through environment variables, `*_FILE` secrets and an optional config file; `BASE_PATH` for reverse proxies.
- Dockerfile (non-root, health check), Docker Compose example, systemd unit, demo mode (`--demo`) with generated pictures.
- Unit tests (`unittest`) and an end-to-end test with Playwright that also produces the screenshots.

[Unreleased]: https://github.com/Coernel82/immich-quick-rate/compare/v1.11.1...HEAD
[1.11.1]: https://github.com/Coernel82/immich-quick-rate/compare/v1.11.0...v1.11.1
[1.11.0]: https://github.com/Coernel82/immich-quick-rate/compare/v1.10.1...v1.11.0
[1.10.1]: https://github.com/Coernel82/immich-quick-rate/compare/v1.10.0...v1.10.1
[1.10.0]: https://github.com/Coernel82/immich-quick-rate/compare/v1.9.1...v1.10.0
[1.9.1]: https://github.com/Coernel82/immich-quick-rate/compare/v1.9.0...v1.9.1
[1.9.0]: https://github.com/Coernel82/immich-quick-rate/compare/v1.8.0...v1.9.0
[1.8.0]: https://github.com/Coernel82/immich-quick-rate/compare/v1.7.1...v1.8.0
[1.7.1]: https://github.com/Coernel82/immich-quick-rate/compare/v1.7.0...v1.7.1
[1.7.0]: https://github.com/Coernel82/immich-quick-rate/compare/v1.6.5...v1.7.0
[1.6.5]: https://github.com/Coernel82/immich-quick-rate/compare/v1.6.4...v1.6.5
[1.6.4]: https://github.com/Coernel82/immich-quick-rate/compare/v1.6.3...v1.6.4
[1.6.3]: https://github.com/Coernel82/immich-quick-rate/compare/v1.6.2...v1.6.3
[1.6.2]: https://github.com/Coernel82/immich-quick-rate/compare/v1.6.1...v1.6.2
[1.6.1]: https://github.com/Coernel82/immich-quick-rate/compare/v1.6.0...v1.6.1
[1.6.0]: https://github.com/Coernel82/immich-quick-rate/compare/v1.5.0...v1.6.0
[1.5.0]: https://github.com/Coernel82/immich-quick-rate/compare/v1.4.0...v1.5.0
[1.4.0]: https://github.com/Coernel82/immich-quick-rate/compare/v1.3.0...v1.4.0
[1.3.0]: https://github.com/Coernel82/immich-quick-rate/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/Coernel82/immich-quick-rate/compare/v1.1.1...v1.2.0
[1.1.1]: https://github.com/Coernel82/immich-quick-rate/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/Coernel82/immich-quick-rate/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/Coernel82/immich-quick-rate/releases/tag/v1.0.0
