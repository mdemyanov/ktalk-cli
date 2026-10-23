---
title: "OPS-005: Выпуск 4.0.1 — нативная авторизация на родной Windows"
properties:
  - name: Тип контента
    value: [Runbook]
  - name: Фаза
    value: [Production]
  - name: Статус
    value: [Draft]
---

# OPS-005: Выпуск 4.0.1 — нативная авторизация на родной Windows

**Опоры:** `content/00-project/adr/ADR-028-native-windows-authorization-platform-policy.md`,
`content/30-requirements/2026-10-23-windows-native-auth.md`,
`content/40-architecture/qa-report-windows-native-auth.md`,
`content/40-architecture/security-review-windows-native-auth.md`,
`content/70-operations/OPS-004-pereezd-na-faylovuyu-konfiguratsiyu-i-vypusk-4-0-0.md`,
`pyproject.toml`, `src/ktalk_cli/fs_guard.py`, `src/ktalk_cli/token_file.py`,
`src/ktalk_cli/cli_token.py`

## Purpose

Использовать при выпуске `ktalk-cli` **4.0.1** — патч, закрывающий два отказа родной
Windows из отчёта пользователя (эпик ktalk-mcp-mls,
[ADR-028](../00-project/adr/ADR-028-native-windows-authorization-platform-policy.md),
FR-49…FR-53, NFR-25, NFR-26):

| Поведение | 4.0.0 (родная Windows) | 4.0.1 |
|---|---|---|
| `ktalk config set base-url`, `ktalk token set -` | `AttributeError` до записи — `O_NOFOLLOW` подставлялся константой, атрибута на Windows нет | Пишут: `getattr(os, "O_NOFOLLOW", 0)` в общем guard-слое; на POSIX набор флагов бит-в-бит прежний (FR-49, FR-50, FR-52) |
| Рукописный файл токена | Непригоден при любом содержимом: нативный `stat` сообщает `0o666`, барьер `0600` требует невыполнимого | Барьер не применяется при `os.name == "nt"` — граница защиты здесь изоляция профиля; форма содержимого проверяется по-прежнему (FR-51) |
| Совет диагностики | «почините: chmod 600» — на платформе неисполним | Функция (причина × платформа): chmod-совет только на POSIX; иначе — причина и `ktalk token set -` (FR-53) |

Патч не меняет поверхность конфигурации: `config.toml` и файл токена те же, что ввёл
[ADR-027](../00-project/adr/ADR-027-unified-config-and-honest-sync.md), — обновление
4.0.0 → 4.0.1 не требует от пользователя никаких переездов (в отличие от
[OPS-004](OPS-004-pereezd-na-faylovuyu-konfiguratsiyu-i-vypusk-4-0-0.md)).

**Этот рунбук документирует шаги, но не исполняет их** (тот же контур, что OPS-004
«Выпуск 4.0.0»: выпуск исполняет координатор по санкции владельца). Проверенное в текущем
дереве на 2026-10-23: `pyproject.toml:3` — `version = "4.0.0"`; PyPI содержит
`1.0.0…3.0.2, 4.0.0`, `4.0.0` — latest (`pypi.org/pypi/ktalk-cli/json`); теги origin
заканчиваются на `v3.0.2` — релиз 4.0.0 опубликован без git-тега и без GitHub Release
(проверено `git ls-remote --tags origin`), для 4.0.1 это чинится шагами 6 и 10 ниже.
Верификационное состояние эпика: полный сьют 736 passed / 0 failed / 0 errors на `5edabaa`
([QA-отчёт](../40-architecture/qa-report-windows-native-auth.md)); находки
security-ревью SEC-007 закрыты/приняты, критичных нет
([SEC-007](../40-architecture/security-review-windows-native-auth.md)).

## Preconditions

1. **Эпик слит в `main`.** Коммиты реализации достижимы из origin/main:

   ```bash
   git -C <дерево-пакета> fetch origin
   git -C <дерево-пакета> merge-base --is-ancestor 5edabaa origin/main && echo "merged: 5edabaa в main"
   ```

2. **Полный сьют зелёный на релизном HEAD** (эталон — 736 passed на `5edabaa`, QA-отчёт;
   счёт может вырасти, критерий — ноль падений и ошибок):

   ```bash
   uv run pytest tests/ -q
   ```

3. **ADR-028 Approved.** Статус решения поднят из Draft при приёмке эпика — до выпуска:

   ```bash
   sed -n '/name: Статус/{n;p;}' content/00-project/adr/ADR-028-native-windows-authorization-platform-policy.md
   # ожидается: value: [Approved]
   ```

