# Audit Report — PostgreSQL E2 Isolation Recovery Preparation

**Task:** WP2-E-5-G-1e-7 — PostgreSQL Isolated E2 Environment Recovery  
**Date (IST):** 2026-12-18  
**Repository:** `/Users/kanak/workspace/appointment-booking`  
**Mode:** Read-only inspection and recovery planning only; no PostgreSQL start/stop, no database connections, no tests, no configuration or database-file changes.

**Final verdict:** **SAFE TO PROPOSE RECOVERY** — the isolated cluster appears complete and cleanly shut down, port `5434` and the intended socket directory are clear, and no stale `postmaster.pid` is present. **Execution still requires explicit Product Owner approval**, and the first startup/verification commands must not be run until then.

---

## PART A — Safety Compliance

No prohibited actions were performed during this audit:

- No PostgreSQL server or Homebrew service was started, stopped, or restarted.
- No `brew services` mutation command was run; only read-only `brew services list` was inspected.
- No PostgreSQL configuration, port, socket path, ownership, or permission was changed.
- No `initdb`, `createdb`, `dropdb`, migration, or Odoo upgrade was run.
- No PostgreSQL file was deleted, renamed, moved, or overwritten.
- No database connection was attempted (neither `psql` nor `pg_isready` was run during this audit).
- No test was run.
- No source, documentation, Git branch, index, stash, or commit was modified; the only file written is this required report.
- The default Homebrew cluster and its protected databases were not touched or queried.
- Port `5434` was not bound or reserved.

---

## PART B — Verified Environment

### B1. Git baseline

| Item | Value |
|---|---|
| Current branch | `main` |
| HEAD | `6e7feb475d6a08d267d929f54250584adb0158ad` |
| Status | Working tree contains pre-existing modifications and untracked audit/documentation files; all preserved |

`git status --short` (exact baseline):

```text
 M docs/API_SPECIFICATION.md
 M docs/DEVELOPMENT_PLAN.md
 M docs/PRD.md
 M odoo/knk_appointment_booking/controllers/booking_controller.py
 M odoo/knk_appointment_booking/controllers/business_controller.py
 M odoo/knk_appointment_booking/controllers/service_controller.py
 M odoo/knk_appointment_booking/models/appointment_booking.py
 M odoo/knk_appointment_booking/models/appointment_business.py
 M odoo/knk_appointment_booking/models/appointment_service.py
 M odoo/knk_appointment_booking/services/booking_service.py
 M odoo/knk_appointment_booking/tests/test_api_booking_controller.py
 M odoo/knk_appointment_booking/tests/test_api_device_notification_service.py
 M odoo/knk_appointment_booking/tests/test_api_public_read_controller.py
 M odoo/knk_appointment_booking/tests/test_api_res_config_settings.py
 M odoo/knk_appointment_booking/tests/test_appointment_availability.py
 M odoo/knk_appointment_booking/tests/test_appointment_concurrency.py
 M odoo/knk_appointment_booking/tests/test_booking_idempotency.py
 M odoo/knk_appointment_booking/tests/test_booking_service.py
?? AUDIT_RECONCILIATION_G1e4F.md
?? AUDIT_REPORT_WP2_E5_G1e.md
?? AUDIT_REPORT_WP2_E5_GROUP_D_TECHNICAL_VERIFICATION.md
?? docs/WP2-E-5_GROUP_E_PRODUCT_OWNER_DECISION_DOCUMENT.md
```

### B2. Running PostgreSQL processes

Only the default Homebrew PostgreSQL 16 cluster is running. No process is running for the isolated `/Users/kanak/abook20-e2/pgdata` cluster.

| PID | Parent | User | Command | Data directory / cwd |
|---:|---:|---|---|---|
| 578 | 1 | kanak | `/opt/homebrew/opt/postgresql@16/bin/postgres -D /opt/homebrew/var/postgresql@16` | `/opt/homebrew/var/postgresql@16` |
| 783 | 578 | kanak | `postgres: checkpointer` | `/opt/homebrew/var/postgresql@16` |
| 784 | 578 | kanak | `postgres: background writer` | `/opt/homebrew/var/postgresql@16` |
| 787 | 578 | kanak | `postgres: walwriter` | `/opt/homebrew/var/postgresql@16` |
| 788 | 578 | kanak | `postgres: autovacuum launcher` | `/opt/homebrew/var/postgresql@16` |
| 789 | 578 | kanak | `postgres: logical replication launcher` | `/opt/homebrew/var/postgresql@16` |

