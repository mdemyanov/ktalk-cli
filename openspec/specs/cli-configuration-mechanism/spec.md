# cli-configuration-mechanism

## Purpose

Governs `ktalk-cli`'s single configuration mechanism for 4.0.0: how the workspace address
(base URL) is set and read through a machine config file rather than an environment variable,
that no `KTALK_*` environment variable and no `.env` file are read for any configuration value,
how a caller learns the exact command to run when a required value is missing, and how the
presence of a superseded `KTALK_*` variable (or a `.env` file carrying one) is diagnosed without
being read as a value and without blocking a working ritual. Source:
`content/30-requirements/unified-config-and-honest-sync.md` FR-A, FR-B, FR-D, FR-E (issue
tools-ai/ktalk-plugin#13, owner decisions 1-3, 2026-09-18). Token file resolution itself (the
session credential) stays owned by `talk-api-auth-modes`; registry path resolution stays owned by
`host-project-config-discovery` — this capability owns the workspace address and the cross-cutting
detection of superseded environment configuration, not either path. The write side of that
address — `ktalk config set base-url` completing on every supported platform — is governed from
`content/30-requirements/2026-10-23-windows-native-auth.md` FR-49, with the POSIX invariants
restated there (FR-52) under the constraints NFR-25, NFR-26 of the same file.

## Requirements

### Requirement: The workspace address resolves from a machine config file, not from an environment variable

The base URL of the target Контур.Толк instance SHALL resolve from a `config.toml` file at
`${XDG_CONFIG_HOME:-~/.config}/ktalk-mcp/config.toml` (the same directory as the session token
file), written by `ktalk config set base-url <url>` and read by `ktalk config show`.
`KTALK_BASE_URL` SHALL NOT be read at any step of resolving the base URL, under any condition.
If `config.toml` carries no base URL and none has ever been set, resolving it SHALL fail with a
configuration error naming the exact command `ktalk config set base-url <url>`, before any network
call.

#### Scenario: `ktalk config set base-url` persists the value `ktalk config show` and every command read

- **WHEN** `ktalk config set base-url <url>` is run, then any command that needs the workspace
  address is run afterward
- **THEN** that command SHALL use `<url>`, and `ktalk config show` SHALL report the same value

#### Scenario: `KTALK_BASE_URL` has no effect

- **WHEN** `KTALK_BASE_URL` is set in the environment to a value different from `config.toml`'s
  stored base URL (or `config.toml` has none)
- **THEN** the resolved base URL SHALL be `config.toml`'s value (or the configuration error below,
  if `config.toml` has none) — the environment variable's value SHALL NOT be used

#### Scenario: No base URL configured yet fails with the exact command to run

- **WHEN** `config.toml` does not exist, or exists without a base URL, and no override was ever
  set
- **THEN** resolving the base URL SHALL fail before any network call, with a message naming
  `ktalk config set base-url <url>` as the command to run

### Requirement: The workspace-address write path succeeds on every supported platform

`ktalk config set base-url <url>` SHALL complete successfully on every supported platform, with
the same observable outcomes: the value passes the same form validation, the previous value is
replaced wholesale, the command exits successfully, and `ktalk config show` reads the value back.
On a platform where POSIX permission attributes are not expressible (native Windows), that
platform difference SHALL NOT abort the write or leave a half-written file. On POSIX nothing
changes: a symlinked config path or parent SHALL continue to be refused before any write.

#### Scenario: `ktalk config set base-url` succeeds on native Windows

- **WHEN** the command runs on native Windows with a valid URL, against a missing or an already
  written `config.toml`
- **THEN** the command SHALL exit successfully and `ktalk config show` SHALL read back the
  written value — on a rewrite, only the new value, with no trace of the previous one

#### Scenario: Form validation of the URL does not change with the platform

- **WHEN** `ktalk config set base-url` is given a value failing form validation (not an absolute
  http(s) URL, control characters) on native Windows
- **THEN** the rejection SHALL be the same as on POSIX

#### Scenario: POSIX symlink refusal on the config write path is unchanged

- **WHEN** on POSIX the config path or its parent is an existing symlink
- **THEN** the write SHALL be refused before anything is created, and nothing SHALL be written
  through the link

### Requirement: No `KTALK_*` environment variable and no `.env` file are read for configuration

No configuration value (session credential, workspace address, registry path, or any other
setting this package resolves) SHALL be read from a `.env` file in the current working directory,
regardless of its contents. The only environment-derived input this package still honors is
`XDG_CONFIG_HOME` (a platform convention for the location of `config.toml` and the token file, not
a package-specific `KTALK_*` variable) and the pre-existing, unrelated `CLAUDE_PROJECT_DIR`
convention governed by `host-project-config-discovery`.

