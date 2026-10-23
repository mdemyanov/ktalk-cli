---
title: "AT-design: авторизация и конфигурация на родной Windows"
properties:
  - name: Тип контента
    value: [Test Design]
  - name: Фаза
    value: [Production]
  - name: Статус
    value: [Draft]
---

# AT-design: авторизация и конфигурация на родной Windows

Тест-дизайн и красные стабы задачи qa-001 (эпик `ktalk-mcp-mls`, лист 13) к
[ADR-028](../00-project/adr/ADR-028-native-windows-authorization-platform-policy.md).
Источник AC —
[«Авторизация и конфигурация на родной Windows»](../30-requirements/2026-10-23-windows-native-auth.md)
(FR-49…FR-53, NFR-25, NFR-26 — требование несёт свои AC); контракты —
`openspec/specs/talk-api-auth-modes/spec.md` (группа «The token file lifecycle SHALL deliver
the same outcomes on every supported platform…», 7 сценариев) и
`openspec/specs/cli-configuration-mechanism/spec.md` (сценарии «`ktalk config set base-url`
succeeds on native Windows», «Form validation of the URL does not change with the platform»,
«POSIX symlink refusal on the config write path is unchanged»).

Красная линия роли: код реализации (`fs_guard.py`, `token_file.py`, `cli_token.py`,
`talk_config.py`) не пишется — задача Dev. Все тесты волны — в одном новом файле
`tests/test_windows_native_auth.py`: ось «платформа» — новый предмет, для него заведён
узкий файл (домашний стиль). Существующие файлы не тронуты; POSIX-ассерты
`tests/test_code_review_dev003.py` («Находка 7») обязаны остаться зелёными без правок —
эта неизменность сама сценарий (AC-FR52-2, NFR-25 AC1).

Параметризация платформой — `monkeypatch.setattr(os, "name", "nt")` и/или снятие атрибута
`os.O_NOFOLLOW` (`monkeypatch.delattr`), подмены результата `stat` не требуется: на POSIX-раннере
созданный вручную файл с `chmod 0o666` — точный аналог того, что нативный `stat` сообщает
на Windows (NFR-26: живая машина не нужна). Ось nt пришпиливает `pathlib.Path` к
POSIX-классу на время патча: диспетчер `Path.__new__` читает `os.name` в момент вызова,
и без пришпиливания сама stdlib отказывает `NotImplementedError` на первом
конструировании пути — раннер остаётся POSIX, подменяется только ось, которую читает
код пакета. Подсказка Dev: развилки читают `os.name`
в момент вызова (не кэшируют при импорте), иначе monkeypatch-параметризация не работает.
На момент передачи Dev: 17 красных (параметры/тесты), 20 зелёных — раскладка в таблице.

## Покрытие AC

Статусы: **red (new)** — поведения на 4.0.0 нет, тест красный до правки Dev;
**green (guard)** — уже верно, фиксирует норму от регрессии при введении развилки;
**green (warden)** — зелёный и сейчас, но по другой причине, чем норма (после правки
остаётся зелёным уже по правильной причине); **red/green (параметр)** — матрица, где
часть параметров красная, часть зелёная, исход виден по каждому параметру отдельно.