Additional process facts:

- Server binary version: `postgres (PostgreSQL) 16.12 (Homebrew)`.
- Homebrew symlink: `/opt/homebrew/opt/postgresql@16` -> `/opt/homebrew/Cellar/postgresql@16/16.12`.
- Exact executable inspected: `/opt/homebrew/Cellar/postgresql@16/16.12/bin/postgres`.
- Default cluster process start time: `Fri Dec 18 10:21:19 2026` (from `ps`).
- Default cluster `postmaster.pid` exists at `/opt/homebrew/var/postgresql@16/postmaster.pid` with PID `578`, data directory `/opt/homebrew/var/postgresql@16`, port `5432`, socket directory `/tmp`, status `ready`.
- No isolated-cluster process exists; `lsof` found no open file under `/Users/kanak/abook20-e2/pgdata` or `/Users/kanak/abook20-e2/pgsocket`.
- Running PostgreSQL PIDs/processes were not changed.

### B3. Default cluster details (untouched)

| Item | Value |
|---|---|
| Cluster | Default Homebrew PostgreSQL 16 |
| Version | PostgreSQL 16.12 (Homebrew) |
| Data directory | `/opt/homebrew/var/postgresql@16` |
| `PG_VERSION` | `16` |
| Main PID | `578` (started `2026-12-18 10:21:19`) |
| TCP listeners | `127.0.0.1:5432` and `[::1]:5432` (from `lsof` and `netstat`) |
| Unix socket | `/tmp/.s.PGSQL.5432` (plus lock file `/tmp/.s.PGSQL.5432.lock`) |
| `pg_control` state | `in production` |
| Homebrew service | `postgresql@16` = `started`, user `kanak`; `postgresql@14` = `none` |

Protected databases (per prior audit evidence, not queried in this task): the 5432 cluster is reported to contain `abook20_e2_base` plus protected databases including `cpi_uat_ws`, `knk_hallview_throw1`, `knk_i9`, `v18_cpi`, `v18_kanakinfo_live`, `v19_geomarkleting_demo`, `v20_ai_img_video`. **No connection to this cluster or any of these databases was made.**

### B4. Isolated E2 cluster inspection

Target directory: `/Users/kanak/abook20-e2/pgdata`

| Check | Result |
|---|---|
| Directory exists | Yes |
| Owner / group | `kanak:staff` |
| Mode | `drwx------` (`0700`) |
| Ownership anomalies | None found under `pgdata` at depth ≤ 2 (`find ... ! -user kanak` returned nothing) |
| `PG_VERSION` | Exists, mode `-rw-------`, contents: `16` |
| `global/pg_control` | Exists, mode `-rw-------`, size 8192 bytes, mtime `2026-12-18 01:24` |
| `postmaster.pid` | **Absent** (`ls` reports No such file or directory) |
| `postmaster.opts` | Exists, contents: `/opt/homebrew/Cellar/postgresql@16/16.12/bin/postgres "-D" "/Users/kanak/abook20-e2/pgdata" "-k" "/Users/kanak/abook20-e2/pgsocket" "-p" "5434"` |
| Standard cluster directories | Present: `base`, `global`, `pg_commit_ts`, `pg_dynshmem`, `pg_logical`, `pg_multixact`, `pg_notify`, `pg_replslot`, `pg_serial`, `pg_snapshots`, `pg_stat`, `pg_stat_tmp`, `pg_subtrans`, `pg_tblspc`, `pg_twophase`, `pg_wal`, `pg_xact` |
| Config files | `postgresql.conf`, `postgresql.auto.conf` (comment-only), `pg_hba.conf`, `pg_ident.conf` present |
| `pg_wal` contents | Four segment files: `00000001000000000000002C` through `...2F` (16 MB each); `archive_status` present |
| Data directory size | `171M` |
| Available disk space | `22Gi` available on `/System/Volumes/Data` (`228Gi` total, `90%` capacity used) |
| `pg_controldata` cluster state | **`shut down`** |
| Cluster system identifier | `7719433085878437359` |
| Latest checkpoint | `0/2C07BDF0` at `2026-12-18 01:24:19`; redo location `0/2C07BDF0`; redo WAL file `00000001000000000000002C` |
| Recovery indicators | Minimum recovery ending location `0/0`; latest checkpoint redo equals checkpoint location; no in-progress recovery state reported |
| Last log lines | `2026-12-18 01:24:19.968 IST [3506] LOG: received smart shutdown request`; `2026-12-18 01:24:20.082 IST [3506] LOG: database system is shut down` |