4. **Гейт дерева зелёный** (`--full` = валидация контента + id-check + самотесты гейтов;
   тот же входной пункт, что OPS-004 «Выпуск 4.0.0» шаг 1):

   ```bash
   bash scripts/check.sh --full
   ```

5. **Рабочее дерево чистое** — релиз исполняется от `main`, ничего постороннего в коммит
   версии не попадает:

   ```bash
   git status --short   # ожидается: пусто
   ```

6. **Рабочая машина выпуска:** macOS/Linux с `uv`, `gh` (авторизован в
   `mdemyanov/ktalk-cli`), `~/.pypirc` с учётной записью PyPI (читает `twine`, не `uv
   publish` — см. Known problems).

## Выпуск 4.0.1

Последовательность: версия → коммит+пуш → тег → сборка → проверка → публикация → индекс →
GitHub Release. Каждый шаг называет ожидаемый исход; шаг с непрошедшим ожиданием — стоп,
не продолжать до разведения.

**1. Перейти на `main` и взять релизный HEAD.**

```bash
git switch main && git pull --ff-only origin main
```

**2. Поднять версию 4.0.0 → 4.0.1** (строка 3 `pyproject.toml`, единственное вхождение):

```bash
grep -n '^version' pyproject.toml        # до: 3:version = "4.0.0"
sed -i '' 's/^version = "4.0.0"$/version = "4.0.1"/' pyproject.toml   # macOS (BSD sed)
grep -n '^version' pyproject.toml        # после: 3:version = "4.0.1"
```

На Linux тот же шаг — `sed -i` без `''` (`sed -i 's/^version = "4.0.0"$/version = "4.0.1"/' pyproject.toml`).

**3. Закоммитить и запушить версию.**

```bash
git add pyproject.toml
git commit -m "chore(release): 4.0.1 — нативная авторизация на Windows (ktalk-mcp-mls)"
git push origin main
```

**4. Поставить аннотированный тег `v4.0.1`** (формат тегов — `vX.Y.Z`, существующие:
`v3.0.2`…; скачок истории `v3.0.2 → v4.0.1` — норма, см. Purpose):

```bash
git tag -a v4.0.1 -m "ktalk-cli 4.0.1 — нативная авторизация на родной Windows (ADR-028)"
git push origin v4.0.1
```

**5. Собрать артефакты.** `dist/` чистится перед сборкой: `twine upload dist/*` из OPS-004
_upload'ит всё содержимое каталога — остаток прошлой сборки (например, 4.0.0) уронит
публикацию конфликтом «версия уже существует»:

```bash
rm -rf dist && uv build
ls -l dist/   # ожидается: ktalk_cli-4.0.1-py3-none-any.whl и ktalk_cli-4.0.1.tar.gz
```

Состав sdist — белый список из `pyproject.toml` (`[tool.hatch.build.targets.sdist]`),
внутренние каталоги в архив не попадают; отдельной проверки состава не требуется.

**6. Проверить артефакты.** Свежий `twine` через `uvx` (локальный устаревший `twine` падает
на `Metadata-Version 2.5` артефактов hatchling — Known problems OPS-004, верно и здесь):

```bash
uvx --from twine twine check dist/*
```

Ожидается: `PASSED` для обоих артефактов.

**7. Опубликовать в PyPI.** Канал — `twine` из `~/.pypirc`, не `uv publish` (не читает
`.pypirc`, вынуждает токен в командную строку — красная линия, см. Known problems):

```bash
uvx --from twine twine upload --non-interactive dist/ktalk_cli-4.0.1*
```

**8. Подтвердить, что индекс увидел версию.** JSON API отвечает раньше, чем версия реально
ставится (мина OPS-004) — это необходимая, не достаточная проверка; следующая — retry-цикл:

```bash
curl -s -o /dev/null -w '%{http_code}\n' https://pypi.org/pypi/ktalk-cli/4.0.1/json   # ожидается: 200
```

**9. Проверить ставимость (retry, не одна попытка).** Неразрушающе для локальной
инсталляции — через `uvx`, не `uv tool install --force` (который заменил бы рабочую
инсталляцию машины выпуска):

```bash
until uvx --from "ktalk-cli==4.0.1" ktalk --version 2>&1 | tee /tmp/ktalk-401-install.log; do sleep 5; done
# ожидается в логе: ktalk-cli 4.0.1
```

