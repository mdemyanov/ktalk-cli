# talk-api-auth-modes

## Purpose

Governs how `ktalk-cli` resolves the single credential that authorizes a request to
Контур.Толк, which transport carries it, how the client diagnoses an expired or rejected
credential, and how a caller checks the health of the active credential without touching the
local registry. Source: `content/30-requirements/single-auth-mode.md` FR-42…FR-44, which
supersede `content/30-requirements/personal-api-key.md` FR-1…FR-3, FR-5 (credential-selection
branches), and FR-11 (api-key-mode diagnosis) — the personal-API-key credential source and its
`X-Auth-Token` transport are removed, not merely deprioritized. FR-19 of
`content/30-requirements/rooms-calendar-scheduling.md` is merged here (SA decision,
ADR-021-spec §1) — `auth-status` diagnoses the same credential this capability resolves, not a
second contract. Revised by `content/30-requirements/unified-config-and-honest-sync.md` FR-A,
FR-C (issue tools-ai/ktalk-plugin#13, owner decision 1, 2026-09-18): the session-token environment
variable is removed as a credential source, leaving the token file — written only by
`ktalk token set` — as the sole source; the one-time removal warning for
`KTALK_PERSONAL_API_KEY` is superseded by the general superseded-variable detection of
`cli-configuration-mechanism`, which also covers `KTALK_SESSION_TOKEN` and the other variables
this round removes. The token file's platform completeness — the write via `ktalk token set`, the
usability verdict, and the remediation advice, on native Windows alongside POSIX — is governed
from `content/30-requirements/2026-10-23-windows-native-auth.md` FR-50, FR-51, FR-53, with the
POSIX invariants restated there (FR-52) under the threat-model and testability constraints NFR-25,
NFR-26 of the same file.

## Requirements

### Requirement: The token file, written only by `ktalk token set`, is the sole credential source

The client SHALL resolve exactly one active credential from the local token file
(`${XDG_CONFIG_HOME:-~/.config}/ktalk-mcp/token`), written only by `ktalk token set`. Neither
`KTALK_SESSION_TOKEN` nor `KTALK_PERSONAL_API_KEY` SHALL be read as a credential source under any
condition, and the token file's location SHALL NOT be overridable by an environment variable — only
`XDG_CONFIG_HOME`, a platform convention, changes it. If the file yields no value, the client SHALL
raise a configuration error naming the exact command `ktalk token set`, before any network call —
the error message SHALL NOT mention `KTALK_SESSION_TOKEN` or `KTALK_PERSONAL_API_KEY` as something
to set. Every request SHALL carry the `sessionToken` query parameter; no request SHALL carry an
`X-Auth-Token` header.

#### Scenario: The token file is the only source, regardless of any environment variable

- **WHEN** `KTALK_SESSION_TOKEN` and/or `KTALK_PERSONAL_API_KEY` are set to any value, with a
  different value written to the token file by `ktalk token set`
- **THEN** the client SHALL use the token file's value exclusively — no request SHALL carry
  `X-Auth-Token`, and neither environment variable's value SHALL be used as a credential in any
  request

#### Scenario: No token file anywhere is a configuration error, not a network error

- **WHEN** the token file does not exist, is unreadable, or was never written by `ktalk token set`
- **THEN** the client SHALL fail before any network call, with a message naming `ktalk token set`
  as the way to resolve it

### Requirement: The token file's write path, usability verdict, and remediation advice are platform-complete

The token file lifecycle SHALL deliver the same outcomes on every supported platform, with the
platform's own isolation boundary standing in where POSIX permission bits are not expressible. On
such a platform (native Windows), `ktalk token set` SHALL complete successfully, and a token file
whose content matches the token format SHALL be reported usable and SHALL resolve the credential —
the usability verdict SHALL NOT rest on a condition the platform cannot satisfy (a POSIX bit
pattern a file there cannot carry). Format validation of the value itself SHALL NOT change with
the platform. On POSIX nothing changes: a mode wider than `0600` SHALL continue to yield no token,
a symlinked token path or parent SHALL continue to be refused before any write, and the resulting
file and directory permissions SHALL stay as they are today. Remediation advice printed for a
present-but-unusable token file SHALL name a cure executable on the platform that printed it, or
state the cause and the working way to write the token again; a cure that cannot change the
outcome on that platform SHALL NOT be printed.

#### Scenario: `ktalk token set -` succeeds on native Windows

- **WHEN** the command runs on native Windows with a value matching the token format
- **THEN** the command SHALL succeed, and the written token SHALL be usable by the same
  installation without manual repair

#### Scenario: A manually written token file is usable on native Windows

- **WHEN** a token file is created by hand on native Windows (not via `ktalk token set`), its
  content matching the token format
- **THEN** `ktalk token status` SHALL report the file usable, and credential resolution SHALL use
  that file's value

#### Scenario: A manually written file with non-token content stays unusable on native Windows

- **WHEN** a token file on native Windows carries content that does not match the token format
- **THEN** the usability verdict SHALL remain unusable — usability still means a well-formed
  value, not any content

#### Scenario: POSIX wide-mode rejection is unchanged

- **WHEN** on POSIX the token file's mode is wider than `0600`
- **THEN** no token SHALL be yielded from it and the verdict SHALL remain unusable — the same
  fail-closed outcome as before this requirement

#### Scenario: POSIX symlink refusal on the token write path is unchanged

- **WHEN** on POSIX the token path or its parent is an existing symlink
- **THEN** the write SHALL be refused before anything is created, and nothing SHALL be written
  through the link

#### Scenario: POSIX resulting permissions are unchanged

- **WHEN** on POSIX `ktalk token set` completes a write
- **THEN** the resulting file and directory permissions SHALL be as before this requirement

#### Scenario: Remediation advice is executable on the platform that printed it

- **WHEN** `ktalk token status` (or the aggregate reusing its verdict) reports a
  present-but-unusable token file on a given platform
- **THEN** executing the printed cure on that same platform SHALL lead to a usable verdict, or the
  advice SHALL state the cause and the working way to write the token again; on native Windows a
  POSIX-only cure SHALL NOT be printed

### Requirement: Superseded credential variables are diagnosed by `cli-configuration-mechanism`, not by this capability

Detecting that `KTALK_SESSION_TOKEN` or `KTALK_PERSONAL_API_KEY` is set in the environment, and
surfacing that fact without reading it as a credential, is owned by
`cli-configuration-mechanism`'s "Presence of a superseded `KTALK_*` variable…" requirement — this
capability's own credential-resolution logic SHALL simply not read either variable, per the
requirement above, and SHALL NOT itself print a per-invocation warning about them.

#### Scenario: This capability performs no variable-presence diagnosis of its own

- **WHEN** `KTALK_SESSION_TOKEN` or `KTALK_PERSONAL_API_KEY` is set in the environment
- **THEN** credential resolution in this capability SHALL neither read nor warn about it directly
  — that diagnosis is `cli-configuration-mechanism`'s responsibility, exercised through
  `auth-status`/`doctor`/error texts as specified there

### Requirement: 401 and 403 are distinct diagnoses

A `401` response SHALL be reported as an expired-or-invalid session token, naming the session
token as the value to refresh. A `403` response SHALL be reported as a permissions gap, not a
credential problem, and SHALL NOT suggest refreshing the token — it SHALL state explicitly that
the token itself is not the problem. An unparsable or empty error body (observed for most `403`
bodies) SHALL still produce a readable message, never a raw traceback.

#### Scenario: 401 names the session token as the value to refresh

- **WHEN** the API returns `401`
- **THEN** the message SHALL instruct the caller to refresh the session token via `ktalk token
  set`, not name any environment variable

#### Scenario: 403 never suggests refreshing a valid token

- **WHEN** the API returns `403`
- **THEN** the message SHALL state the session lacks permission for the operation and SHALL
  explicitly say the token itself is not the problem

#### Scenario: Unparsable error body still yields a readable message

- **WHEN** the response body is empty or not valid JSON (the common case for `403`)
- **THEN** the caller SHALL receive a readable message, not an unhandled parse error or a raw
  stack trace

### Requirement: Endpoint profile is keyed by operation; a missing profile fails before the network call

Every operation's path SHALL be looked up from a single table (`OPERATION_PROFILES`) keyed by
operation name, not branched inline per method. An operation with no profile entry for the
session credential SHALL be rejected before any network request, with a message naming the
operation and stating it is unavailable — never a bare `401`/`403` from a blind attempt. This
covers operations that, before the personal-key mode was removed, had no working path under the
session token at all (for example the archive listing) — removing the key does not give them a
new path; it removes the only mode any client of this capability ever had for them.

#### Scenario: An operation with no working path is rejected before the network, not silently broken

- **WHEN** an operation's profile table has no entry that resolves under the session credential
  (for example the archive listing, which never had a session-token path)
- **THEN** the client SHALL reject the call before issuing any HTTP request, naming the operation
  and stating it is not available

#### Scenario: List and detail operations use the internal, undocumented paths

- **WHEN** list-of-recordings or detail-of-recording operations are invoked
- **THEN** they SHALL use the internal, undocumented paths (`/api/recordings`,
  `/api/recordings/{key}`) — the documented `Domain` paths, reachable only under the removed
  personal-key transport, are not a fallback

### Requirement: Credential resolution and diagnosis do not require the local registry

Checking the health of the active credential (`ktalk auth-status`) SHALL perform the diagnosis and
print its result even when the registry database file is unreachable (missing path, unreadable
directory, a `--db` pointing nowhere). A failure that originates in the diagnosis itself (network,
`401`/`403`) SHALL remain reported as an authorization diagnosis, never re-labeled as a database
error. No other CLI command's registry requirement SHALL change as a result.

#### Scenario: auth-status succeeds with an unreachable registry path

- **WHEN** `ktalk auth-status` runs with a `--db` path that does not exist
- **THEN** the command SHALL still perform the authorization diagnosis and print its result,
  not fail with a database-open error

#### Scenario: A diagnosis failure is never mislabeled as a database failure

- **WHEN** the diagnosis itself fails (network error, `401`, `403`)
- **THEN** the reported error SHALL describe the authorization failure, not the registry

#### Scenario: Every other registry-dependent command is unaffected

- **WHEN** any command other than `auth-status` (`sync`, `list`, `dashboard`, `show`, `mark-*`,
  `export`, `migrate`, `set-vault-id`) is run
- **THEN** it SHALL still require a reachable registry file exactly as before this capability

### Requirement: Auth-status diagnosis distinguishes an accepted session token from a rejected one

The diagnosis SHALL perform a live, minimal probe request and report whether the contour accepted
or rejected the credential — it SHALL NOT fabricate an outcome and SHALL NOT skip the network
call. `alive` in the `--json` response SHALL reflect the probe's outcome, not merely the presence
of a variable or file. When the probe is rejected as an invalid or expired credential, `alive`
SHALL NOT be `true` and `note` SHALL NOT claim the credential is valid. The rejection SHALL be
observable through both channels a caller may read it by: the `alive` field in the response body,
and the process's exit code — one channel carrying the signal while the other does not is not a
compliant implementation of this requirement. A probe rejected for lack of permission (`403`) is
not a rejection of the credential: it SHALL be reported as `alive` (`true`, exit code `0`), with
`note` stating the gap is permissions, not the token — the distinction this capability draws
generically between `401` and `403` (see "401 and 403 are distinct diagnoses") applies to the
probe outcome itself, not only to a mid-operation failure of some other command.

#### Scenario: Probe accepted

- **WHEN** the probe request succeeds
- **THEN** `alive` SHALL be `true` and the command's exit code SHALL be `0`

#### Scenario: Probe rejected as invalid or expired (reproducible on a fixture, no live contour required)

- **WHEN** the probe request returns `401`
- **THEN** `alive` SHALL NOT be `true`, `note` SHALL NOT state the credential is valid, and the
  command's exit code SHALL NOT be `0`

#### Scenario: Probe rejected for permissions, not credential (reproducible on a fixture, no live contour required)

- **WHEN** the probe request returns `403`
- **THEN** `alive` SHALL be `true`, the command's exit code SHALL be `0`, and `note` SHALL state
  that the session lacks permission for the probed operation without claiming or implying that the
  token needs to be refreshed

#### Scenario: Unparsable probe response still yields an honest, non-blocking result

- **WHEN** the probe response body is empty or not valid JSON
- **THEN** the diagnosis SHALL report a readable result that does not claim validity, not a raw
  parse error or stack trace

### Requirement: The session token never appears in output

The session token's value (read only from the token file, see above) SHALL NOT appear, in full, in
an exception message, a log line, or CLI stdout/stderr (including `--json` output), across a
representative set of failure paths — a client-raised auth error, a generic network exception, and
both text and JSON CLI error output. Masking the value of a superseded environment variable
(`KTALK_SESSION_TOKEN`, `KTALK_PERSONAL_API_KEY`) inside the detection diagnostics that name it is
owned by `cli-configuration-mechanism`, not by this requirement.

#### Scenario: Secret absent from client-raised and generic exceptions

- **WHEN** a request fails with a `401`/`403` classified by this client, or with an unrelated
  network exception
- **THEN** the session token's value SHALL NOT appear anywhere in the exception's string
  representation

#### Scenario: Secret absent from CLI stderr in both output modes

- **WHEN** a CLI command fails while the session credential is set, in plain-text mode or with
  `--json`
- **THEN** the printed error SHALL NOT contain the credential value

