# registry-sync-window

## Purpose

Governs how `ktalk sync` bounds a single page request, continues across pages, restricts results
to a client-side date window (because the server does not honor date filters), decides the default
window's lower bound, distinguishes a real drift from a merely incremental one in `--dry-run`, and
exposes the moment of the last completed sync to read-only consumers without requiring a mutating
`sync` call to observe it. Source: `content/30-requirements/personal-api-key.md` FR-14, FR-16; the
last-sync observability requirement — `content/30-requirements/registry-sync-observability.md`
FR-41. Revised by `content/30-requirements/unified-config-and-honest-sync.md` FR-F, FR-G, FR-H
(issue tools-ai/ktalk-plugin#13, owner decisions 4-6, 2026-09-18): `sync` no longer ages `new`
records into `skipped` (the mechanism this capability's last-sync requirement used to cite as the
reason a read path was needed is removed along with it — the read path is still needed, now
because `sync` mutates registry rows in ways a reader should not have to trigger); the default
window's lower bound comes from the last completed sync, not a fixed number of days; `--dry-run`
blocks a real `sync` only on a genuine loss risk, not on the ordinary case of new records existing
upstream.

## Requirements

### Requirement: Page size never leaves the server's accepted range

Every list request issued during sync SHALL request between 1 and 100 items per page, regardless
of the caller's configured batch size — the server rejects `top`/`take` values above 100
(`ValidationError`). This SHALL hold for every paginated list surface sync touches (recordings,
participants, archive), not only the top-level recordings list.

#### Scenario: An oversized requested page size is clamped, not sent as-is

- **WHEN** a caller configures a page size larger than 100
- **THEN** every actual request SHALL carry a page-size parameter within `[1, 100]`

### Requirement: Pagination continues until an empty page, independent of a next-page field

The client SHALL continue fetching pages by advancing its own cursor (`skip` for the offset-based
surfaces, the server's `nextPageToken` where the surface provides one) until a page comes back
empty, rather than trusting a next-page-token field that a surface may not populate at all (the
plain recordings list never returns one). A window covering more than one page's worth of records
SHALL yield every record in the window, not only the first page.

#### Scenario: Pagination does not stop after the first page when no next-page field is present

- **WHEN** a list surface returns records without a next-page-token field
- **THEN** the client SHALL keep requesting subsequent pages by advancing `skip`, stopping only on
  an empty page

#### Scenario: A window spanning more than 100 records yields all of them

- **WHEN** a `--days N` window covers more than 100 records
- **THEN** the registry SHALL end up with every record in that window, not just the first 100

### Requirement: The sync date window is enforced by the client, not the server

The server SHALL NOT be trusted to honor `startFrom`/`startTo` — the client SHALL discard records
outside the requested `--days` window itself, after receiving each page, relying on the confirmed
descending sort order to stop fetching further pages once one page contains a record past the
window's threshold. A record whose date field is empty or unparsable SHALL be kept, not silently
dropped, because an unparsable date is not evidence the record is out of the window.

#### Scenario: Records past the window threshold are discarded by the client, not by server filtering

- **WHEN** the domain holds records outside the requested `--days` window
- **THEN** the client SHALL exclude them from the result regardless of what `startFrom`/`startTo`
  values were actually honored by the server

#### Scenario: A page containing a past-threshold record stops further page fetches

- **WHEN** a fetched page contains at least one record older than the window threshold
- **THEN** the client SHALL stop requesting further pages without additional network calls beyond
  that page

#### Scenario: A record without a parseable date is not dropped silently

- **WHEN** a record's date field is empty or fails to parse
- **THEN** the record SHALL be kept in the result, not discarded as if it were out of the window

### Requirement: The last sync moment is exposed by a reading command, not only recorded internally

At least one documented reading command's `--json` output SHALL carry the moment of the most
recently completed sync, without requiring a mutating `sync` call to obtain it — the moment is
already recorded internally (the `meta` table) but SHALL also be reachable through a read path, so
a consumer can distinguish "nothing pending" from "stale, unsynced data" without triggering a
`sync` call and its side effects on registry rows (inserting new records, updating existing ones).
When no sync has ever completed, the exposed value SHALL be an explicit absent-state marker, not a
silently omitted field. Reading the exposed value, any number of times, SHALL NOT change any
recording's status.

#### Scenario: A reading command surfaces the last completed sync moment

- **WHEN** a reading command's `--json` output is requested after at least one completed sync
- **THEN** the response SHALL carry the moment of that sync, matching the value the sync run
  recorded

#### Scenario: An unsynced registry states absence explicitly

- **WHEN** a reading command's `--json` output is requested before any sync has ever completed
- **THEN** the response SHALL mark the sync moment as explicitly absent, not omit the field
  silently

#### Scenario: Reading the sync moment never mutates registry data

- **WHEN** any reading command that exposes the sync moment is invoked, any number of times
- **THEN** no recording's status SHALL change as a side effect of that call

### Requirement: `sync` never changes the status of an existing record

`ktalk sync` SHALL only insert recordings not yet present in the registry and update the field
values of recordings already present — it SHALL NOT change the `status` column of any existing
row, under any window or record age. A recording that has aged past any window is left exactly as
`sync` found it: still `new`, still `done`, still whatever an operator or a previous processing
step set it to. `sync --json`'s response SHALL NOT carry an `expired` key or any other field
naming records whose status was changed by this command, because no such change happens.

#### Scenario: A `new` record older than the sync window keeps its status

- **WHEN** `ktalk sync` runs and the registry holds a `new` record dated before the window `sync`
  is currently operating over
- **THEN** that record's `status` SHALL remain `new` after `sync` completes — `sync` SHALL NOT
  change it to `skipped` or any other value

#### Scenario: `sync --json` carries no `expired` key

- **WHEN** `ktalk sync --json` completes
- **THEN** the response object SHALL NOT contain an `expired` key — the response describes what
  was synced (`synced`, `inserted`, `updated`, `stats`), not a status change this command does not
  perform

#### Scenario: An existing record's non-status fields are still refreshed

- **WHEN** `ktalk sync` finds a recording already present in the registry with a field value that
  differs from what the API currently reports (for example a renamed room)
- **THEN** the registry's field value SHALL be updated to match the API, exactly as before this
  requirement — only `status` is excluded from mutation, not the whole row

### Requirement: The default sync window's lower bound is the last completed sync, not a fixed number of days

When `--days` is not given explicitly, the window's lower bound SHALL be the moment of the last
completed sync (`meta.last_synced`), not a fixed default — a gap between sync runs longer than any
previously hardcoded default SHALL NOT lose records dated inside that gap. An explicit `--days N`
SHALL still override the default and set the lower bound to `N` days back from today, exactly as
before this requirement — this requirement changes only the value used when `--days` is absent.

#### Scenario: A gap longer than the old fixed default does not lose records

- **WHEN** `ktalk sync` (no `--days`) runs after a gap since the last completed sync longer than
  any previously hardcoded default window
- **THEN** every record dated between the last completed sync and now SHALL be present in the
  registry after `sync` completes

#### Scenario: An explicit `--days N` still overrides the default lower bound

- **WHEN** `ktalk sync --days N` is run, for any `N`
- **THEN** the window's lower bound SHALL be `N` days back from today, regardless of when the last
  sync completed

### Requirement: `--dry-run` blocks a real `sync` only on a genuine loss risk, not on ordinary new records

The identifier reconciliation `sync --dry-run` performs SHALL block a subsequent real `sync` only
when the comparison finds identifiers present in the registry but absent from the freshly fetched
window (`only_in_existing` non-empty) — a sign records could be lost or renumbered. Identifiers
present in the fetched window but not yet in the registry (`only_in_fetched` non-empty, alone)
SHALL NOT block a real `sync`: that is the ordinary, expected case of new recordings existing
upstream, not a drift worth gating on.

#### Scenario: New-only identifiers do not block a real sync

- **WHEN** `sync --dry-run`'s comparison finds `only_in_fetched` non-empty and `only_in_existing`
  empty
- **THEN** the dry-run report SHALL report success (`ok: true`), and a subsequent real `sync`
  SHALL NOT be blocked by this comparison

#### Scenario: Identifiers missing from the fetched window still block a real sync

- **WHEN** `sync --dry-run`'s comparison finds `only_in_existing` non-empty, regardless of whether
  `only_in_fetched` is also non-empty
- **THEN** the dry-run report SHALL report failure (`ok: false`), naming the identifiers found only
  in the existing registry