Первая попытка сразу после upload типично отдаёт «No matching distribution» — повтор через
несколько секунд проходит (замер OPS-004 на том же классе пакета).

**10. Опубликовать GitHub Release** (для 4.0.0 не делалось — тега не было; закрывает
разрыв):

```bash
gh auth status
gh release create v4.0.1 --repo mdemyanov/ktalk-cli \
  --title "4.0.1 — нативная авторизация на родной Windows" \
  --notes "Платформенная политика авторизации (ADR-028): запись токена и адреса стенда работает на родной Windows (O_NOFOLLOW через getattr в общем guard-слое); рукописный файл токена пригоден — барьер 0600 не применяется при os.name == nt, граница защиты — изоляция профиля; совет диагностики — функция (причина × платформа), chmod-совет только на POSIX. POSIX-гарантии бит-в-бит прежние. Патч поверхности конфигурации не меняет."
gh release view v4.0.1 --repo mdemyanov/ktalk-cli --json tagName,isDraft -q '.'
# ожидается: {"tagName":"v4.0.1","isDraft":false}
```

## Приёмка на Windows 11 (внешний шаг репортёра)

Живая Windows-машина автоматикой эпика не покрывалась — ось платформы упражнялась
параметризацией в POSIX-процессе (NFR-26,
[QA-отчёт](../40-architecture/qa-report-windows-native-auth.md) «Граница доказанного»).
Приёмка — внешний человеческий шаг РЕПОРТЁРА на Windows 11 после публикации; выполняется
по этому чек-листу, результат сообщается в канал эпика ktalk-mcp-mls.

Предусловия репортёра: Windows 11, `uv` установлен, залогиненная вкладка стенда в
браузере. Оболочка — Git Bash либо PowerShell (исходный отчёт — Git Bash; отличие одно —
окончание ввода на шаге 5). Значение токена нигде не печатается и не пересылается в
отчёт — только исходы шагов.

1. **Установить 4.0.1 поверх 4.0.0** (та же команда онбординга, `--force` заменяет
   существующую инсталляцию):

   ```bash
   uv tool install 'ktalk-cli>=4.0.1' --force
   ```

   Ожидается: `Installed 1 executable: ktalk` (строка резолва — `ktalk-cli 4.0.1`).

2. **Проверить версию и PATH.**

   ```bash
   ktalk --version   # ожидается: ktalk-cli 4.0.1
   ```

   `command not found` — PATH: `uv tool update-shell` и перезапуск оболочки, затем повтор
   (проблема PATH — вне рамок ADR-028, закрывается заметкой онбординга, трек B).

3. **Получить session token браузера.** На залогиненной вкладке стенда DevTools (`F12`) →
   Console: `copy(JSON.parse(localStorage.session).data.token)` — токен в буфере обмена.
   UI-шаг, CLI-эквивалента нет (браузерная консоль); та же процедура, что OPS-004 «Переезд»
   шаг 1 (проверено 2026-10-23 по OPS-004).

4. **Записать адрес стенда** — шаг, падавший на 4.0.0 `AttributeError`:

   ```bash
   ktalk config set base-url https://<ваш-домен>.ktalk.ru
   ```

   Ожидается: `Записано: ...config.toml` и значение — без ошибок.

5. **Записать токен из буфера.** Вставить токен (`Ctrl+V` / правый клик), затем завершить
   ввод: **Git Bash** — `Ctrl+D`; **PowerShell/cmd** — `Ctrl+Z`, затем `Enter`:

   ```bash
   ktalk token set -
   ```

   Ожидается: `Токен записан: <путь> (права 0666), маска…` — на nt `file_mode()` показывает
   то, что сообщает `stat` (обычно `0666`); это дисплей, не отказ (ADR-028 §2).

6. **Проверить вердикт пригодности** — главный критерий патча (рукописный/командно-записанный
   файл более не бракуется платформой):

   ```bash
   ktalk token status
   ```

   Ожидается: `present: True` и `usable: True, <маска>` — при `usable: False` текст совета
   не должен предлагать chmod (на nt этот совет недостижим, FR-53); исход `usable: False` —
   стоп, сообщить точный вывод в канал эпика.

7. **Сводная диагностика** — агрегат всех проверок, включая пробный сетевой запрос:

   ```bash
   ktalk doctor
   ```

   Ожидается: `ok: true` (пустой список отказов). `auth: false` при зелёном шаге 6 —
   проверять токен/сеть, не патч: вердикт пригодности файла и живость сессии — независимые
   проверки (ADR-026).