Relevant configuration read from `/Users/kanak/abook20-e2/pgdata/postgresql.conf`:

```text
port = 5434
listen_addresses = ''
unix_socket_directories = '/Users/kanak/abook20-e2/pgsocket'
logging_collector = on
log_destination = 'stderr'
log_directory = '/Users/kanak/abook20-e2/logs'
log_filename = 'postgresql-e2.log'
```

`pg_hba.conf` contains only local peer authentication:

```text
local   all             all                                     peer
```

`postgresql.auto.conf` contains only the default comment header; no overrides.

**Cluster completeness/health assessment:** The data directory appears structurally complete for a PostgreSQL 16 cluster. `pg_controldata` explicitly reports `shut down`, the last server log records a normal smart shutdown, and `postmaster.pid` is absent. Based on offline evidence, no crash recovery or WAL replay appears required. This assessment does not substitute for starting the cluster under approval and verifying online state.

### B5. Socket and port inspection

Target socket directory: `/Users/kanak/abook20-e2/pgsocket`

| Check | Result |
|---|---|
| Directory exists | Yes |
| Owner / group / mode | `kanak:staff`, `drwx------` (`0700`) |
| Directory contents | Empty (no `.s.PGSQL.5434`, `.s.PGSQL.5434.lock`, or PID file) |
| Process using intended socket directory | None found via `lsof` |
| Listener on TCP 5434 | None (`lsof -nP -iTCP:5434 -sTCP:LISTEN` returned nothing) |
| UDP 5434 | None (`lsof -nP -iUDP:5434` returned nothing) |
| `netstat` on 5434 | No `5432`/`5434` entry for 5434; only 5432 listeners exist |
| Port 5434 free? | **Yes, based on current observations** (not bound or reserved by this audit) |

### B6. Database identity — what can and cannot be verified offline

**Verified offline:**

- The intended isolated data directory contains PostgreSQL 16 catalog/control files and `PG_VERSION = 16`.
- `postmaster.opts` records the prior intended invocation with `-D /Users/kanak/abook20-e2/pgdata`, `-k /Users/kanak/abook20-e2/pgsocket`, `-p 5434`.
- `postgresql.conf` confirms port `5434`, socket directory `/Users/kanak/abook20-e2/pgsocket`, and `listen_addresses = ''`.
- `postgresql-e2.log` shows prior PostgreSQL 16.12 startup lines listening on `/Users/kanak/abook20-e2/pgsocket/.s.PGSQL.5434` and a clean shutdown.
- Odoo E2 config `/Users/kanak/abook20-e2/conf/odoo-e2.conf` declares:
  - `db_host = /Users/kanak/abook20-e2/pgsocket`
  - `db_port = 5434`
  - `db_user = kanak`
  - `db_name = abook20_e2`
  - `dbfilter = ^abook20_e2$`
  - `data_dir = /Users/kanak/abook20-e2/data`

**Not verifiable offline / not assumed:**

- The existence and state of database `abook20_e2` inside the isolated cluster cannot be confirmed by directory name alone.
- The actual database roles (including whether role `kanak` exists) cannot be confirmed offline.
- Whether `knk_appointment_booking` is installed in `abook20_e2` cannot be confirmed offline.
- The exact online server version/settings require a database connection after approved startup.
- No connection was attempted to either port 5432 or port 5434. Identity must be confirmed post-recovery via the explicit socket/port checks in Part D.

---

## PART C — Proposed Recovery Plan (NOT executed)

### C1. Recovery parameters

