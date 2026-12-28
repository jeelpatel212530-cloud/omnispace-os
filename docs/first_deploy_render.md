# First deploy on Render, with the site still closed

Written on 28 December 2026, changed on 29 December when everything went to `main`. From `deploy/render.yaml`, `backend/config.py` and the README. Prices and limits are from Render's, Neon's and
Google's own pages, read the same day. Nothing here was entered anywhere, and no deploy was made: that waits for Jeel's yes.

**Never paste a secret into a chat, a file or GitHub.** Jeel types them into Render and keeps a copy in a password manager. A new one: `openssl rand -hex 32`.

## 1. Settings to enter in Render

**`render.yaml` in the main folder is still the one of the old version, on purpose.** If the service belongs to a Blueprint, Render deploys as soon as that file changes on `main`, also with Auto-Deploy off
([Render's page about Blueprints](https://render.com/docs/infrastructure-as-code)). The new one waits as `deploy/render.yaml` until step 6 of part 2.

Render asks for the secret values in `render.yaml` only when a Blueprint is made for the first time. **For a service that exists already it ignores the new ones without
a word**, so they are entered by hand under *Environment*, before the deploy.

"New" means: not in the old `render.yaml`. `progress.md` says that some of them were entered on 25 December; check them in Render.

| Setting | New | What it is for | Where the value comes from |
|---|---|---|---|
| `DATA_ENCRYPTION_SECRET` | **yes** | Locks the keys that encrypt each institution's private data | Make one. Enter it **before** the first start, and never change it afterwards without `scripts/reencrypt.py`. If it is lost, that data is lost |
| `BACKUP_KEY` | **yes** | Encrypts backup files | Make another one. Without it there are no backups |
| `MASTER_OWNER_EMAIL` | **yes** | Who is the platform's owner | Jeel's Google address. `progress.md` says it is entered |
| `ALLOWED_EMAIL_DOMAINS` | **yes** | Whole domains that may join without an invitation | **Leave it empty** for the closed start |
| `RATE_LIMIT_AUTH_RPM` | **yes** | How many requests for signing in one network address may make in a minute (30 if not set) | `600`, in `deploy/render.yaml` too. A campus often has one address for everybody, and one sign-in needs about three requests: with 30, about ten people a minute get in |
| `SOLVE_HERE_UP_TO` | **yes** | How large a plan the server works out itself, so that it never runs out of memory | `25000` as in `deploy/render.yaml` |
| `TRUSTED_PROXY_HOPS` | **yes** | Which entry in the list of addresses is the visitor's | `1` as in `deploy/render.yaml`, then check it: see 4 |
| `DATABASE_URL` | no | The database at Neon | Neon's connection text, with the app's own role: see 2 |
| `JWT_SECRET` | no | Signs logins and door codes | Leave the one that is there, if it has 32 characters or more. Otherwise the app does not start |
| `CONNECTOR_API_KEY` | no | Counts from sensors | Leave the one that is there (at least 16 characters) |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | no | Sign-in with Google | Google Cloud console, the same project as before |
| `GOOGLE_REDIRECT_URI` | no | Where Google sends people back | `https://<the site's address>/api/auth/callback`, and exactly the same line in the Google console under *Authorised redirect URIs* |
| `ADMIN_EMAILS` | no | People who become admin of an institution at sign-in | Empty, or addresses Jeel chooses |
| `GEMINI_API_KEY` | no | Optional answers by Gemini | Leave it empty for the closed start: the assistant works without it. On Google's free tier, Google may use what is sent to improve its products, so not with a real institution's data |

If the service was made by hand and not from the Blueprint, these need entering too: `DEPLOY_MODE=saas`, `REQUIRE_AUTH=true`, `PORT=8000`, `DB_POOL_MAX_SIZE=12`,
`GEMINI_MODEL=gemini-3.5-flash-lite`, and `/health/ready` as the health check path.

**Remove by hand:** `AUTO_INIT_SQL` and `REDIS_URL`. They are no longer used, and Render keeps settings that disappear from `render.yaml`.

## 2. Order

1. **Render stays suspended.** The first start moves the old data into the new form; what an old version saves meanwhile is lost.
2. **Neon: make a branch** of the database (free, ten are included). It is an untouched copy, in case something goes wrong.
3. **Neon: give the app its own role**, with the SQL in the README under *Database role*, and use it in `DATABASE_URL`. Neon's own role walks through the walls between
   institutions. The app starts with it, but says so on `/health/ready`.
4. **Google console:** check the redirect address.
5. **Render: enter the settings** of part 1.
6. **Jeel says yes to the deploy.** Then `git mv -f deploy/render.yaml render.yaml`, commit, push to `main`, and in Render press *Manual Deploy*. Auto-Deploy was switched off on 29 December (Jeel); on again only when every push is meant to go live.
7. **Resume, wait for the deploy, then check:** `bash scripts/smoke_test_live.sh https://<address>`; `/health/ready` must show no `problems`; sign in as the owner;
   sign in with a Google account that nobody invited: it must be refused.
8. **Suspend it again** until the pilot begins.

## 3. How it stays closed

- **Suspended**, nobody reaches it. That is the only complete lock on Render's free plan: its maintenance page needs a paid instance, and allowing only certain networks needs
  the Scale plan ($499 a month).
- **While it runs for the check**, a stranger sees the sign-in page and `/health/ready` (technical state, no names). Everything else answers 401. With
  `ALLOWED_EMAIL_DOMAINS` empty, only the owner, `ADMIN_EMAILS` and invited people can join.

## 4. What could go wrong at this first deploy

| What | How it shows | What to do |
|---|---|---|
| `DATA_ENCRYPTION_SECRET` entered only after the first start | Protected data "cannot be opened" | Run `scripts/reencrypt.py` once from the Mac. Render's free plan has no command line |
| The old data cannot be moved without loss | The app does not start and says which part differs. Nothing was changed | Send the message, not the data. The Neon branch is untouched |
| Going back to the old version | It reads the old text, so everything since the move is missing. The old text also holds the old, weakly protected keys | Go back only on the first day. Later remove the old text, as the README says under *Upgrading* |
| `TRUSTED_PROXY_HOPS` too small. Developers report that Render passes a request through more than one proxy; Render itself says only that the visitor is the *first* entry, which a visitor can fake | Everybody counts as the same few addresses, so limits hit too early | After the deploy: sign in as the owner, press *Security settings* next to the backups, and read *Your network address, as this server sees it*. If it is not your own, use `2` or more |
| Not enough memory (512 MB on the free plan) | The app restarts, "out of memory" in Render's log | Large plans are not worked out there: a computer of the institution does it (`SOLVE_HERE_UP_TO`), see 5 |
| Mail | Messages by e-mail never arrive | Render's free plan blocks the mail ports 25, 465 and 587. A webhook works, or a paid instance |
| Render's disk | Empty after every deploy, restart and sleep | Nothing to do: all data is in Neon. Do not use `BACKUP_DIR` there; run `scripts/backup.py` on another computer |

## 5. Rehearsed and measured on 28 December, in the cloud

**The move of the old data.** The version on `main` ran against PostgreSQL 16 with a database owner like Neon's (one that walks through the walls), and got a document, a
task, a private note, a visitor, a booking and a repair. Then the steps of part 2: the app's own role, the new settings, the first start of the new version.

- Everything was there afterwards, and nobody who has only the database can read the document, the note or the visitor's name. The start took two seconds.
- `/health/ready` had no problems, and all ten checks of `scripts/smoke_test_live.sh` passed.
- With `DATA_ENCRYPTION_SECRET` entered too late, `/health/ready` said so, and `scripts/reencrypt.py` put it right without loss.

Not rehearsed: Neon and Render themselves, Google's sign-in, and the data that is really in the database now.

**Memory of the app**, one worker (Python 3.12, Linux; Render counts the same way):

| | Highest |
|---|---|
| Started | 110 MB |
| 1,500 rooms and 20,000 classes in it | 160 MB |
| Reading an Excel file of 20,000 lines, on top, for three seconds | 120 MB |
| Giving 200 classes one of 150 rooms | 320 MB |
| Giving 300 classes one of 300 rooms | **600 MB: more than 512 MB, the app would be stopped** |

The memory stays taken after planning. So since the evening of 28 December large plans go to a **computer of the institution** ([campus_computers.md](campus_computers.md)). The
server then needs 180 MB for the first of the two plans and 232 MB for the second. `deploy/render.yaml` sets `SOLVE_HERE_UP_TO` to 25,000: what is larger is refused with a sentence that says
which computer can do it, instead of stopping the app. Planning exams uses the same way; its memory was not measured.

## 6. What it costs

| | Price | Good for |
|---|---|---|
| Render *free* + Neon *free* | **$0** | The closed check. Sleeps after 15 minutes without visitors, then needs about a minute to wake up. While it sleeps nothing runs by itself: no empty room is freed, no late repair is reported |
| The same, with a computer of the institution that asks for work from 8 to 18 | **$0** | A pilot during the day: the questions of that computer keep the app awake, so nobody waits for it to wake up, and at night both sleep. By my sum Neon then computes about 75 of its 100 free hours a month. Render does not promise anything for free instances |
| Render 512 MB, always on | **$7 a month** | Also at night: late repairs are reported, rooms freed, the first visitor waits for nothing |
| Render 1 processor, 2 GB, always on | **$25 a month** | Only if the institution has no computer for large plans |
| The database behind an always-on app | **about $19 a month at Neon**, or Render's own from $6 (256 MB) or $19 (1 GB) | The app asks the database every few seconds, so Neon never sleeps. By my sum that is about 180 hours of computing a month; Neon's free plan stops at 100, after about two weeks |

So the first closed deploy costs nothing. **A pilot during the day can stay at $0 with a computer of the institution. Always on it costs from $13 a month (512 MB and Render's smallest database). That is Jeel's decision.**

Sources: render.com/pricing, render.com/docs/free, render.com/docs/blueprint-spec, render.com/docs/maintenance-mode, neon.com/docs/introduction/plans, ai.google.dev/gemini-api/docs/pricing,
feedback.render.com (first entry is the visitor, 28 May 2021; entries can be faked, 3 March 2024).