**Критерий успеха приёмки:** шаги 1–7 пройдены по порядку, авторизация работает, и ни один
файл (`config.toml`, файл токена) не правился руками — ни редактором, ни chmod, ни
пересозданием каталога. Это ровно исход, которого не давала 4.0.0 на Windows.

## Откат

4.0.1 — патч без смены формата `config.toml`/файла токена: файлы, записанные 4.0.1, читает
и 4.0.0. Откат версии — да, откат данных — не нужен (тот же принцип, что OPS-004 «Откат»).

**1. Определить установленную версию.**

```bash
ktalk --version
```

**2. Откатить пакет потребителя на 4.0.0.**

```bash
uv tool install --force "ktalk-cli==4.0.0"
ktalk --version   # ожидается: ktalk-cli 4.0.0
```

4.0.0 подтверждена опубликованной (`pypi.org/pypi/ktalk-cli/json` → `releases`, проверено
2026-10-23).

**3. Что откат возвращает на Windows.** Именно ту пару отказов, ради которых выпущен
4.0.1: запись `config set`/`token set` снова падает `AttributeError`, а вердикт
пригодности снова отвергает любой файл токена (нативный `stat` сообщает `0o666`, барьер
`0600` непроходим). Откат на Windows — только держатель до исправленного патча, не рабочее
состояние. На POSIX откат чист: файлы 4.0.1 остаются валидными, `ktalk auth-status --json`
→ `alive: true` на рабочем credential.

**4. Держатель релиза: повторная публикация патча.** Повторная загрузка той же версии в
PyPI невозможна (PEP 592: yank не удаляет релиз; то же основание — комментарий состава
sdist в `pyproject.toml`). Лечение дефектного 4.0.1 — fix-forward 4.0.2 по этой же схеме:
шаги 1–10 «Выпуска» с заменой `4.0.1 → 4.0.2` (bump с `4.0.1`, тег `v4.0.2`, артефакты
`ktalk_cli-4.0.2*`), плюс два шага сверх схемы:

   ```bash
   uvx --from twine twine upload --non-interactive dist/ktalk_cli-4.0.2*
   uv tool install --force "ktalk-cli==4.0.2"   # на машинах потребителей
   ```

**5. Заградительная мера (опционально): yank 4.0.1.** Прячет 4.0.1 из дефолтного резолва
(`pip`/`uv` не выбирают yanked-версию, явная пин-установка остаётся возможной). UI-шаг,
CLI-эквивалента нет: pypi.org → проект `ktalk-cli` → Release files → `4.0.1` → Yank
(проверено 2026-10-23: в `twine --help` операции yank нет).

**6. Проверка успешности отката.**

```bash
ktalk --version          # ожидается: ktalk-cli 4.0.0 (или 4.0.2 после fix-forward)
ktalk auth-status --json # POSIX: alive: true; Windows: отказ вердикта — норма п.3
```

**7. Откат последействий.** Если `compat.json` плагина уже поднят на 4.0.1 (см.
«Последействия») — вернуть `package_version: "4.0.0"` тем же коммитом контура плагина.

## Последействия

Оба пункта — **отдельный репозиторий плагина `ktalk-plugin`** (трек B), свои гейты и
дисциплина коммитов; выполняются после подтверждённой приёмки, не блокируют сам выпуск:

1. **`compat.json` → 4.0.1.** Метка совместимости плагина с пакетом (сейчас
   `"package_version": "4.0.0"`, проверено 2026-10-23 в дереве плагина):

   ```bash
   cd <дерево-ktalk-plugin>
   python3 - <<'EOF'
   import json, pathlib
   p = pathlib.Path("compat.json")
   d = json.loads(p.read_text())
   d["package_version"] = "4.0.1"
   p.write_text(json.dumps(d, indent=2) + "\n")
   EOF
   git diff compat.json   # ожидается: только строка package_version
   ```

2. **Заметка в онбординге плагина:** нативная Windows теперь поддерживается штатно
   (установка `uv tool install 'ktalk-cli>=4.0.1'`, авторизация `config set`/`token set`
   без ручной правки файлов); отдельная строка — если после установки `ktalk` не найден,
   `uv tool update-shell` и перезапуск оболочки (PATH-проблема объявлена вне рамок ADR-028
   и закрывается документацией, не кодом пакета).

## Monitoring

CLI-инструмент, не сервис — рантайм-метрик нет (прецедент OPS-001…OPS-004 «Monitoring»).