| AC ID | AC требования / `#### Scenario:` спеки | Assertion outline | Тип | Тест-функция / файл | Статус |
|---|---|---|---|---|---|
| AC-FR49-1 | FR-49 AC1; «`ktalk config set base-url` succeeds on native Windows» | при `os.name="nt"` `write_base_url` не падает `AttributeError`, значение читается обратно `read_base_url` | unit | `test_ac_fr49_1_base_url_write_succeeds_on_native_windows` / `test_windows_native_auth.py` | red (new) |
| AC-FR49-2 | FR-49 AC2; тот же сценарий, ветка rewrite | повторная запись при nt: читается только новое значение, старого нет ни целиком, ни хвостом | unit | `test_ac_fr49_2_base_url_rewrite_on_native_windows_replaces_value_wholesale` / тот же | red (new) |
| AC-FR49-3 | FR-49 AC3; «Form validation of the URL does not change with the platform» | при nt те же формы отказа `ValueError` (не http(s), не абсолютный, control-символ); ни `config.toml`, ни `.tmp`-остатка не появилось | unit | `test_ac_fr49_3_url_form_validation_identical_on_native_windows` (параметризован) / тот же | green (guard) |
| AC-FR49-4 | FR-49/FR-50 через общий guard-слой; ADR-028 §1 | без атрибута `os.O_NOFOLLOW` (снят `delattr`, `os.name="nt"`) `open_temp_exclusive` строит флаги через `getattr` и открывает файл, не поднимая `AttributeError` | unit | `test_ac_fr49_4_open_temp_exclusive_without_o_nofollow_attribute_does_not_raise` / тот же | red (new) |
| AC-FR50-1 | FR-50 AC1; «`ktalk token set -` succeeds on native Windows» | при nt `write_token` валидного значения (границы 16 и 64 символа) доходит до конца, файл записан | unit | `test_ac_fr50_1_token_write_succeeds_on_native_windows` (параметризован длиной) / тот же | red (new) |
| AC-FR50-2 | FR-50 AC2 | при nt короткое/с посторонними символами/слишком длинное значение — тот же отказ формы `ValueError`, файла и `.tmp`-остатка нет | unit | `test_ac_fr50_2_token_form_validation_identical_on_native_windows` (параметризован) / тот же | green (guard) |
| AC-FR50-3 | FR-50 AC3 | после записи при nt `read_token()` возвращает записанное значение, `status_payload()["usable"] is True` — credential разрешается без ручных действий | unit | `test_ac_fr50_3_written_token_resolves_as_credential_on_native_windows` / тот же | red (new) |
| AC-FR51-1 | FR-51 AC1; «A manually written token file is usable on native Windows» | рукописный файл `0o666` (что нативный `stat` и сообщает) с корректным содержимым при nt: вердикт «пригоден», значение используется | unit | `test_ac_fr51_1_handwritten_token_file_usable_on_native_windows` / тот же | red (new) |
| AC-FR51-2 | FR-51 AC2; «POSIX wide-mode rejection is unchanged» | POSIX-плечо пары: рукописный `0o644`/`0o604`/`0o666` на POSIX — по-прежнему «не пригоден» | unit | `test_ac_fr51_2_posix_wide_mode_handwritten_still_unusable` (параметризован mode) / тот же | green (guard) |
| AC-FR51-3 | FR-51 AC3; «A manually written file with non-token content stays unusable on native Windows» | содержимое не по формату — вердикт «не пригоден» на ОБЕИХ платформах: пригодность означает корректную форму, а не любое содержимое | unit | `test_ac_fr51_3_nontoken_content_unusable_on_both_platforms` (параметризован платформой) / тот же | red/green (параметр: posix-плечо red — сегодня «usable» для любого непустого содержимого, это находка маскировки; nt-плечо green (warden)) |
| AC-FR51-4 | FR-51 AC1+AC2 вместе; NFR-26 AC2 | матрица «тот же файл × платформа»: (nt, 0666)→токен; (nt, 0400)→токен; (posix, 0666)→None; (posix, 0600)→токен (нижняя граница барьера) — поломка любой ветки роняет только свой параметр | unit | `test_ac_fr51_4_read_token_platform_matrix_same_file` (параметризован парой) / тот же | red/green (параметр: nt-плечи red, posix-плечи green) |
| AC-FR52-1 | FR-52 AC1; «POSIX wide-mode rejection is unchanged» | дублируется AC-FR51-2 (тот же тест); плюс существующий `test_read_token_refuses_world_readable_file` (`test_token_file.py`) остаётся зелёным без правок | unit | `test_ac_fr51_2_…` + существующий | green (guard) |
| AC-FR52-2 | FR-52 AC2; «POSIX symlink refusal on the token write path is unchanged»; «Находка 7» | симлинк на месте файла токена либо его родителя — отказ `ValueError` до создания чего-либо; плюс тесты «Находки 7» (`test_code_review_dev003.py`) остаются зелёными без правок | unit | `test_ac_fr52_2_posix_symlink_on_token_path_refused_unchanged`, `test_ac_fr52_3_posix_symlink_on_token_parent_refused_unchanged` / тот же | green (guard; покрытие новым тестом — прежде симлинк итогового пути/родителя не покрывался ничем, только `.tmp`) |
| AC-FR52-3 | FR-52 AC3; «POSIX symlink refusal on the config write path is unchanged» | симлинк на месте `config.toml` либо его родителя — отказ до записи | unit | `test_ac_fr52_4_posix_symlink_on_config_path_refused_unchanged`, `test_ac_fr52_5_posix_symlink_on_config_parent_refused_unchanged` / тот же | green (guard) |
| AC-FR52-4 | FR-52 AC4; «POSIX resulting permissions are unchanged»; ADR-028 §2 (сторона записи не развиливается) | после POSIX-записи права `0600`/`0700` (токен) и `0644`/`0700` (конфиг) — как прежде; дублируется AC-NFR25-2 противоположным плечом | unit | `test_ac_fr52_6_posix_resulting_permissions_unchanged` / тот же; плюс существующие `test_token_file.py`, `test_talk_config.py` | green (guard) |
| AC-FR52-5 | FR-52; ADR-028 §1 (POSIX-флаги бит-в-бит) | перехват `os.open`: флаги на POSIX = `O_WRONLY\|O_CREAT\|O_EXCL\|O_NOFOLLOW` бит-в-бит — `getattr` возвращает ту же константу | unit | `test_ac_fr52_7_open_temp_exclusive_posix_flags_bit_identical` / тот же | green (guard) |
| AC-FR52-6 | FR-52/NFR-25; ADR-028 §2 («исключение — только nt, не „не posix“») | при `os.name="sunos"` (биты выразимы, не nt) барьер `0600` остаётся: `0o666` — «не пригоден», fail-closed по умолчанию | unit | `test_ac_fr52_8_barrier_skips_only_for_nt_not_any_nonposix_name` / тот же | green (guard; фиксирует условие развилки ровно `"nt"`) |
| AC-FR53-1 | FR-53 AC1; «Remediation advice is executable on the platform that printed it» (ветка nt) | при nt и любой причине «не пригоден» совет вида «почините: chmod 600» не печатается (`token status` и `--json`-payload) | integration | `test_ac_fr53_1_no_chmod_advice_on_native_windows` / тот же | red (new) |
| AC-FR53-2 | FR-53 AC2 | POSIX, права шире `0600`: совет печатается и исполним — исполнение (`chmod 600`) на той же машине ведёт к вердикту «пригоден» | integration | `test_ac_fr53_2_posix_wide_mode_chmod_advice_remains_and_is_executable` / тот же | green (guard) |
| AC-FR53-3 | FR-53 AC3; ADR-028 §3 | матрица (платформа × причина): совет либо исполним, либо называет причину и `ktalk token set -`; chmod — только пара (POSIX, права шире), остальные причины разводятся по отдельности, не сшиваются одной фразой | integration | `test_ac_fr53_3_advice_names_cause_and_working_cure_for_other_causes` (параметризован) / тот же | red (new: причины сегодня не разводятся — один сшитый текст для трёх причин) |
| AC-NFR25-1 | NFR-25 AC1 | тот же набор POSIX-регрессий: AC-FR52-2…AC-FR52-5, «Находка 7» без правок, бит-в-бит флаги (AC-FR52-5) | — | строки AC-FR52-2…AC-FR52-5 этой таблицы + существующие файлы | green (guard) |
| AC-NFR25-2 | NFR-25 AC2 | при nt запись не посылает файлу явного послабления: после `write_token` биты group/other у файла и каталога не открыты инструментом (`mode & 0o077 == 0`), chmod-сторона не снята с ветки | unit | `test_ac_nfr25_2_nt_write_applies_no_permission_loosening` / тот же | red (new) |
| AC-NFR26-1 | NFR-26 AC1 | обе платформенные ветки исполняются одним POSIX-раннером в одном процессе без живой Windows: матрица AC-FR51-4 + AC-FR49-4 + AC-FR53-1 — само исполнение файла командой ниже и есть проверка | unit | строки AC-FR51-4, AC-FR49-4, AC-FR53-1 (матрицы на monkeypatch) | green (guard — доказывается прогоном) |
| AC-NFR26-2 | NFR-26 AC2 | поломка платформенного поведения одного из путей записи или вердикта роняет параметр соответствующей платформы: у каждой пары-замка есть плечо на каждую ось (AC-FR51-4, AC-FR51-3, AC-FR53-3) | — | те же параметризованные тесты | green (guard — свойство матриц) |

