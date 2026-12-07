# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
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

[Unreleased]: https://github.com/Coernel82/immich-quick-rate/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/Coernel82/immich-quick-rate/releases/tag/v1.0.0