| Parameter | Exact proposed value |
|---|---|
| PostgreSQL binary / version | `/opt/homebrew/Cellar/postgresql@16/16.12/bin/postgres` — PostgreSQL `16.12 (Homebrew)` (symlink `/opt/homebrew/opt/postgresql@16/bin/postgres`) |
| Control utility | `/opt/homebrew/Cellar/postgresql@16/16.12/bin/pg_ctl` |
| Data directory | `/Users/kanak/abook20-e2/pgdata` |
| Socket directory | `/Users/kanak/abook20-e2/pgsocket` |
| Port | `5434` |
| Expected OS/DB user | OS user `kanak`; expected database role `kanak` (from `odoo-e2.conf`); peer authentication requires matching local OS user `kanak` |
| Intended database | `abook20_e2` |
| Network exposure | Unix socket only (`listen_addresses = ''`); no TCP listener expected |
| Recovery log output | `/Users/kanak/abook20-e2/logs/postgresql-e2-recovery.log` (new file; existing logs left intact) |

### C2. Pre-start checks (read-only, before any start command)

Must be re-confirmed immediately before approval execution:

1. Confirm `postmaster.pid` is still absent in `/Users/kanak/abook20-e2/pgdata`; if present, stop and follow C7.
2. Confirm `/Users/kanak/abook20-e2/pgsocket` is empty and owned by `kanak:staff` with mode `0700`.
3. Confirm no listener on port `5434` (`lsof -nP -iTCP:5434 -sTCP:LISTEN`).
4. Confirm default cluster PID `578` is still `/opt/homebrew/opt/postgresql@16/bin/postgres -D /opt/homebrew/var/postgresql@16` on port `5432`; do not interact with it.
5. Re-run read-only `pg_controldata /Users/kanak/abook20-e2/pgdata` and confirm `Database cluster state: shut down`.
6. Confirm binary version still `16.12 (Homebrew)` and data dir files still owned by `kanak`.

### C3. Proposed start command (requires explicit approval)

Run as OS user `kanak` (no `sudo`, no `brew services`), using the exact binary and explicit `-D`, `-k`, `-p`:

```bash
/opt/homebrew/Cellar/postgresql@16/16.12/bin/pg_ctl \
  -D /Users/kanak/abook20-e2/pgdata \
  -l /Users/kanak/abook20-e2/logs/postgresql-e2-recovery.log \
  -o "-k /Users/kanak/abook20-e2/pgsocket -p 5434" \
  start
```

Notes:

- `postgresql.conf` already fixes `port = 5434`, `unix_socket_directories = '/Users/kanak/abook20-e2/pgsocket'`, and `listen_addresses = ''`; the `-o` flags repeat the prior invocation shown in `postmaster.opts` and do not change configuration.
- Do not use `brew services start postgresql@16`; that manages the default cluster, not the isolated cluster.
- Do not run `initdb`, `createdb`, `dropdb`, migrations, or Odoo during recovery startup.

### C4. Confirming process uses the correct data directory

After approved startup, verify all of:

1. `postmaster.pid` first line PID resolves to a live `postgres` process whose command line contains `-D /Users/kanak/abook20-e2/pgdata`.
2. `lsof -a -p <PID> -d cwd -Fn` reports `/Users/kanak/abook20-e2/pgdata`.
3. `lsof -a -p <PID> -U` shows the Unix socket `/Users/kanak/abook20-e2/pgsocket/.s.PGSQL.5434` and no TCP `5432` listener.
4. SQL `SHOW data_directory;` returns `/Users/kanak/abook20-e2/pgdata`, `SHOW port;` returns `5434`, and `SHOW unix_socket_directories;` returns `/Users/kanak/abook20-e2/pgsocket`.
5. Compare against pre-start process list: default cluster PID `578` remains the only process bound to `5432`; no new PID listens on `5432`.

### C5. Confirming cluster is ready

1. Inspect `/Users/kanak/abook20-e2/logs/postgresql-e2-recovery.log` (and/or existing configured log) for `starting PostgreSQL 16.12`, `listening on Unix socket "/Users/kanak/abook20-e2/pgsocket/.s.PGSQL.5434"`, and `database system is ready to accept connections`.
2. Confirm `/opt/homebrew/Cellar/postgresql@16/16.12/bin/pg_ctl -D /Users/kanak/abook20-e2/pgdata status` reports server running with correct PID.
3. Confirm socket file `/Users/kanak/abook20-e2/pgsocket/.s.PGSQL.5434` exists.
4. Run readiness probe explicitly against the isolated endpoint only:
   `pg_isready -h /Users/kanak/abook20-e2/pgsocket -p 5434 -U kanak -d abook20_e2`.
