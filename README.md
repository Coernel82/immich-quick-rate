# Immich Quick Rate

A small, fast web app for **rating the photos in your [Immich](https://immich.app) library**, folder by folder:
one big photo in the middle, the neighbouring photos of the same folder as context, press `1`-`5` and the next
unrated photo is already there. Made for the big clean-up ("rate everything once, then delete the 1-star photos in Immich").

Standard library only (Python 3.10 or newer, developed with 3.12), no build step, no CDN, no database of its own. Works on phones, too.
Source and issues: <https://github.com/Coernel82/immich-quick-rate>.

> **Not affiliated with Immich.** Immich Quick Rate is an independent, community-made tool. It is not affiliated with,
> endorsed by or sponsored by the Immich project. *Immich* is a trademark of its owners; the name is used here only to say
> what the tool works with. The icon is an original drawing (a rating star in five colours), not the Immich logo.

![Desktop view](docs/screenshot-desktop.png)

| Folder search (`O`) | Phone | Several users |
|---|---|---|
| ![Folder search](docs/screenshot-folders.png) | ![Phone](docs/screenshot-mobile.png) | ![Users](docs/screenshot-users.png) |

| Filter panel (`F`) | Filtered view: chips, dimmed neighbours | Filter panel on a phone |
|---|---|---|
| ![Filter panel](docs/screenshot-filter.png) | ![Filtered view](docs/screenshot-filtered.png) | ![Filter panel on a phone](docs/screenshot-filter-mobile.png) |

| Light theme | Neighbours from the next / previous folder | Shortcut overview (`?`) | Video playback (`K`) |
|---|---|---|---|
| ![Light theme](docs/screenshot-desktop-light.png) | ![Neighbours](docs/screenshot-neighbours.png) | ![Shortcuts](docs/screenshot-shortcuts.png) | ![Video](docs/screenshot-video.png) |

| Compare similar photos (`C`) |
|---|
| ![Compare similar photos](docs/screenshot-compare.png) |

| Sign-in with your own API key | Add another account |
|---|---|
| ![Login](docs/login.png) | ![Add account](docs/add-account.png) |

(The screenshots come from the built-in demo mode with generated placeholder pictures.)

## Features

- One photo as large as possible in the middle; on a desktop the photo column is as wide as the current photo needs (a portrait phone
  photo gets a narrow one) and the rest of the window width is filled with as many neighbour thumbnails as fit (several columns and
  rows per side, in reading order: the nearest previous photo sits right next to the big one on the left, the nearest following one
  on the right; the number adapts to the window size and to the shape of the photo). On a phone a strip of three per side below the
  photo, with a small arrow in the gap between them where the photo on the screen stands in the row.
  Click a neighbour to jump there.
  At the start or end of a folder the neighbours continue into the previous / next folder (marked with the folder name),
  so single-photo day folders still show their surroundings; with a filter the non-matching neighbours are dimmed.
- Calm, modern interface in the Immich look: dark and light theme (follows the system, switch in the menu), a compact
  header with progress, a docked filter panel on a desktop and a bottom sheet on a phone, a short help (`?` or menu): buttons, gestures and shortcuts.
- Rate with `1`-`5` (keyboard, click or tap) and you land on the next unrated photo, then on the next folder with unrated photos.
- Undo (`U`), remove a rating (`0`), browse (`←` `→` or swipe), skip (`Space`), search for a folder (`O`).
- **Trash** (button left of the stars, `Del` or `X`): moves the photo to Immich's trash right away, instead of marking it with a low
  rating to delete later. `U` takes it out of the trash again. Optional: needs the right `asset.delete`, see [Trash](#trash).
- **Favorite** (heart button, `H`): sets Immich's heart on the photo and, by default, also rates it with 5 stars (menu: *Heart gives 5 stars*,
  on or off); `U` takes back both. Removing the heart leaves the stars alone, and 5 stars never set the heart.
- **Child lock** (menu): locks the screen so that nothing can be rated or trashed. Clicks, taps and keyboard shortcuts do nothing; a lock
  button appears top right. To unlock, solve a fresh maths problem each time (two digits times one digit, e.g. 14 × 7): a child under 6 can
  neither solve nor copy it. Every 3 wrong answers start a pause that doubles each round (1, 2, 4, 8 minutes, at most 10). The lock and the
  pause survive a reload; they live in the browser, so they apply to that browser only, and deleting the site data of the browser is the
  emergency exit. A web page cannot stop a child from closing the tab or leaving the app: for that use the device (iOS *Guided Access*,
  Android *screen pinning*).
- **Install as an app** on a phone or desktop: Chrome / Edge menu *Install app*, Safari *Share → Add to Home Screen*. It opens in its own
  window without the browser bar. On iPhones the installed app keeps its own cookies, so sign in once more inside it.
- **Stars from** (menu): hide the low rating buttons, e.g. "from 3" when 1 and 2 stars would only have meant "delete".
- **Videos** play in the app (`K` or a click; see [Videos](#videos)) and can be rated like photos.
- **Compare similar photos** (`C`): the photo is shown together with the photos that look like it (near-duplicates, bursts) as a grid,
  so you can rate the best one highest and the rest lower - see [Compare mode](#compare-mode).
- **Filters** (`F`) to rate more selectively, e.g. "all 1-star photos once more before deleting them", "videos larger than
  100 MB", "photos of one camera or place" - see [Filters](#filters).
- Progress: photos rated today, and rated of total (of the filtered set while a filter is active).
- **Everybody signs in with their own Immich API key** (the login page explains how to create it); nobody can see or rate more
  than their key allows. Several accounts can be added to one session (for example you and your partner): the selector decides
  whose photos you see; a folder containing photos of both shows them mixed by capture time.
- Saving happens in the background in order (ratings, hearts and the trash): the screen never waits for Immich, you rate or trash the
  next photo at once. While something is still on its way, turning arrows appear in the header (after half a second, so a quick
  connection shows nothing; the number is the open changes) and the browser warns before you close or reload the page: wait until the
  icon is gone. If Immich is unreachable, a red bar offers "Try again" or "Discard" and unsaved changes survive a reload.
- Protocol of every rating in `ratings.csv`.
- Sessions on the server (the key never reaches the browser), English and German interface.

## Quick start with Docker Compose

1. Get the files (`git clone https://github.com/Coernel82/immich-quick-rate`), adapt [`docker-compose.yml`](docker-compose.yml)
   (`IMMICH_URL`, network name) or paste its `immich-quick-rate` service into your Immich compose file, then:

   ```sh
   docker compose up -d --build
   ```

2. Open <http://localhost:2290>. The login page tells every user how to create their own API key in Immich (*Account
   settings → API keys → New API key*, with the [permissions below](#api-key-permissions)); they paste it once and rate.

The operator configures **no password and no key**, only where Immich is (`IMMICH_URL`, optionally `IMMICH_PUBLIC_URL`).
The container runs as an unprivileged user, has a health check, and keeps its data (protocol, sessions, session secret) in the
`/data` volume. To try the interface without Immich: `docker build -t immich-quick-rate . && docker run --rm -p 127.0.0.1:2290:2290 immich-quick-rate python -m immich_quick_rate --demo`
(sign in with the key `demo-alex`, `demo-sam` or `demo-limited`).

## Without Docker

```sh
cp .env.example .env          # edit: IMMICH_URL (and optionally IMMICH_PUBLIC_URL)
python3 server.py --config .env
```

An example systemd unit is in [`immich-quick-rate.service`](immich-quick-rate.service). Demo mode (no Immich needed):

```sh
python3 server.py --demo                       # http://127.0.0.1:2290, sign in with the key demo-alex
```

## Configuration

Everything is configured through environment variables; a `KEY=VALUE` file can be given with `--config FILE` or
`CONFIG_FILE` (environment variables win over the file). There are no secrets to configure: users bring their own API key.

| Variable | Default | Meaning |
|---|---|---|
| `IMMICH_URL` | *(required)* | Address of Immich, e.g. `http://immich-server:2283`. `/api` is added if missing. |
| `IMMICH_PUBLIC_URL` | *(empty)* | Address of Immich as the users' **browsers** reach it, e.g. `https://immich.example.com`. Only used for the link to Immich's API key page on the login page; without it the page just describes the way. |
| `DATA_DIR` | `./data` (`/data` in Docker) | Where `ratings.csv`, `sessions.json` (the signed-in users' API keys, mode 0600) and `session.key` are stored. Keep it private and out of backups. |
| `HOST` | `127.0.0.1` (`0.0.0.0` in Docker) | Listen address. |
| `PORT` | `2290` | Listen port. |
| `APP_LANG` | `auto` | `auto` = language of the browser (English if unsupported), or `en` / `de`. The EN/DE links in the app override it per browser. |
| `BASE_PATH` | *(empty)* | Sub-path when a reverse proxy serves the app below e.g. `/rate`. The proxy may or may not strip the prefix. |
| `TRUST_PROXY` | `false` | Use `X-Forwarded-For` for the client address (sign-in brake). Only enable behind your own reverse proxy. |
| `COOKIE_SECURE` | `auto` | `auto` sets the `Secure` flag when `X-Forwarded-Proto: https` is present; or `true` / `false`. |
| `SESSION_DAYS` | `365` | Lifetime of a session (1-400). It starts anew whenever the session is used, so you stay signed in. |
| `PATH_STRIP_PREFIXES` | *(empty)* | Comma-separated path prefixes hidden in the folder display (e.g. `/mnt/photos/`). |
| `IMMICH_VERIFY_TLS` | `true` | Set `false` to accept a self-signed certificate on an `https://` Immich URL. |
| `STARTUP_WAIT` | `60` | Seconds to wait for Immich at startup (both containers starting together). |
| `SIMILAR_WINDOW_MINUTES` | `15` | [Compare mode](#compare-mode): a photo counts as similar only if it was taken within this many minutes (1-1440) before or after the current one. |
| `SIMILAR_MAX` | `8` | Compare mode: largest group, the current photo included (2-16). |
| `SERIES_GAP_SECONDS` | `10` | Compare mode without smart search: the largest gap in seconds (1-600) between two shots of a burst. |

At start the app only checks that Immich answers (and reads its version). Keys are checked when somebody signs in
(`GET /api-keys/me` for the permissions, `GET /users/me` for the user).

## API key permissions

Every user creates their own key, in one of two ways:

- **Easy:** tick Immich's *Select all* (the key gets the permission `all`). Leave *Remove the rights the app does not need* ticked on
  the sign-in page: right after sign-in Quick Rate reduces the key to exactly the permissions below (`PUT /api-keys/{id}`, made with
  the key itself; the key stays the same and cannot widen itself again, you can add rights back by editing the key in Immich).
- **Manual** (if you do not trust the app): tick exactly the permissions below and untick that box. The app then never changes the key.

The app only touches a key that has `all`, and only if the box is ticked. If Immich refuses, you are still signed in and are told.
The login page shows the same list; the app checks it at sign-in and names missing permissions.

<!-- permissions:begin -->
| Permission | Used for |
|---|---|
| `user.read` | identify the key's user (GET /users/me) |
| `folder.read` | list folders and the photos in them (GET /view/folder, /view/folder/unique-paths) |
| `asset.view` | show thumbnails and previews, play videos (GET /assets/{id}/thumbnail, /assets/{id}/video/playback) |
| `asset.update` | write the rating and the favorite heart (PUT /assets/{id}) |
| `asset.statistics` | overall progress numbers (POST /search/statistics) |
| `stack.read` | hide non-primary stack members (GET /stacks) |
| `asset.read` | filters and compare mode: search photos (POST /search/metadata, /search/smart) and camera / place suggestions |
| `person.read` | filters: choose people |
| `album.read` | filters: choose albums |
| `tag.read` | filters: choose tags |
<!-- permissions:end -->

**Optional:** `asset.delete` for the [trash button](#trash) (DELETE /assets with `force: false`, POST /trash/restore/assets). Without it
the app works as before; the trash button is greyed out and says (on hover, or in a message when tapped) which right is missing. A key with `all` keeps it when the app reduces the key. A key reduced by an older
version lacks it: edit the key in Immich and tick `asset.delete`.

No download, upload or admin permission is needed, and the app never deletes for good (only to Immich's trash). The key can be revoked in
Immich at any time (*Account settings → API keys*). If Immich's endpoint `GET /api-keys/me` is not available, the app accepts
a key as soon as `GET /users/me` works. (The permission names were checked against Immich's server code; tested with Immich 3.4.x.)

## Trash

Rating duplicates or bad shots with 1 or 2 stars as a "delete later" mark has a catch: tools that learn from your ratings (for example
an auto-rating tool that treats every hand-set rating as a training label, rejected ones as 1 star) then learn from photos that are
only duplicates. The trash button skips that step: the photo goes straight to Immich's trash, where such tools no longer see it.

- The button sits left of the stars (red bin), keys `Del` or `X`. In compare mode it acts on the active tile, and the group stays on
  the screen while it has tiles left to do or photos rated before that you may still want to change.
- Without the right `asset.delete` the button is greyed out. Hover over it (or tap it, or press `Del` / `X`) to see why. The app reads
  the rights of a key when you sign in, so after adding the right in Immich, sign in again.
- The photo leaves the screen at once, Immich is told in the background (see above). `U` (undo) takes it out of the trash again and
  jumps to it, also after a reload; if Immich has not been told yet, the order is simply taken back.
- Nothing is deleted for good: Immich empties its trash after its own delay (default 30 days, *Administration → Settings → Trash*).
- The button appears only if a signed-in key has `asset.delete`; it is greyed out for photos of an account whose key lacks it.

### Trash view

Remembering what you threw away ten actions ago does not need `U`: open the filter (`F`), tick **Trash** at the top and apply. The app
then shows the photos you moved to Immich's trash with Quick Rate, the newest first, and opens at the photo that went there last.

- **Restore** (the wide button, or `R`) takes the photo out of the trash again, back into its folder, where it is unrated or rated as
  before. Like the trash button it leaves the screen at once and Immich is told in the background. Restoring needs `asset.delete`, too.
- The other filters rest while the trash view is on (they are dimmed in the panel and keep their values); rating, heart, trash,
  compare mode and undo are off. `Space` / Skip and the arrow keys browse, `O` lists the folders that have photos in the trash. Switch
  the view off with the chip's ×, in the filter, or with the button in the notice when the trash is empty.
- The list is **read from the protocol** (`ratings.csv`), not asked from Immich: Immich has no list of its trash that works across
  versions. So the view shows exactly the photos *this app* moved to the trash, per signed-in account, and nothing you deleted in Immich
  itself. A photo that was restored or rated afterwards (also in Immich's own web app, when it comes back and you rate it here) leaves
  the list.
- If Immich has emptied its trash meanwhile (default after 30 days), the photo is gone for good: restoring it says so and takes it off the
  list. Until then its picture may be missing in the view.
- It is the protocol, so it only knows photos trashed since the trash button exists (version 1.5.0); there is nothing older to list.

**Stars from** (menu, remembered in the browser) hides the rating buttons below the chosen number, so a slip cannot rate a photo with a
value that only meant "delete": from 2 hides 1 star, from 3 hides 1 and 2 stars, from 1 shows all five. Their keys are ignored with a hint.

## Filters

The **Filter** button (or `F`) in the header opens a panel; the active filters show up as small chips in the header
(each one can be removed with its x, "Reset all" removes everything). The choice is stored in your session on the server (like the
selected accounts) and applies to all browsers of this session. `1`-`5` and the other shortcuts rest while the panel is open, `Esc` closes it
without applying; **Apply** applies (and reloads the matches from Immich if nothing changed).

| Filter | Choices | How it is done |
|---|---|---|
| Media | photos (default) / videos / photos and videos | Immich search (`type`); with "photos" nothing is searched at all |
| Rating | dropdown: only unrated (default) / all / **revision**: tick any combination of 1-5 stars and rejected (e.g. 4 + 5 stars) to go through photos that are already rated | `rating` in the Immich search for the revision (`eq`, or `in` for several values); "unrated" and "all" are evaluated by the app, so a photo does not vanish the moment you rate it |
| File size | from-to in MB, quick buttons `< 1 MB`, `> 10 MB`, `> 100 MB` | Immich search (`fileSizeInBytes`, 1 MB = 1024 x 1024 bytes) |
| Date taken | from-to (both days included) | Immich search (`takenAt`; capture time as UTC) |
| Camera | make, model | Immich search (`make`, `model`); the lists come from Immich's search suggestions |
| Place | country, city | Immich search (`country`, `city`); lists from the suggestions |
| People | several (all of them in the photo) | Immich search (`personIds`) |
| Albums | several (in any of them) | Immich search (`albumIds`) |
| Tags | several (all of them) | Immich search (`tagIds`) |
| Favorites | only favorites | Immich search (`isFavorite`) |
| Trash | show the trash view instead of the photos to rate (see [Trash view](#trash-view)); the other criteria rest | the app's protocol, no Immich search |
| File name | contains ... (case-insensitive) | Immich search (`originalFileName` like) |
| Exclude folders | any number of rules, added as chips and removed with their ×: a term (`Rebecca`) or a pattern with `*` (any characters) and `?` (one character), e.g. `*/WhatsApp/*`; matched case-insensitively anywhere in the folder path | done by the app (no Immich search needed, works on every Immich version); the rules are **saved per Immich user** (the one who signed in) in `excludes.json` in the data directory and survive signing out; "Reset all" keeps them |

Everything is done by Immich's own search; nothing has to be filtered afterwards (the file size is a search criterion
since Immich 3.2). How it works:

- With an active filter (anything but "photos, only unrated") the app asks Immich once per selected user (with that
  user's API key, paged, kept in memory for 30 minutes) for all matching photos and groups them by folder. Rating a
  photo updates this list, so nothing has to be fetched again while you work. Partners' photos that Immich also returns
  are ignored.
- **Navigation only visits matching photos**: after a rating, "Skip" and the arrow keys jump to the next one that matches.
  The neighbours left and right stay the complete folder (slightly dimmed if they do not match; a click still jumps there).
  With "videos" or "photos and videos" the folder context contains the videos, too (with a small play mark and the length).
- The folder search (`O`) lists only folders with matches, with the number of matches.
- The progress line refers to the filtered set ("filter: 12 of 340 rated"; for a revision it shows the number of matches).
- People, albums and tags belong to one Immich user: with several users selected the list shows all of them
  ("Anna (Alice)"), and each user's search uses only the entries from that user's own library (shared albums count for both).
- Filters need **Immich 3.2 or newer** (the `filter` object of the search API) and API keys with the extra permissions below;
  without them the panel only offers the folder exclusions and the app works as before.
- Videos can be rated and played in the app (see [Videos](#videos)); `Video 0:32` marks them.

## Compare mode

Press `C` (or the button left of the filter button) to switch the mode on or off; the choice is remembered in the browser. While it is
on, the stage shows the current photo together with the photos that are similar to it as a grid of large tiles. The tile with the
accent outline is the active one (the "Start" label only marks the photo you came from): `1`-`5`, `0`, the star buttons and the clear button rate *it*, `←` `→` (or a swipe) and a click move
the active tile. After a rating the next tile that is still to do becomes active; when all are rated the app moves on to the next photo
to work on that is not in the group (or the next folder), and its group appears; the same happens when the last photo to do went to
the trash. `Space` skips the whole group, `U` undoes the last rating (in place while the group is on the screen, otherwise it jumps back
to the photo), `Esc` leaves the mode. A video is always shown the normal way (the mode stays on). The tile captions show the
capture time, the file name, the rating and, for a photo of another folder, the folder name.

Each tile also shows the quality of the photo: its **resolution in megapixels** and its **file size**; the larger value of the group is
in bold (compared as shown, so equal numbers are never one bold and one not). Neither number measures sharpness. The resolution tells
you about cropped or scaled-down copies (a WhatsApp copy next to the original); within one camera and resolution, as in a burst, the
file size is the only difference: a larger file usually kept more detail, but a noisy shot is larger, too, so use it as a hint and
look at the photo. Hover over a number for this explanation.

Zoomed in (`+`), the tiles no longer all fit and become a carousel you slide sideways. The magnet button above the grid (right) makes it
spring back: slide left or right to look at the neighbours, let go, and the active tile glides back to the middle. The button is greyed
out when everything fits on the screen; the browser remembers the choice.

How "similar" is decided:

- **Immich smart search (CLIP).** The app asks Immich for the photos most similar to the current one (`POST /search/smart` with the photo
  as query, the 200 most similar photos of the whole library, own photos only, no videos, with the same `asset.read` permission as the
  filters). Immich returns no similarity value, so the cut-off is that pool: a photo counts as similar if it is among those 200 **and**
  was taken within `SIMILAR_WINDOW_MINUTES` of the current one. At most `SIMILAR_MAX` photos are shown, the most similar first. With
  several accounts selected, the other accounts' own photos can be part of the group too.
- **Bursts (fallback).** Without smart search (Immich's machine learning is switched off, an older Immich, or the key lacks
  `asset.read`) the group is the series of the same folder around the current photo whose shots follow each other at most
  `SERIES_GAP_SECONDS` apart; the header then says so. After a failed smart search the app stays with bursts for ten minutes.

Ratings are saved like in the normal view, with the photo's own owner key and folder, also for a member from another folder.

## Keyboard shortcuts

| Key | Action |
|---|---|
| `1` - `5` | rate and jump to the next unrated photo (then the next folder with unrated photos) |
| `0` | remove the rating (stay on the photo) |
| `H` | favorite on / off (Immich's heart) |
| `Del` or `X` | move the photo to Immich's trash (needs `asset.delete`; `U` takes it back out) |
| `R` | trash view: restore the photo (needs `asset.delete`) |
| `←` `→`, swipe | browse without rating |
| `Space` | skip: next unrated photo without rating (like the Skip button; not while typing in a field or with a panel / dialog open) |
| `K` | play / pause the video |
| `J` `L` | video: 10 seconds back / forward |
| `?` | show the help (buttons and shortcuts) |
| `U` or `Backspace` | undo the last rating (restores the old value and jumps back; works after a reload, too) |
| `O` or `/` | search for a folder and jump there |
| `F` | open the filter panel (`Esc` closes it) |
| `C` | compare mode on / off (`Esc` leaves it): the keys `1`-`5`, `0`, `←` `→`, `Space` and `U` then act on the group, see [Compare mode](#compare-mode) |
| Skip button | next unrated photo without rating |

## Videos

Videos show a play button on the poster (the preview). `K` or a click starts the playback, `K` or a click on the video pauses;
nothing ever starts by itself (no autoplay, so there is no unexpected sound). The player has the browser's own controls; `Space` still
means "skip", `←` `→` still browse and `J` / `L` seek by 10 seconds. Rating or browsing stops the video and closes the connection.

The server streams the transcoded version (`GET /assets/{id}/video/playback`) with the key of the photo's owner, in 64 KB
blocks and with HTTP Range support (seeking works); nothing is loaded into memory or stored. It needs no extra permission:
`asset.view` is the permission that Immich checks for playback, and the app checks at start that the key has it.
Browsers play what Immich delivers (H.264/MP4 normally); the Content-Security-Policy allows media only from the app itself (`media-src 'self'`).
In demo mode a tiny generated WebM clip is used.

## How ratings end up in Immich

The rating is written with `PUT /assets/{id}` (`{"rating": 1-5}`, or `null` to remove it), i.e. it is stored in the
asset's metadata in Immich and shows up in Immich's UI and search. Immich also queues a *sidecar write* job for the asset.
Depending on your Immich settings, **for external libraries Immich may write the rating into an `.xmp` sidecar file next to
the original photo**. Make sure that is what you want (and that the library is mounted writable if you want the sidecars);
check the job queue in Immich's administration if you wonder where a rating went.
Rating the same photo several times within a second can race with that job; in normal use (one click, perhaps an undo) it
does not matter.

Immich Quick Rate itself never changes your files and writes only to its own data directory.

## Sign-in and accounts

Everybody signs in with their **own Immich API key**: Immich -> profile picture -> *Account settings* -> *API keys* -> *New API
key* -> name (e.g. "Immich Quick Rate") -> tick the [permissions above](#api-key-permissions) -> copy and paste. The key is
kept **only on the server**, in a session (`sessions.json`, mode 0600); the browser gets just a signed random session id
(cookie, renewed on every use, survives restarts and closing the browser). *Sign out* deletes the session including the key.

In Immich a rating can only be changed on **your own** photos. Via the menu (*Add another account*) a session can hold several
accounts, for example you and your partner; the people selector at the top (shown with two or more accounts) decides whose
photos are shown, and a rating is written with the key of the photo's owner. *Remove account* takes one out again; the same
Immich account is not added twice. Filters, the selected people and the last position belong to the session.

## Reverse proxy

Run it behind a reverse proxy with HTTPS if you want to reach it from outside. Example for nginx (app below `/rate/`):

```nginx
location /rate/ {
    proxy_pass http://127.0.0.1:2290;          # keeps the prefix; BASE_PATH=/rate
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_read_timeout 60s;
}
```

Set `BASE_PATH=/rate` and `TRUST_PROXY=true`. Without a sub-path, proxy `/` and leave `BASE_PATH` empty.

## Security notes

- **Keys stay on the server** (session store, 0600, atomic writes); they are never logged, never part of a URL, an error
  message or a response. Revoke a key in Immich and the session stops working; sign out and it is deleted here.
- **Minimal rights**: the key needs only the listed permissions (no delete, no download, no admin).
- **Separation**: every request to Immich uses a key of the requesting session, a rating uses the key of the photo's owner,
  and everything cached on the server is kept per Immich user. Photo ids of accounts that are not part of your session return nothing.
- Use **HTTPS** (reverse proxy) when the app is reachable from outside: the key is sent once at sign-in.
- The data directory contains API keys (`sessions.json`): keep it private and out of backups.
- Cookie: `HttpOnly`, `SameSite=Strict`, `Secure` behind HTTPS; 5 failed sign-ins per 10 minutes per client address, counted
  **before** anything is sent to Immich.
- Writing requests need a valid session, a JSON body, the header `X-Requested-With: immich-quick-rate` and (if the browser sends one)
  a matching `Origin` header - on top of `SameSite=Strict`.
- Strict Content-Security-Policy (no inline scripts), no external resources. See [SECURITY.md](SECURITY.md).

## Known limits

- Tested with **Immich 3.4.x**; other versions may behave differently (the app uses the folder view API, `/search/statistics`
  and `/stacks`, whose shapes have changed between Immich releases; an older flat statistics filter is used as a fallback).
- Ratings can only be written for a user's **own** assets (Immich rule); photos of partners or from shared albums are not shown or rated.
- Needs Immich's folder view API (`/view/folder`): photos are navigated by their folder path. Videos are only shown when the
  media filter asks for them; non-primary photos of stacks are hidden.
- A filter with very many matches keeps one entry per photo in memory (about 100 bytes each; 300 000 matches at most).
  Matches that were changed outside the app (rating in Immich, new uploads) show up after the list is reloaded (30 minutes,
  or "Apply" in the filter panel).
- The overall progress counts what Immich's statistics report; photos shared by partners are subtracted when the folders
  of the users are separate (otherwise the numbers are marked "about").
- Immich's statistics endpoint has no owner filter: with a partner sharing photos, the overall progress can be slightly off (marked "about").
- The first search for "next folder with unrated photos" in a big library can take a while (folders are checked one by one,
  then cached for a few minutes).

## Development

```sh
python -m unittest discover                 # unit and integration tests, standard library only
pip install playwright && playwright install chromium
python tools/e2e_demo.py                    # browser test in demo mode; regenerates docs/*.png
```

## License

[MIT](LICENSE). Not affiliated with or endorsed by the Immich project; *Immich* is a trademark of its owners.

## Automatic updates (optional, systemd)

`tools/pi/` holds a small updater that installs every new GitHub release by itself: `update.sh` (install as
`/usr/local/bin/immich-quick-rate-update`, adjust `APP`, `OWNER`, `SERVICE`, `HEALTH_URL` through the environment if your paths differ) and a
systemd service and timer (`/etc/systemd/system/`, then `systemctl enable --now immich-quick-rate-update.timer`; checks hourly).
Only releases are installed, the previous version stays in `prev/`, and if the app does not answer after the restart the old version is put back.

