# Installing OmniSpace

Three ways, from the quickest to a real server.

| | For whom | Sign-in | Data |
|---|---|---|---|
| 1. Test institution | trying everything out | choose who to be | invented, on this computer only |
| 2. Own server with Docker | one institution, also without internet | Google, or own passwords | PostgreSQL on the server |
| 3. Own cloud account | one institution with a managed database | Google, or own passwords | PostgreSQL in that account |

## 1. Test institution

Needs Python 3.12 or newer.

```bash
python3 -m venv .venv
./.venv/bin/pip install --require-hashes -r requirements.lock
./.venv/bin/python scripts/test_campus.py
```

Open http://localhost:8010/test-login. `--fresh` deletes the test data and begins again. `--phone` lets your own phone in the same Wi-Fi in, with an address that holds a code for this start;
the camera and the position of a phone need https and do not work this way. Never put this on a server: anybody could be anybody.

## 2. Own server with Docker

Needs Docker with Compose and a name for the server, for example `omnispace.college.edu`. The ports 80 and 443 are the only ones that are open.

1. `cp deploy/onprem/.env.onprem.example deploy/onprem/.env.onprem`. This file holds secrets: never put it into Git.
2. Fill in:

   | Setting | What to put there |
   |---|---|
   | `OMNISPACE_DOMAIN` | the name of the server |
   | `POSTGRES_PASSWORD`, `OMNISPACE_DB_PASSWORD` | two different ones, `openssl rand -hex 24` |
   | `JWT_SECRET`, `DATA_ENCRYPTION_SECRET`, `BACKUP_KEY` | three different ones, `openssl rand -hex 32` |
   | `CONNECTOR_API_KEY` | `openssl rand -hex 24` |
   | `ADMIN_EMAILS` | who is the first admin |

   **And how people sign in. Without one of the two nobody can:**

   | Way | What to put there |
   |---|---|
   | Own passwords, also without internet | `LOCAL_ACCOUNTS=true` and `FIRST_ADMIN_CODE`, for example from `openssl rand -hex 12`. The first admin signs in with it once. More: [local_accounts.md](local_accounts.md) |
   | Google | `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` and `GOOGLE_REDIRECT_URI` |

3. **Keep copies of `BACKUP_KEY` and `DATA_ENCRYPTION_SECRET` somewhere else.** Without them a backup cannot be opened.
4. Encrypt the disk of the server (LUKS, BitLocker, or the switch of the cloud provider). OmniSpace encrypts names of students, attendance, visitors and
   documents itself, but the addresses of the members, the timetable and repairs are readable for whoever takes the disk.
5. Make the folder for backups: `mkdir backups && sudo chown 10001 backups`.
6. Start it:

   ```bash
   docker compose --env-file deploy/onprem/.env.onprem -f docker-compose.onprem.yml up -d --build
   ```

7. Open `https://<name>/health/ready`. `problems` lists what is still to be done. Go on when it is empty: `"ready": true` alone only says that the server answers.
8. If you like, while it is still empty: `FIRST_ADMIN_CODE=... python3 scripts/try_own_server.py https://<name> <admin>`, with the code of step 2, plays the first day of a college on it. It leaves a building and a teacher
   there, so afterwards begin again with an empty database: `docker compose ... down`, remove the volume `..._omnispace_pgdata`, step 6.

A graphics card can be checked before anything is installed: `scripts/gpu_check.py`, or `notebooks/gpu_check.ipynb` with a free one of Google Colab.

A language model on the same server: [local_model.md](local_model.md). Watching the server: [monitoring.md](monitoring.md).

**A new version:** make a backup, get the new files, run the command of step 6 again. **Going back:** the old files and `scripts/restore.py` with that backup: an older version cannot read what a newer one has encrypted.

## 3. Own cloud account

`python scripts/new_server.py` asks five questions and makes the settings with new secrets. The rest is in [deploy/own-cloud/README.md](../deploy/own-cloud/README.md).

## Before real people use it

- `/health/ready` shows no problems, and the app's database role is no superuser.
- The disk of the server is encrypted.
- A backup was made and restored once: `python scripts/verify_restore_drill.py`.
- The first admin can sign in, and a second one is named.
- Only the people who need it can reach the server.
- The institution has agreed to what is stored about people: [admin_guide.md](admin_guide.md), *Data about people*.