5. Confirm if any unexpected recovery/WAL message appears (`database system was not properly shut down`, `redo`, `recovery`, `PANIC`, `FATAL`, `could not locate WAL`) — if so, stop and follow C7.

### C6. Confirming database exists and identity

Connect **only** via the explicit isolated socket and port, as `kanak`:

```bash
/opt/homebrew/Cellar/postgresql@16/16.12/bin/psql \
  -X -h /Users/kanak/abook20-e2/pgsocket -p 5434 -U kanak -d abook20_e2 \
  -v ON_ERROR_STOP=1 -Atc \
  "SELECT current_database(), current_user, version(), current_setting('data_directory'), current_setting('port'), current_setting('unix_socket_directories');"
```

Also verify database list and module via explicit isolated endpoint:

```bash
/opt/homebrew/Cellar/postgresql@16/16.12/bin/psql \
  -X -h /Users/kanak/abook20-e2/pgsocket -p 5434 -U kanak -d abook20_e2 \
  -v ON_ERROR_STOP=1 -Atc \
  "SELECT datname FROM pg_database WHERE datname = 'abook20_e2'; SELECT name, state FROM ir_module_module WHERE name = 'knk_appointment_booking';"
```

Expected: database matches `abook20_e2`; module row exists and state is `installed` (if missing/not installed, report as blocker; do not install or upgrade under this recovery approval without new approval). Use `PGHOST`/`PGPORT` or explicit `-h`/`-p` on every command; never omit host/port or use `psql` defaults.

### C7. Safely stopping if recovery or WAL issues appear

- If startup fails, enters unexpected recovery, logs WAL/control-file errors, or verification shows wrong data directory/port: **do not proceed with tests or Odoo**.
- To stop the isolated server only (requires approval as it changes process state):

```bash
/opt/homebrew/Cellar/postgresql@16/16.12/bin/pg_ctl \
  -D /Users/kanak/abook20-e2/pgdata \
  -m fast stop
```

- Do not use `kill -9`/`SIGKILL`; do not use `-m immediate` unless separately approved; never touch the default cluster PID `578`.
- Do not delete `postmaster.pid`, WAL files, or any data directory file if errors occur.
- Preserve `/Users/kanak/abook20-e2/logs/postgresql-e2-recovery.log`, `/Users/kanak/abook20-e2/logs/postgresql-e2.log`, and the data directory in place; capture `pg_controldata` and log excerpts; escalate for manual investigation and restore/backup decision under separate approval.

### C8. Handling a stale `postmaster.pid` without deleting it

Currently there is **no** `postmaster.pid` in the isolated data directory. If one appears before recovery:

1. Do not start PostgreSQL. Never delete or overwrite the PID file.
2. Read the PID and start timestamp from `/Users/kanak/abook20-e2/pgdata/postmaster.pid`; inspect `ps -p <PID> -o pid,ppid,user,lstart,command` and `lsof -p <PID>`.
3. Check whether the PID is a live PostgreSQL process for `/Users/kanak/abook20-e2/pgdata` and whether port `5434`/socket is genuinely held.
   - If it is a live isolated-cluster postmaster, do not start a second instance; investigate the running process instead.
   - If the PID is dead or has been reused by an unrelated process (stale PID-file evidence), do not kill it and do not delete the file.
4. Confirm via `pg_controldata` and logs that the isolated cluster is cleanly shut down and the PID is not live. Any remediation (for example, with explicit approval, moving the file to a timestamped backup path outside `pgdata` after verifying it is stale) requires **manual Product Owner approval**. If uncertainty remains, leave the cluster stopped and report as `RECOVERY REQUIRES MANUAL INVESTIGATION`.

### C9. Protecting port 5432 and protected databases

