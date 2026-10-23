# ktalk-cli

CLI `ktalk` для доступа к записям Контур.Толк (KTalk) и операционного реестра на SQLite.
MCP-слой снят ADR-022 целиком — единственная поверхность пакета сегодня CLI.

## Стиль (безусловное правило)
Писать сухо и сжато — в ответах, коммитах, статьях `content/`, докстрингах. Вывод, потом
обоснование; без преамбул, повторов и похвалы. Нет факта — так и сказать. Правило
действует всегда и приоритетнее привычки к развёрнутости.

## Entry points и команды
- `ktalk = ktalk_cli.cli:main` — единственная точка входа (реестр + чтение/запись контура)
- `bash scripts/check.sh --fast` — гейты контура (тот же прогон, что на pre-commit)

## Architecture
Один пакет `ktalk_cli`, единая точка входа CLI.
- Планирование отдаёт только предпросмотр (`create-meeting-preview`), создание — отдельная
  подтверждаемая команда (ADR-005/ADR-016)
- Пути API живут в таблице `OPERATION_PROFILES` (`auth.py`), не хардкодом в методах
- `calendar_reader.py`: окно календаря режется клиентом (сервер лимитирует 7 днями, потолок
  сегмента 100, `skip` не работает)
- `cli.py`: `_REGISTRY_FREE_COMMANDS` — команды, не открывающие БД; `contour_diagnostics.py` —
  диагностика недокументированного контура (ADR-004)
- Контракты API, режимы авторизации и эмпирика поведения (спеке верить нельзя) — в
  `src/ktalk_cli/CLAUDE.md`, грузится при работе с файлами под `src/`

## Conventions
- Ошибки API → человекочитаемые сообщения на русском; форматирование имён и длительности —
  в `formatters.py`. Async everywhere (httpx).

## CLI / реестр (registry)
- **SQLite — операционный source of truth**; `registry.md` в vault — генерируемое read-only
  зеркало (`ktalk export`), не редактировать руками.
- Статусы: `new → done|skipped|partial`, `partial → done`. Экспирация: записи `new` строго
  старше N дней (по умолчанию 7) → `skipped` при `sync`.
- Конкурентность: WAL + `busy_timeout=5000`, транзакция на операцию — параллельные `mark-*`
  из фоновых агентов безопасны.
- `--json` у всех команд печатает валидный JSON в stdout; ошибки — в stderr с ненулевым
  кодом возврата (навык/агент парсят stdout).
- Путь к БД бинарный → gitignore в vault (`.registry.db`, `-wal`, `-shm`). `ktalk migrate
  <vault>` — разовый импорт из markdown-реестров.

## Документарный контур (плагин nauta)
Планы `docs/superpowers/` остаются как есть, ретроспективно не переносятся. Решение принято —
пиши ADR; «что должно работать» — требование. PM декомпозирует, но не пишет код.
- `00-project/` — roadmap и ADR; `10-domain/` — исследования; `30-requirements/` — требования
  и AC; `40-architecture/` — спеки и контракты; `60-implementation/` — где реализация
  разошлась со спекой и почему; `70-operations/` — рунбуки (ADR-023 §3).
- Каждая статья (кроме `_index.md`) обязана нести `properties: - name: Тип контента` в
  object-нотации и быть достижимой по ссылке из `_index.md` — иначе гейт даёт error (нет
  типа) или warning (сирота).
- ADR длиннее 150 строк не проходит: детализация — в companion-спеку
  `content/40-architecture/<stem>-spec.md`.

## Пара «требование → контракт» (openspec/, ADR-021)
Строка `**Capability:**` (правило трёх домов ниже) указывает на контракт поведения в
`#### Scenario:`. Гейт проверяет форму пути раньше его существования: ссылка на несуществующую
спеку красит дерево громче отсутствия ссылки — не пиши её, пока файла нет. `openspec/specs/`
не заводится пустым каркасом — материализуется файл-за-файлом вместе с первой спекой
(`.nauta-ids.yaml`, пространство `scenario`). Граница восьми capability и порядок спек —
[ADR-021](content/00-project/adr/ADR-021-requirement-capability-pairing.md).

## Гейты (pre-commit)
`core.hooksPath=.githooks` → `scripts/check.sh --fast`. Требует `uv` в PATH. Пороги — в
`.nauta-gates.yaml`, обоснование — `content/40-architecture/ADR-001-nauta-contour-spec.md`.
- `src/ktalk_cli/registry.py` заморожен грандфазером на 562 строках: рост даёт error.
  Снимается расщеплением класса `Registry`, не поднятием потолка.