## Boundary cases

- Нижняя граница барьера: mode ровно `0600` на POSIX — пригоден (`AC-FR51-4`, параметр
  (posix, 0600)); минимальное нарушение `0o604` — не пригоден (`AC-FR51-2`).
- Границы длины токена на nt: 16 символов — успех, 64 — успех, 15 и 65 — отказ формы
  (`AC-FR50-1`, `AC-FR50-2`).
- Граница условия развилки: `os.name="sunos"` — биты выразимы, барьер остаётся; не
  «всё, кроме posix» (`AC-FR52-6`).
- Граница причины: пустой файл при mode `0600` — причина «пустой», не «права шире»;
  рукописный `0o666` с мусором на nt — причина «содержимое», не «права» (`AC-FR53-3`).

## Error cases (два обязательных класса)

**Malformed/mistyped input (некорректное значение от целевого пользователя):**
значения, которые оператор действительно вставляет руками, а не отсутствие значения.
- `AC-FR49-3` — не-абсолютный адрес (`ftp://`, `not-a-url`) и адрес с control-символом
  при nt: отказ тот же, что на POSIX, файл не появляется.
- `AC-FR50-2` — короткий токен, с дефисами/пробелами, не-ASCII, 65 символов при nt:
  тот же отказ формы, `.tmp`-остатка нет.