- Every recovery/verification command must name the isolated binary, data directory, socket directory, or explicit `-h /Users/kanak/abook20-e2/pgsocket -p 5434`.
- Never run `brew services` start/stop/restart for PostgreSQL.
- Never connect to port `5432` or database names `abook20_e2_base` or protected databases (`cpi_uat_ws`, `knk_hallview_throw1`, `knk_i9`, `v18_cpi`, `v18_kanakinfo_live`, `v19_geomarkleting_demo`, `v20_ai_img_video`, etc.).
- Do not start Odoo against the default cluster; after approved recovery, Odoo E2 config already targets socket `/Users/kanak/abook20-e2/pgsocket` and port `5434`.
- Capture before/after read-only snapshots of default cluster PID `578`, its start time, listeners on `5432`, and running process list to demonstrate it was untouched. Do not use database state queries against `5432` to prove non-access.

---

## PART D — Post-Recovery Verification Plan (only after separate explicit approval)

All checks below are proposed for execution **after** explicit approval to start the isolated cluster; none were executed during this audit except the offline read-only baseline inspections described above.

| # | Check | Proposed command / method | Expected result |
|---|---|---|---|
| D1 | Process uses isolated data directory | Read first line of `postmaster.pid`; `ps -o pid,ppid,user,lstart,command -p <PID>`; `lsof -a -p <PID> -d cwd -Fn`; SQL `SHOW data_directory;` | Command line contains `-D /Users/kanak/abook20-e2/pgdata`; cwd/data_directory = `/Users/kanak/abook20-e2/pgdata`; PID differs from default PID `578` |
| D2 | Port is 5434 | `lsof -nP -iTCP -sTCP:LISTEN`; `netstat -an`; SQL `SHOW port;` | Isolated PostgreSQL listens on Unix socket `/Users/kanak/abook20-e2/pgsocket/.s.PGSQL.5434` only; no TCP listener on `5434` expected because `listen_addresses=''`; `SHOW port` = `5434`; no new process on `5432` |
| D3 | Socket is `/Users/kanak/abook20-e2/pgsocket` | `ls -la /Users/kanak/abook20-e2/pgsocket`; SQL `SHOW unix_socket_directories;`; `lsof -a -p <PID> -U` | Socket file `.s.PGSQL.5434` exists in `/Users/kanak/abook20-e2/pgsocket`; SQL shows exact directory |
| D4 | `current_database()` identifies intended database | `psql -X -h /Users/kanak/abook20-e2/pgsocket -p 5434 -U kanak -d abook20_e2 -Atc "SELECT current_database();"` | Returns `abook20_e2` |
| D5 | Server version correct | `psql ... -Atc "SELECT version();"` and `postgres --version` | `PostgreSQL 16.12 (Homebrew)` / matching 16.12 server |
| D6 | Odoo module installed | `psql ... -Atc "SELECT name, state FROM ir_module_module WHERE name='knk_appointment_booking';"` | Row `knk_appointment_booking|installed`; otherwise blocker, no install/upgrade without new approval |
| D7 | `abook20_e2_base` not accidentally accessed on 5432 | All commands use explicit `-h /Users/kanak/abook20-e2/pgsocket -p 5434`; inspect command log; verify no session/connection to port `5432`; confirm default cluster process PID/start time unchanged | No connection to `5432`; no `abook20_e2_base` query; default cluster still same PID `578` |
| D8 | Protected databases untouched | Compare pre/post process snapshot, listener snapshot, and confirm no commands targeted `/opt/homebrew/var/postgresql@16`, port `5432`, or protected DB names; Odoo not started against default cluster | Default cluster PID `578` and its listener topology unchanged; no protected DB connection or mutation performed by this work |

Additional post-recovery sanity checks:

- `pg_controldata /Users/kanak/abook20-e2/pgdata` should show cluster running/in production after start (expected, not required for readiness) and no error state.
- Check recovery log for `database system is ready to accept connections`; absence or errors means stop and escalate.
- If any post-recovery query reports wrong database, wrong data directory, wrong socket, unexpected port, missing module, or WAL/recovery warnings: stop isolated cluster via approved `pg_ctl ... -m fast stop`, leave all files intact, and escalate.

---

## PART E — Final Report Summary

