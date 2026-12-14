# Security

## Reporting a vulnerability

Please do **not** open a public issue for security problems. Use GitHub's private vulnerability reporting of this repository
(<https://github.com/Coernel82/immich-quick-rate>: *Security* tab, *Report a vulnerability*). Include the version, how to
reproduce the problem and what an attacker could do. You will get an answer within a few days.

## Scope and design

- Every user signs in with **their own Immich API key**. There is no shared password and the operator configures no keys:
  what a person can see and rate in the app is exactly what their own key allows in Immich, nothing more.
- The key is stored **only on the server**, in a session record (`sessions.json` in the data directory, mode 0600, written
  atomically). The browser only gets a cookie with a random session id, signed with a server secret (`session.key`,
  `HttpOnly`, `SameSite=Strict`, `Secure` when HTTPS is detected). The key is never logged and never put into a URL, an
  error message or a response to the browser. Sessions last 365 days (`SESSION_DAYS`) from the last use, survive restarts and are cleaned up
  when they expire. A logout deletes the session including its keys. The user can revoke the key in Immich at any time.
- Several accounts can be added to one session (for example partners who rate each other's photos on one screen). Each
  request towards Immich uses a key of the signed-in session, and a rating uses the key of the photo's owner. Nothing that is
  cached on the server (folders, hit lists, people, statistics, neighbours) is shared between users: it is kept per Immich
  user and only reachable through a session that holds that user's key. The rating protocol (`ratings.csv`) is filtered by
  the session's accounts when it is read.
- Create the key with the **minimal permissions** listed in the README (no download, no admin rights; `asset.delete` only if you want
  the trash button, which moves photos to Immich's trash and never deletes for good). At sign-in
  the app checks them and names missing ones; a key with the permission `all` works as well but is more than needed.
- Run it behind HTTPS when it is reachable from outside your home network (reverse proxy): the key travels once at sign-in.
- Protect the data directory: `sessions.json` contains API keys. Keep it out of backups and cloud-synced folders (or encrypt
  them), like the key file of any other service.
- Failed sign-ins are limited per client address (5 per 10 minutes) **before** a key is sent to Immich. Behind a reverse
  proxy set `TRUST_PROXY=true` so the real client address is used. State-changing requests need the CSRF header and a
  matching `Origin`.
- Videos are streamed through the server with the owner's key (`asset.view`); only a validated `Range` header is forwarded.
- The only operator setting that touches the sign-in is `IMMICH_PUBLIC_URL` (an optional link on the login page).

## Supported versions

Only the latest release receives fixes.