- `AC-FR51-3` — рукописный файл с мусорным содержимым: вердикт «не пригоден» обязан
  остаться отказом по форме значения, а не превратиться в «любое содержимое годится».

**Masked failure (тихий успех/послабление вместо наблюдаемого отказа):**
- `AC-FR51-3` (posix-плечо) — сегодняшняя находка: вердикт не проверяет формат, файл
  `0600` с мусором отчитывается «usable» и мусор идёт в credential как источник
  авторизации; фиксируется как красный против нормы спеки «usability still means a
  well-formed value».
- `AC-FR53-1`, `AC-FR53-3` — неисполнимый совет: «chmod 600» при nt уводит оператора к
  действию, которое не может изменить исход (chmod под MSYS не меняет то, что видит
  нативный `stat`); сшитый текст трёх причин в одном сообщении маскирует настоящую
  причину. Неисполнимый совет — дефект того же класса, что сам отказ (FR-53).
- `AC-FR49-3`/`AC-FR50-2` — отсутствие полузаписанного файла: после отказа формы ни
  итогового файла, ни `.tmp`-остатка — отказ не оставляет тихого частичного состояния.

## Замечания для Dev

1. Развилки читают `os.name` в момент вызова; `getattr(os, "O_NOFOLLOW", 0)` — единственное
   выражение флагов в `open_temp_exclusive`, без копий в потребителях (ADR-028 §1, альтернатива
   «развилка в каждом пути» отклонена).
2. `AC-FR53-3` требует разводки причин в `token_file.status_payload` (единственная точка
   сборки, ADR-026): тесты проверяют наблюдаемый текст `token status`/payload, не имена
   внутренних ключей — имя поля причины остаётся за Dev.
3. Тесты «Находки 7» (`test_code_review_dev003.py`) после правки обязаны остаться зелёными
   без единой правки: бит-в-бит флаги на POSIX делают правку невидимой для них
   (AC-FR52-2, AC-FR52-5). Их падение — сигнал, что `getattr`-выражение изменило POSIX-флаги.
4. Спорные места, найденные проектированием: вердикт сегодня не проверяет формат
   (`AC-FR51-3`, posix-плечо) — норма спеки требует проверки; причиной «содержимое не
   похоже на токен» в матрице совета (ADR-028 §3) она становится только после этой правки.

## Not covered (out of scope)

- Реальная Windows-машина, ACL-профилей, `icacls`/`win32security` — вне рамок ADR-028
  (изоляция профиля — граница платформы, инструмент её не аудирует).
- Платформы кроме posix/nt (WSL — POSIX-сторона, Cygwin): ось параметризации допускает
  добавление, гарантии не фиксируются.
- PATH-проблема онбординга (`uv tool update-shell`) — отдельное требование, не FR-49…FR-53.
- Точные формулировки новых советов диагностики — решение SA/Dev; проверяется свойство
  исполнимости, не текст.