1. **Git baseline and status:** Branch `main`, HEAD `6e7feb475d6a08d267d929f54250584adb0158ad`; 18 pre-existing modified files and 4 pre-existing untracked files preserved. No Git mutation performed.
2. **Running PostgreSQL processes:** Only default cluster PID `578` and its child processes (`783`, `784`, `787`, `788`, `789`) are running; command `/opt/homebrew/opt/postgresql@16/bin/postgres -D /opt/homebrew/var/postgresql@16`; all cwd `/opt/homebrew/var/postgresql@16`; PostgreSQL 16.12 (Homebrew). No isolated E2 process running.
3. **Default cluster details:** `/opt/homebrew/var/postgresql@16`, PG 16, state `in production`, `postmaster.pid` PID `578`, TCP `127.0.0.1:5432` and `[::1]:5432`, Unix socket `/tmp/.s.PGSQL.5432`; Homebrew `postgresql@16` service started; contains `abook20_e2_base` and protected databases per prior evidence, not touched/queried.
4. **Isolated cluster details:** `/Users/kanak/abook20-e2/pgdata` exists, `kanak:staff`, mode `0700`, complete PG 16 directory layout, `PG_VERSION` = `16`, `global/pg_control` present, `postmaster.pid` absent, `postmaster.opts` points to exact binary and `-D`/`-k`/`-p` values, config sets port `5434`, socket `/Users/kanak/abook20-e2/pgsocket`, `listen_addresses=''`, peer-only local auth; `pg_controldata` state **`shut down`** at `2026-12-18 01:24:19`; last log confirms normal smart shutdown; 4 WAL segments present; data size `171M`; `22Gi` free.
5. **Port/socket availability:** `/Users/kanak/abook20-e2/pgsocket` exists, `kanak:staff`, mode `0700`, empty, unused. No listener on TCP/UDP `5434` via `lsof`/`netstat`; port `5434` is currently free (not bound/reserved). Existing listener on `5432` belongs only to default cluster PID `578`.
6. **Cluster health assessment:** Structurally complete and cleanly shut down; no stale PID file; no recovery/WAL replay indicated by offline `pg_controldata` and last logs. Online database identity (`abook20_e2`), role `kanak`, and module state remain unverified and must be checked only after approved startup.
7. **Recovery risks / limitations:**
   - Accidental use of default `5432`/`abook20_e2_base`/protected DBs is the primary operational risk; mitigate with explicit binary/data/socket flags and explicit `psql -h <socket> -p 5434`.
   - Offline audit cannot prove catalog-level database name, role existence, or module installation; directory/log/config evidence is strong but must be confirmed post-start.
   - Startup is a state-changing action (writes `postmaster.pid`, starts WAL/process state, creates new log file) and therefore requires explicit approval.
   - Disk is 90% used with `22Gi` available, sufficient for this `171M` cluster, but keep monitoring; no cleanup or file deletion is authorized.
   - If stale PID appears or WAL/recovery errors emerge, do not delete files; stop and escalate manually.
   - `postgresql.conf` shows `max_connections` twice (`100` at line 65 and `64` at line 831); final effective value is expected `64` (last definition wins) but this is an existing config observation only, not modified.
8. **Exact proposed restoration commands (see Part C for full details; none executed):**
   - Pre-start checks: read-only `lsof -nP -iTCP:5434 -sTCP:LISTEN`, `ls -la /Users/kanak/abook20-e2/pgsocket`, absence check for `postmaster.pid`, `pg_controldata /Users/kanak/abook20-e2/pgdata`.
   - Proposed start (approval required):

     ```bash
     /opt/homebrew/Cellar/postgresql@16/16.12/bin/pg_ctl \
       -D /Users/kanak/abook20-e2/pgdata \
       -l /Users/kanak/abook20-e2/logs/postgresql-e2-recovery.log \
       -o "-k /Users/kanak/abook20-e2/pgsocket -p 5434" \
       start
     ```

   - Proposed post-recovery verification (separate approval required; explicit isolated socket/port only):

     ```bash
     /opt/homebrew/Cellar/postgresql@16/16.12/bin/pg_isready \
       -h /Users/kanak/abook20-e2/pgsocket -p 5434 -U kanak -d abook20_e2

     /opt/homebrew/Cellar/postgresql@16/16.12/bin/psql \
       -X -h /Users/kanak/abook20-e2/pgsocket -p 5434 -U kanak -d abook20_e2 \
       -v ON_ERROR_STOP=1 -Atc \
       "SELECT current_database(), current_user, version(), current_setting('data_directory'), current_setting('port'), current_setting('unix_socket_directories'); SELECT datname FROM pg_database WHERE datname='abook20_e2'; SELECT name, state FROM ir_module_module WHERE name='knk_appointment_booking';"
     ```

   - Proposed safe stop only if issues arise (approval required):

     ```bash
     /opt/homebrew/Cellar/postgresql@16/16.12/bin/pg_ctl \
       -D /Users/kanak/abook20-e2/pgdata -m fast stop
     ```