#### Scenario: A `.env` file with `KTALK_*` keys in the working directory is not read

- **WHEN** a `.env` file exists in the current working directory declaring `KTALK_SESSION_TOKEN`,
  `KTALK_BASE_URL`, or any other `KTALK_*` key, with values different from what the token file and
  `config.toml` hold
- **THEN** every resolved configuration value SHALL come from the token file and `config.toml`
  exclusively — the `.env` file's values SHALL NOT be used, and SHALL NOT be read at all

#### Scenario: `XDG_CONFIG_HOME` is still honored as a platform convention, not a package variable

- **WHEN** `XDG_CONFIG_HOME` is set to a custom directory
- **THEN** the token file and `config.toml` SHALL both resolve under that directory — this is not
  a regression of this requirement, because `XDG_CONFIG_HOME` is not a `KTALK_*` variable

### Requirement: Presence of a superseded `KTALK_*` variable, or a `.env` carrying one, is never silent and never blocks a working ritual

If any of the environment variables this package used to read before 4.0.0
(`KTALK_SESSION_TOKEN`, `KTALK_BASE_URL`, `KTALK_REGISTRY_DB`, `KTALK_TOKEN_FILE`,
`KTALK_PERSONAL_API_KEY`) is present in the process environment, or a `.env` file in the current
working directory declares any of them, `ktalk auth-status`, `ktalk doctor`, and every
configuration-error message this package prints SHALL name the exact variable found and state
that it is set but no longer read, pointing at removing it (including the common case of an
`env` block in `~/.claude/settings.json`). This detection SHALL NOT read the variable's value as a
credential, a URL, or a path, and SHALL NOT print the value itself — masked or not. A command
whose actual configuration (token file, `config.toml`, `--db`/host config for the registry path)
is complete and working SHALL still succeed; the detection is informational, not a new failure
mode.

#### Scenario: `auth-status` names a superseded variable it finds set

- **WHEN** any of the five superseded variables is set in the environment and `ktalk auth-status`
  runs
- **THEN** its output SHALL name that exact variable, state it is set but no longer read, and
  suggest removing it — without the variable's value appearing anywhere in the output

#### Scenario: `doctor` names a superseded variable it finds set

- **WHEN** any of the five superseded variables is set in the environment and `ktalk doctor` runs
- **THEN** its aggregated report SHALL name that exact variable under the relevant item, on the
  same terms as the `auth-status` scenario above

#### Scenario: A configuration-error message names a superseded variable it finds set, in addition to the missing value's own command

- **WHEN** a required value (session credential, base URL) is missing, and a superseded variable
  that used to carry a related value is set in the environment
- **THEN** the error SHALL still name the correct command to set the missing value, and SHALL
  additionally name the superseded variable found, stating it is not read

#### Scenario: A working ritual succeeds despite a superseded variable being set

- **WHEN** the token file and `config.toml` are both complete and valid, and one or more
  superseded variables are also set in the environment
- **THEN** the command SHALL complete exactly as it would with the superseded variables absent —
  their presence SHALL NOT cause a failure, only the naming described above

#### Scenario: The superseded variable's value never appears in any diagnostic text

- **WHEN** a superseded variable is set to a value containing a secret (`KTALK_SESSION_TOKEN`,
  `KTALK_PERSONAL_API_KEY`) or an internal hostname (`KTALK_BASE_URL`, `KTALK_REGISTRY_DB`,
  `KTALK_TOKEN_FILE`)
- **THEN** none of `auth-status`, `doctor`, or any configuration-error message SHALL print that
  value, in full or as a partial match, under any output mode (`--json` or plain text)

### Requirement: A missing required value is resolved only by instruction, never by an automatic write

Discovering that the session credential or the workspace address is missing SHALL NOT itself write
anything to disk — no automatic migration of a legacy variable's value into the token file or
`config.toml`. The configuration-error message naming the exact command (`ktalk token set` /
`ktalk config set base-url <url>`) is the only remediation path; running it is the operator's own,
explicit action.

#### Scenario: Discovering a missing value never writes a file

- **WHEN** a command runs with a superseded variable set and no working token file or
  `config.toml`
- **THEN** the command SHALL fail with the naming instruction above, and neither the token file
  nor `config.toml` SHALL be created or modified as a side effect of that failed attempt