- Проверка: `ktalk doctor --json` → поля `ok`/`failed_items` — единственный встроенный
  сигнал для собственного health-check; код возврата дублирует (`1` при непустом
  `failed_items`).
- Проверка: `ktalk auth-status --json` → поле `alive`; `ktalk token status --json` → поле
  `usable` (вердикт файла, без сети).
- Значения токенов и внутренние домены не должны попадать в вывод, логи или алерты вокруг
  команд выше — политика хранения секретов вне владения этой роли (DevSecOps, если
  активируется для пакета).

## Escalation

- On-call — оператор, инициировавший выпуск (локальный CLI одного владельца, не сервис с
  дежурством; прецедент OPS-001…OPS-004).
- Эскалировать координатору эпика ktalk-mcp-mls, если приёмка репортёра падает на свежей
  4.0.1 (любой стоп из шагов 2, 4, 5, 6, 7) — точный вывод команды в канал эпика; падение
  шага 6 (`usable: False`) или шага 4 (`AttributeError` survived) — признак неполноты
  платформенной развилки, эпик возвращается в Dev, не «дочитывается» рунбуком.
- Эскалировать, если `bash scripts/check.sh --full` красный на предусловии 4 — не
  публиковать до зелёного гейта ни при каких сроках (правило OPS-004 «Escalation»).
- Отказ аутентификации PyPI/GitHub на шагах 7/10 — к владельцу учётных записей
  (`~/.pypirc`, `gh auth login`), не обходить вводом токена в командную строку.

## Known problems

- **JSON API PyPI зелёный раньше, чем версия ставится** — см. шаги 8–9; retry-цикл, не
  одиночная попытка (мина OPS-004, верна для 4.0.1).
- **`uv publish` не читает `~/.pypirc`** — публикация только через `uvx --from twine
  twine upload`; токен не подставлять в командную строку/переменную окружения.
- **Локальный устаревший `twine` отвергает корректный артефакт** (`Metadata-Version 2.5`)
  — не признак сломанной сборки; `uvx --from twine` уже тянет актуальную версию.
- **Остаток `dist/` прошлого релиза роняет upload** конфликтом «версия уже существует» —
  шаг 5 начинает с `rm -rf dist`.
- **`ktalk` не найден после `uv tool install` на Windows** — PATH; `uv tool update-shell`
  и перезапуск оболочки; вне рамок ADR-028, закрывается онбордингом плагина (трек B).
- **Окончание ввода в `ktalk token set -` различается оболочками** — Git Bash: `Ctrl+D`;
  PowerShell/cmd: `Ctrl+Z` + `Enter`; зависание без ответа на шаге 5 приёмки — сначала
  проверить, что EOF действительно отправлен.
- **`права 0666` в `token status` на Windows читается странно** — это дисплей нативного
  `stat`, не отказ и не послабление (ADR-028 §2 «Negative»); на вердикт nt-ветка барьера
  не смотрит.
- **Откат на 4.0.0 возвращает исходный дефект Windows** — см. «Откат» п.3: держатель, не
  рабочее состояние.
- **`$?` после пайпа не читает код возврата `ktalk`** — мерить без пайпа либо через
  `${PIPESTATUS[0]}` (прецедент OPS-002…OPS-004).

## Связанные статьи

- [ADR-028 — платформенная политика авторизации на родной Windows](../00-project/adr/ADR-028-native-windows-authorization-platform-policy.md) — предмет релиза
- [Требование: авторизация и конфигурация на родной Windows](../30-requirements/2026-10-23-windows-native-auth.md) — FR-49…FR-53, NFR-25, NFR-26
- [QA-отчёт windows-native-auth](../40-architecture/qa-report-windows-native-auth.md) — 736 зелёных, граница доказанного
- [Security review SEC-007](../40-architecture/security-review-windows-native-auth.md) — вердикт без критичных находок
- [OPS-004 — файловая конфигурация и выпуск 4.0.0](OPS-004-pereezd-na-faylovuyu-konfiguratsiyu-i-vypusk-4-0-0.md) — канал публикации, мины PyPI/twine, прецедент отката
- [ADR-027 — единый механизм конфигурации](../00-project/adr/ADR-027-unified-config-and-honest-sync.md) — поверхность, которую патч не меняет
- [ADR-026 — сводная диагностика](../00-project/adr/ADR-026-diagnostics-and-refusal-completeness.md) — `ktalk doctor`
- Capability: `openspec/specs/talk-api-auth-modes/spec.md`,
  `openspec/specs/cli-configuration-mechanism/spec.md`