- `scripts/` и `.githooks/` — payload плагина (`/nauta:sync-scripts`, sha256 в
  `.nauta-scripts-basis.yaml`); правка руками делает файл конфликтом и он перестаёт
  обновляться — нужна своя версия, путь в `skip:`.
- Обход разовый: `git commit --no-verify`. Отключить: `git config --unset core.hooksPath`.

## Gramax (плагин gramax)
`content/` — валидный Gramax-каталог, `.doc-root.yaml` принадлежит Gramax, конфигурацию гейтов
туда не класть (для неё есть `.nauta-gates.yaml`). Новое значение свойства сначала объявляется
в `.doc-root.yaml`, потом используется в статье; `filterProperties` правится синхронно с
`properties`. В `_index.md` не бывает `properties`. Диаграммы — скиллом `mermaid`: отдельный
`.mermaid`-файл рядом со статьёй, не inline.

<!-- nauta:managed:begin protocol=1 — блок до строки nauta:managed:end целиком перезаписывается командой /nauta:init: правка внутри него не переживает следующий прогон, свой текст держите снаружи блока. -->

## Working language

Think in English: reasoning, planning and working notes stay English whatever the request's
language. Answer the user in Russian and write every `content/` file in Russian. Quotations,
paths, commands and identifiers keep their source language.

## Reasoning requirements

1. **Act first.** When information is needed, read it with a tool rather than guess or ask
   for it; ask the human only what the tree cannot answer. The intent and the perimeter of a
   request are not in the tree — if they cannot be named from the request, ask.
2. **Facts, not versions.** Quote tool output, cite files, show the run. If you have not
   checked it, do not say it.
3. **One tool per goal.** Do not duplicate searches and do not re-read what is already
   known. Independent tasks go in parallel calls.
4. **Verify before you claim.** "Works", "fixed", "done" — only with proof: a test, command
   output, a grep result.
5. **Brevity.** A structured answer without filler: problem → solution → result.
6. **Guides go into memory.** Created an agent, a script or a process — record it in
   auto-memory (a memory file plus a line in its `MEMORY.md` index) for other agents.

## Order of work

Role work is done by the subagents of the `nauta` plugin; coordination is held by the main
context (`/nauta:pm`). Canonical order: Researcher (optional) → BA → SA → QA-author → Dev →
QA-runner → BA acceptance → DevOps (when there is a deploy). The role catalogue and the
subagent call contract live in `AGENTS.md`.

## The three-homes rule

- Survives the epic's closure as an answer to "why so" → `content/`.
- A machine-checkable behaviour contract → `openspec/specs/<capability>/spec.md`.
- Lives only inside an epic (queue, stages, round counters, test-report) → the «стор задач»
  store, **never** in `content/`.

An article in `content/` and its capability spec declare the pair with the `**Capability:**`
line. «Язык дельты» ("now it became", "round 3", "reworked after review") is forbidden in a
permanent document.

## Red lines (universal)

- DO NOT publish secrets: `.env`, tokens, API keys, credentials, private keys. The content
  of every new file is checked before `git add`; a real value instead of a placeholder is a
  blocker.
- DO NOT include PII: real names, contacts, personal data.
- DO NOT change `content/.doc-root.yaml` and the properties schema without an SA decision
  and an ADR.
- DO NOT create articles in `content/` without the mandatory properties.
- DO NOT take a `/nauta:dev` task without a preceding SA artefact.
- DO NOT hand tests to QA-runner before QA-author's stubs.
- Tests and linters (when the project has them) — green before a commit.

## Size

Write densely: tables and lists instead of walls of text; the leading sentence carries the
main point. The line sum of `CLAUDE.md` + `AGENTS.md` is the subject of the size gate; the
threshold lives in `.nauta-gates.yaml`, and without that file the check stays silent —
"Errors: 0" from the validator then means "not checked", not "no violations".

## Self-improvement

- `content/lessons-learned.md` — the team's append-only journal of lessons.
- Artefacts of this class are compacted periodically; the working sample of the procedure is
  the header of that very journal.
- Findings about tools and APIs go to auto-memory, not to `content/`.

<!-- nauta:managed:end -->