9. **Commands requiring explicit approval before execution:**
   - `pg_ctl ... start` for isolated cluster on port `5434` (state-changing; creates `postmaster.pid`, starts server, writes log).
   - Any `psql`/`pg_isready` connection to isolated cluster (including post-recovery verification queries).
   - Any `pg_ctl ... stop` command for isolated cluster.
   - Any remediation for stale `postmaster.pid` (for example moving a confirmed-stale PID file aside) — never automatic deletion.
   - Any backup/WAL restoration, config change, permission/ownership change, database creation/upgrade, module install/upgrade, or default-cluster interaction.
   - Starting Odoo or running any tests against `abook20_e2`.
   - `postgresql@16` Homebrew service management commands are **never** part of this recovery and remain prohibited.

10. **Final verdict:** **SAFE TO PROPOSE RECOVERY** — approved recovery may proceed only after explicit Product Owner authorization, using the exact isolated binary/data/socket/port parameters above, followed by the Part D verification checks. If any pre-start condition changes (stale PID, port conflict, non-`shut down` `pg_controldata`, unexpected ownership/permissions, WAL/recovery errors), stop and reclassify as **RECOVERY REQUIRES MANUAL INVESTIGATION**; do not delete or modify database files.

---

## Appendix — Audit Command Evidence (all read-only except report creation)

Key commands executed for this report:

```bash
git branch --show-current
git rev-parse HEAD
git status --short
ps aux | grep -i '[p]ostgres'
ps -o pid,ppid,user,lstart,command -p <pid>
lsof -a -p <pid> -d cwd -Fn
lsof -nP -iTCP -sTCP:LISTEN
lsof -nP -iTCP:5434 -sTCP:LISTEN
lsof -nP -iUDP:5434
lsof /Users/kanak/abook20-e2/pgdata /Users/kanak/abook20-e2/pgsocket
netstat -an
brew services list
ls -la /Users/kanak/abook20-e2/pgdata /Users/kanak/abook20-e2/pgsocket
cat /Users/kanak/abook20-e2/pgdata/PG_VERSION
cat /Users/kanak/abook20-e2/pgdata/postmaster.opts
cat /Users/kanak/abook20-e2/pgdata/postgresql.auto.conf
cat /Users/kanak/abook20-e2/pgdata/pg_hba.conf
grep -nE "port|listen_addresses|unix_socket_directories|logging_collector|log_directory|log_filename" /Users/kanak/abook20-e2/pgdata/postgresql.conf
stat -f '%Su:%Sg %Sp %z %N' /Users/kanak/abook20-e2/pgdata /Users/kanak/abook20-e2/pgsocket
df -h /Users/kanak/abook20-e2/pgdata
find /Users/kanak/abook20-e2/pgdata -maxdepth 2 ! -user kanak -print
/opt/homebrew/opt/postgresql@16/bin/postgres --version
/opt/homebrew/opt/postgresql@16/bin/pg_controldata /Users/kanak/abook20-e2/pgdata
tail -n 40 /Users/kanak/abook20-e2/logs/postgresql-e2.log
cat /Users/kanak/abook20-e2/conf/odoo-e2.conf
ls -la /Users/kanak/abook20-e2/pgdata/pg_wal /Users/kanak/abook20-e2/pgdata/base
```

No `psql`, `pg_isready`, `pg_ctl start/stop`, `brew services start/stop/restart`, `initdb`, `createdb`, `dropdb`, migration, or test command was executed.
