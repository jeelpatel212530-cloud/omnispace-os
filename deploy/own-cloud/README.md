# OmniSpace in your own cloud

For an institution that wants everything in its own account at Amazon, Azure, Google or any other provider: the app, the
data and the keys. Nobody outside can reach any of it, and OmniSpace works even if the shared service is gone.

You need: one small virtual machine (2 processors, 4 GB) with Docker, a PostgreSQL database (14 or newer) of the same
provider, and a web address such as `omnispace.college.edu` that points to the machine.

1. In the database, make an ordinary role for the app, as described in the main README under *Database role*.
2. On the machine, from the folder of OmniSpace:

   ```bash
   python3 scripts/new_server.py            # asks five questions and makes all secrets itself
   docker compose -f deploy/own-cloud/docker-compose.yml up -d --build
   ```

3. Open `https://your-address/health/ready`. It lists under `problems` what is still missing.
4. Copy `deploy/own-cloud/.env` to a safe place. **Without its two keys for encryption and backups, nobody can read a backup.**

**Moving here from the shared service.** Your admin opens *Records and settings > Move to your own server*, saves the file and
the key, and on this machine runs:

```bash
MOVE_KEY='the key' docker compose -f deploy/own-cloud/docker-compose.yml run --rm -e MOVE_KEY -v "$PWD:/in" omnispace python scripts/restore.py /in/omnispace-move-....json
```

A daily backup in your own cloud (*Records and settings > Connect your own storage*) is a file of the same kind and is put back the same way.

**State:** the complete start is tested in Docker on a Mac, with PostgreSQL, HTTPS, backup, restore and a restart
(27 December 2026, `bash scripts/docker_check.sh`). Not yet on a rented machine with a real address.
