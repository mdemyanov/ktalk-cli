#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Прибор цены сессии и вердикт по бюджету — ADR-102 Д1/Д2 (NA-EPIC-52, задача DEV-448).

Единица счёта — УНИКАЛЬНЫЙ `message.id`: одно обращение к модели записано в транскрипт
несколькими строками, и каждая несёт СВОЮ копию `message.usage`. Наивная сумма по строкам
даёт 15 269 107 против 6 127 395 по обращениям (2,49x, замер §1.1 спутника ADR-102) — поэтому
здесь усушка идёт по id, а не по строкам.

Прибор и вердикт живут в ОДНОМ файле по Д1 дословно: разнеси их по двум — и правило печати
разойдётся с правилом сравнения, ровно тот дефект, что решением чинится. Профиль правила счёта
(`counting-rule`) печатается ВСЕГДА, включая отчёт без бюджета, и дословно повторяется ключом
`sessionCostBudget` (.nauta-gates.yaml); расхождение профилей — отказ сравнения, а не молчаливое
сравнение несравнимого.

Границы (§5 спутника): читает файлы и ничего не пишет; в дерево не переносит содержимое
транскриптов — только агрегаты и ГОЛОВЫ команд; вердикта по величине, которой дерево не задаёт
(вклад TTL кэша платформы, доля ходов с двумя и более инструментами), не выносит.

Разрешение сессии — три ступени §1.4: аргумент (позиционный либо `--session`) →
`$CLAUDE_CODE_SESSION_ID` → объявленный отказ. Выбора «самый свежий файл по mtime» нет ни на
одной ступени: это то же необъявленное правило счёта, только спрятанное глубже.

Коды — объявленная ЧЕТВЁРКА (§13.2 спутника): 0 — в бюджете, либо ключа нет, либо транскрипта
нет; 1 — НЕ СМОГ (сессия не названа, конфигурация неполна, профили разошлись); 2 — использование;
3 — ИЗМЕРИЛ, превышение. Мягкость кода 3 объявлена на ВЫЗОВЕ, не здесь: прибор несёт честный код.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import os
import pathlib
import re
import sys
from datetime import datetime

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
GATES = REPO_ROOT / ".nauta-gates.yaml"
UNIT = "unique-message-id"
ACTOR_SET = "session-file + <sid>/subagents/*.jsonl"
CLASSIFIER = "executable-position"
COLD_PAUSE = 300
EARLY_CALLS = 10                 # «первые обращения актора» предела раннего результата
EARLY_LIMIT = 8192               # предел раннего результата, символов (= предел брифа стадии)
NOT_MEASURED = "NOT-MEASURED:"   # форма Д5 дословно
TOP_RESULTS = 5

# Перечень обёрток объявлен, а не подразумевается (пункт 5 §2 спутника). Обёртка сама тоже
# считается именем: `bash scripts/check.sh` даёт {bash, check.sh}, не одно из двух.
WRAPPERS_NEXT = {"bash", "sh", "zsh", "env", "time", "nohup", "xargs", "sudo", "npx"}
WRAPPERS_SUB = {"uv": {"run", "tool"}, "python": {"-m"}, "python3": {"-m"}}
VALUE_FLAGS = {"--with", "--with-requirements", "--python", "--index", "--extra", "-p"}
SEARCH_NAMES = {"grep", "rg", "ag", "ack", "find", "fd", "ripgrep"}
SEARCH_TOOLS = {"Grep", "Glob"}
SLICE_MARKS = ("preflight", "role-slice")
BRIEF_RUNNER = "wave-brief.py"   # §13.3: брифом считается ЗАПУСК прибора, не имя в команде
ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
REDIRECT_RE = re.compile(r"(?:^|\s)\d?>>?\s*([^\s&|;<>]+)")
GATE_CLASSES = ("pytest", "check.sh")   # порог §7: `pytest` ∪ `check.sh`, союз по КОМАНДЕ


class BudgetError(Exception):
    """Отказ конфигурации: бюджет прочитан, но неполон либо несравним (§3, строки 2-4)."""


@dataclasses.dataclass
class Call:
    """Одно обращение к модели — уникальный `message.id`, склеенный из своих строк."""
    cid: str
    ts: float
    read: int = 0
    write: int = 0
    gen: int = 0
    tools: list = dataclasses.field(default_factory=list)   # [(имя инструмента, вход)]


def _ts(raw: str) -> float:
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return 0.0


def _segments(cmd: str, depth: int = 0) -> list[list[str]]:
    """Пункты 1-2 §2: резка на сегменты по `&&`, `||`, `;`, `|`, переводу строки ТОЛЬКО вне
    кавычек; закавыченный текст выбрасывается целиком как данные. Подстановка `$( … )`
    открывает вложенный сегмент — в том числе внутри двойных кавычек, где она исполняется
    (внутри одинарных не исполняется и не открывает)."""
    segs: list[list[str]] = []
    tokens: list[str] = []
    tok = ""
    i = 0
    n = len(cmd)
    while i < n:
        c = cmd[i]
        if c == "'":
            j = cmd.find("'", i + 1)
            i = n if j < 0 else j + 1
            if tok:
                tokens.append(tok)
                tok = ""
            continue
        if c == '"':
            j = i + 1
            while j < n and cmd[j] != '"':
                j += 2 if cmd[j] == "\\" else 1
            if depth < 4:
                for sub in _substitutions(cmd[i + 1:j]):
                    segs.extend(_segments(sub, depth + 1))
            i = j + 1
            if tok:
                tokens.append(tok)
                tok = ""
            continue
        if cmd.startswith("$(", i):
            j = _close_paren(cmd, i + 1)
            if depth < 4:
                segs.extend(_segments(cmd[i + 2:j], depth + 1))
            i = j + 1
            continue
        if cmd.startswith("&&", i) or cmd.startswith("||", i):
            i += 2
            c = ";"
        elif c in ";|\n":
            i += 1
        else:
            if c in " \t":
                if tok:
                    tokens.append(tok)
                    tok = ""
            else:
                tok += c
            i += 1
            continue
        if tok:
            tokens.append(tok)
            tok = ""
        if tokens:
            segs.append(tokens)
            tokens = []
    if tok:
        tokens.append(tok)
    if tokens:
        segs.append(tokens)
    return segs


def _close_paren(text: str, start: int) -> int:
    depth = 0
    for k in range(start, len(text)):
        if text[k] == "(":
            depth += 1
        elif text[k] == ")":
            depth -= 1
            if depth == 0:
                return k
    return len(text)


def _substitutions(text: str) -> list[str]:
    out, i = [], 0
    while True:
        i = text.find("$(", i)
        if i < 0:
            return out
        j = _close_paren(text, i + 1)
        out.append(text[i + 2:j])
        i = j + 1


def _skip_options(tokens: list[str]) -> list[str]:
    k = 0
    while k < len(tokens) and tokens[k].startswith("-"):
        k += 2 if tokens[k] in VALUE_FLAGS else 1
    return tokens[k:]


def _names(tokens: list[str], depth: int = 0) -> set[str]:
    """Пункты 3-6 §2: ведущее присваивание пропускается; имя — БАЗОВОЕ имя пути первого
    исполняемого токена; объявленные обёртки разворачиваются и сами тоже считаются именами."""
    idx = 0
    while idx < len(tokens) and ASSIGN_RE.match(tokens[idx]):
        idx += 1
    rest = _skip_options(tokens[idx:])
    if not rest:
        return set()
    name = rest[0].rsplit("/", 1)[-1]
    if not name:
        return set()
    names = {name}
    tail = rest[1:]
    if depth >= 4:
        return names
    if name in WRAPPERS_NEXT:
        inner = _skip_options([t for t in tail if not ASSIGN_RE.match(t)])
        if inner:
            names |= _names(inner, depth + 1)
    elif name in WRAPPERS_SUB:
        for k, t in enumerate(tail):
            if t in WRAPPERS_SUB[name]:
                inner = _skip_options(tail[k + 1:])
                if inner:
                    names |= _names(inner, depth + 1)
                break
    return names


def classify(command: str) -> set[str]:
    """Классификатор `executable-position` §2 — одна команда даёт МНОЖЕСТВО имён (пункт 6).

    Цена ошибки измерена: над 525 вызовами Bash координатора вопрос «сколько раз звали
    `pytest` ∪ `check.sh`» даёт 0 / 16 / 53 / 131 по правилам «первое слово / голова сегмента /
    исполняемая позиция / подстрока» (§1.2). Здесь реализована ТРЕТЬЯ строка."""
    names: set[str] = set()
    for seg in _segments(command):
        names |= _names(seg)
    return names


def read_actor(path: pathlib.Path) -> tuple[dict[str, Call], list[tuple[float, str, int]]]:
    """Обращения актора по уникальным `message.id` и его результаты инструментов.

    Строки одного id идут НЕ подряд и несут ПОБАЙТОВО одинаковый `usage` — берётся максимум по
    каждому полю, а не сумма: сумма и есть та ошибка, ради которой объявлена единица счёта."""
    calls: dict[str, Call] = {}
    results: list[tuple[float, str, int]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        msg = rec.get("message") or {}
        content = msg.get("content") if isinstance(msg.get("content"), list) else []
        stamp = _ts(rec.get("timestamp"))
        if rec.get("type") == "assistant" and msg.get("id"):
            usage = msg.get("usage") or {}
            call = calls.get(msg["id"])
            if call is None:
                call = calls[msg["id"]] = Call(cid=msg["id"], ts=stamp)
            call.ts = min(call.ts, stamp) if call.ts else stamp
            call.read = max(call.read, int(usage.get("cache_read_input_tokens") or 0))
            call.write = max(call.write, int(usage.get("cache_creation_input_tokens") or 0))
            call.gen = max(call.gen, int(usage.get("output_tokens") or 0))
            for blk in content:
                if isinstance(blk, dict) and blk.get("type") == "tool_use":
                    call.tools.append((blk.get("name", ""), blk.get("input") or {},
                                       blk.get("id", "")))
            continue
        for blk in content:
            if isinstance(blk, dict) and blk.get("type") == "tool_result":
                body = blk.get("content")
                size = len(body) if isinstance(body, str) else len(json.dumps(body,
                                                                              ensure_ascii=False))
                results.append((stamp, blk.get("tool_use_id", ""), size))
    return calls, results


def head_of(tool: tuple) -> str:
    """Голова вызова — то единственное из транскрипта, что уносится в отчёт (граница §5)."""
    name, inp, _ = tool
    if name == "Bash":
        text = str(inp.get("command", ""))
    else:
        arg = inp.get("file_path") or inp.get("path") or inp.get("pattern") or ""
        text = f"{name} {arg}".strip()
    text = " ".join(text.split())
    return text[:70] + ("…" if len(text) > 70 else "")


def measure(name: str, path: pathlib.Path, pause: int) -> dict:
    """Метрики одного актора. Каждая величина здесь — либо порогуемая (§3), либо печатаемая
    без вердикта (норма спеки «A measured quantity has no threshold»)."""
    calls_by_id, results = read_actor(path)
    calls = sorted(calls_by_id.values(), key=lambda c: (c.ts, c.cid))
    ctx = [c.read + c.write for c in calls]
    cold = [c for i, c in enumerate(calls) if i and c.ts - calls[i - 1].ts > pause]
    tools = [(c.ts, t) for c in calls for t in c.tools]
    by_id = {t[2]: t for _, t in tools}
    # Классы — СПИСОК, параллельный `commands`, а не отображение по отметке времени: у одного
    # обращения несколько вызовов Bash несут ОДНУ отметку, и словарь по ней схлопывал 525
    # вызовов живой сессии до 419 (замер на корпусе c9ba9a29 при сверке с §1.2 спутника).
    commands = [(ts, t) for ts, t in tools if t[0] == "Bash"]
    classes = [classify(str(t[1].get("command", ""))) for _, t in commands]
    searches = [ts for ts, t in tools if t[0] in SEARCH_TOOLS]
    searches += [ts for (ts, _), names in zip(commands, classes) if names & SEARCH_NAMES]
    slice_at = next((ts for (ts, _), names in zip(commands, classes)
                     if any(m in n for n in names for m in SLICE_MARKS)), None)
    written: list[tuple[float, str]] = []
    for ts, t in commands:
        for target in REDIRECT_RE.findall(str(t[1].get("command", ""))):
            if target not in ("/dev/null", "&1", "&2"):
                written.append((ts, target))
    reread = []
    for ts, t in tools:
        touched = [str(t[1].get("file_path", ""))] if t[0] != "Bash" else \
            [tok for seg in _segments(str(t[1].get("command", ""))) for tok in seg]
        for wts, target in written:
            if ts > wts and target in touched:
                reread.append(target)
    ranked = []
    for rts, rid, size in results:
        weight = sum(1 for c in calls if c.ts > rts)
        ranked.append((size * weight, size, weight, head_of(by_id.get(rid, ("", {}, "")))))
    ranked.sort(reverse=True)
    early_ts = calls[EARLY_CALLS - 1].ts if len(calls) >= EARLY_CALLS else float("inf")
    # Бриф опознаётся ИСПОЛНЯЕМОЙ ПОЗИЦИЕЙ (§2) плюс обязательный `--stage`, а не вхождением
    # имени в голову: подстрока засчитала `cat -n scripts/wave-brief.py` — ЧТЕНИЕ ИСХОДНИКА
    # прибора — за бриф и дала 9 397 (§13.3); без `--stage` бриф ВОЛНЫ сравнивался бы с пределом
    # брифа СТАДИИ.
    brief_ids = {t[2] for (_, t), names in zip(commands, classes)
                 if BRIEF_RUNNER in names and "--stage" in str(t[1].get("command", ""))}
    early = [(size, head_of(by_id.get(rid, ("", {}, "")))) for rts, rid, size in results
             if size > EARLY_LIMIT and rts <= early_ts and rid not in brief_ids]
    brief = max([size for _, rid, size in results if rid in brief_ids] or [0])
    return {
        "name": name, "calls": len(calls), "read": sum(c.read for c in calls),
        "write": sum(c.write for c in calls), "gen": sum(c.gen for c in calls),
        "mean": round(sum(ctx) / len(ctx)) if ctx else 0, "peak": max(ctx) if ctx else 0,
        "cold": len(cold), "cold_cost": sum(c.write for c in cold),
        "max_cold_write": max([c.write for c in cold] or [0]),
        "multi": sum(1 for c in calls if len(c.tools) > 1),
        "classes": classes, "searches": searches, "slice_at": slice_at,
        "reread": reread, "ranked": ranked, "early": early, "brief": brief,
        "weighted": sum(w for w, _, _, _ in ranked),
    }


def report(actors: list[dict], sid: str, pause: int) -> list[str]:
    """Отчёт. Профиль печатается первым и всегда — число без правила не есть число (Д1)."""
    subs = len(actors) - 1
    out = [f"цена сессии {sid}", "",
           "counting-rule:", f"  unit: {UNIT}", f"  actorSet: {ACTOR_SET}",
           f"  bashClassifier: {CLASSIFIER}", f"  cold-pause={pause}s",
           f"  прочитано файлов акторов: {len(actors)} (субагентов: {subs})", "", "акторы:"]
    for a in actors:
        out.append(f"  {a['name']}: обращений {a['calls']}, чтение из кэша {a['read']}, "
                   f"запись в кэш {a['write']}, генерация {a['gen']}, "
                   f"средний контекст {a['mean']}, пиковый {a['peak']}")
    cold = sum(a["cold"] for a in actors)
    cold_cost = sum(a["cold_cost"] for a in actors)
    calls = sum(a["calls"] for a in actors)
    multi = sum(a["multi"] for a in actors)
    out += ["", f"холодные обращения (пауза > {pause} с): {cold}, цена {cold_cost}, "
                f"максимальная одиночная запись {max([a['max_cold_write'] for a in actors] or [0])}",
            "", "величины без порога — дерево ими не управляет, число печатается, власти "
                "над ним гейт не берёт:",
            f"  вклад TTL кэша платформы: {cold_cost} токенов записи после паузы, "
            f"превысившей {pause} с",
            f"  доля ходов с двумя и более инструментами: "
            f"{round(100 * multi / calls) if calls else 0} % ({multi} из {calls})"]
    counts: dict[str, int] = {}
    for a in actors:
        for names in a["classes"]:
            for n in names:
                counts[n] = counts.get(n, 0) + 1
    out += ["", f"классификатор {CLASSIFIER} — вызовы по именам:"]
    out += [f"  {n}: {c}" for n, c in sorted(counts.items(), key=lambda x: (-x[1], x[0]))[:12]] \
        or ["  вызовов не было"]
    out += ["", "наблюдаемость механизмов:"]
    for a in actors:
        total = len(a["searches"])
        if a["slice_at"] is None:
            out.append(f"  {a['name']}: срез не получен — доля поисков после среза не "
                       f"определена (поисков всего {total})")
        else:
            after = sum(1 for ts in a["searches"] if ts > a["slice_at"])
            out.append(f"  {a['name']}: поисков после среза {after} из {total} — доля "
                       f"{round(100 * after / total) if total else 0} %")
        out.append(f"  {a['name']}: перечитываний собственного файла-посредника "
                   f"{len(a['reread'])}" + (f" — {', '.join(sorted(set(a['reread'])))}"
                                            if a["reread"] else ""))
    out += ["", "самые дорогие результаты (взвешенная цена = размер x число последующих "
                "обращений):"]
    ranked = sorted(((w, s, k, h, a["name"]) for a in actors for w, s, k, h in a["ranked"]),
                    reverse=True)[:TOP_RESULTS]
    out += [f"  {n} {w} (размер {s} x {k}) — `{h}`" for w, s, k, h, n in ranked] \
        or ["  результатов не было"]
    early = [(a["name"], size, head) for a in actors for size, head in a["early"]]
    out += ["", f"ранние результаты сверх предела {EARLY_LIMIT} символов "
                f"(первые {EARLY_CALLS} обращений актора; бриф — единственное исключение):"]
    out += [f"    {n}: {size} символов — `{head}`" for n, size, head in early] \
        or ["    превысивших предел нет"]
    return out + [""]


def dimensions_of(actors: list[dict]) -> dict[str, tuple[int, str]]:
    """Измеренное и ЕДИНИЦА каждой размерности §3. Единица — часть контракта размерности:
    та же величина, выраженная суммой размеров вместо доли, ограничивает не то (AC-8)."""
    main = actors[0]
    # Счёт вызовов гейтов и прогонов — по КООРДИНАТОРУ, не по всем акторам: переписанная
    # строка §7 спутника называет предметом порога «`pytest` + `check.sh` У КООРДИНАТОРА», и
    # база 23 на волну снята там же. Число, сложенное по пятнадцати акторам, сравнивалось бы
    # с базой, измеренной по одному.
    gate = sum(1 for names in main["classes"] if any(g in names for g in GATE_CLASSES))
    share = round(100 * main["weighted"] / main["read"]) if main["read"] else 0
    return {
        "coordinator-mean-context": (main["mean"], "tokens"),
        "coordinator-peak-context": (main["peak"], "tokens"),
        # Тоже по КООРДИНАТОРУ: база 361783 снята §1.3 спутника на нём, а порог наследован от
        # порога его пикового контекста. Строка §7 про «максимальную одиночную холодную запись
        # РОЛИ» с порогом 70 000 — ОТДЕЛЬНАЯ размерность, и в блоке §3 её нет; максимум по
        # ролям здесь не подмешивается, иначе он молча сравнивался бы с чужим порогом.
        "max-single-cold-write": (main["max_cold_write"], "tokens"),
        "test-and-gate-invocations-per-wave": (gate, "invocations"),
        "stage-brief-bytes": (max(a["brief"] for a in actors), "bytes"),
        "coordinator-tool-result-weighted-share": (share, "share-of-cache-reads"),
    }


def _kv(body: str) -> tuple[str, str, str]:
    if ":" not in body:
        raise BudgetError(f"строка `{body}` не пара «ключ: значение»")
    key, _, rest = body.partition(":")
    rest, comment = rest.strip(), ""
    m = re.search(r"(?:^|\s)#(.*)$", rest)
    if m:
        comment, rest = m.group(1).strip(), rest[:m.start()].strip()
    return key.strip(), rest, comment


def parse_budget(raw: str) -> dict | None:
    """Разбор ключа `sessionCostBudget` СВОИМИ РУКАМИ, а не библиотекой YAML, по одной
    причине: `base: null` законен ТОЛЬКО с комментарием-провенансом (§12 п. 8), а любой
    разборщик YAML комментарий выбрасывает — и «базы нет» стало бы неотличимо от «база
    объявлена»."""
    m = re.search(r"^sessionCostBudget:[^\n]*\n", raw, re.M)
    if not m:
        return None
    cfg: dict = {"comparisonBase": {}, "countingRule": {}, "dimensions": []}
    section, item = None, None
    for line in raw[m.end():].splitlines():
        if line.strip() and not line.startswith((" ", "\t")):
            break
        body = line.strip()
        if not body or body.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        if indent <= 2:
            if body.endswith(":") and not body.startswith("- "):
                section = body[:-1]
                if section not in cfg:
                    raise BudgetError(f"неизвестный подключ `{section}` — форма §3 спутника "
                                      "ADR-102: comparisonBase / countingRule / dimensions")
                item = None
                continue
            raise BudgetError(f"ожидалось отображение из трёх подключей, прочитано `{body}`")
        if section is None:
            raise BudgetError(f"строка `{body}` стоит вне подключа")
        if section == "dimensions":
            if body.startswith("- "):
                item = {"__c__": {}}
                cfg["dimensions"].append(item)
                body = body[2:]
            if item is None:
                raise BudgetError(f"поле `{body}` вне размерности")
            key, value, comment = _kv(body)
            item[key] = value
            item["__c__"][key] = comment
        else:
            key, value, _ = _kv(body)
            cfg[section][key] = value
    return cfg


def check_budget(cfg: dict, measured: dict[str, tuple[int, str]], pause: int) -> list[str]:
    """Семь исходов §3 таблицей. Отказ конфигурации называет НЕДОСТАЮЩЕЕ ПОЛЕ — иначе он
    невоспроизводим из собственного вывода."""
    for field in ("session", "measuredAt", "scope"):
        if not cfg["comparisonBase"].get(field):
            raise BudgetError(
                f"размерности объявлены без базы сравнения: в `comparisonBase` нет поля "
                f"`{field}`. Число цены сессии имеет смысл только против другой сессии, "
                f"измеренной так же (AC-17, ADR-086 Д2).")
    profile = {"unit": UNIT, "actorSet": ACTOR_SET, "bashClassifier": CLASSIFIER,
               "coldPauseSeconds": str(pause)}
    theirs = cfg["countingRule"]
    if any(theirs.get(k) != v for k, v in profile.items()):
        raise BudgetError(
            "ОТКАЗ СРАВНЕНИЯ: профиль правила счёта конфигурации не совпадает с профилем "
            "прибора — сравнивать нечего (ADR-102 Д1, спутник §3, строка 4 таблицы "
            "исходов).\n"
            "  прибор:       " + " ".join(f"{k}={v}" for k, v in profile.items()) + "\n"
            "  конфигурация: " + " ".join(f"{k}={theirs.get(k, '<нет>')}" for k in profile))
    lines, failed = [], False
    for dim in cfg["dimensions"]:
        name = dim.get("name", "")
        if name not in measured:
            raise BudgetError(f"размерность `{name}` прибором не измеряется — порог без "
                              f"измерения не проверяем")
        value, unit = measured[name]
        if dim.get("unit") != unit:
            raise BudgetError(
                f"размерность `{name}` выражена единицей `{dim.get('unit')}`, а измеряется в "
                f"`{unit}`: цена результата есть размер, умноженный на число последующих "
                f"обращений, поэтому сумма размеров ограничивает не ту величину (AC-8).")
        if "number" not in dim:
            raise BudgetError(f"размерность `{name}` не несёт поля `number`")
        if "base" not in dim:
            raise BudgetError(f"размерность `{name}` не несёт поля `base` — база сравнения "
                              f"обязательна (§3, строка 3 таблицы исходов)")
        base = dim["base"]
        if base in ("null", "~", ""):
            if not dim["__c__"].get("base"):
                raise BudgetError(
                    f"размерность `{name}`: `base: null` допускается ТОЛЬКО с комментарием-"
                    f"провенансом, называющим, почему числа базы нет (спутник §3). "
                    f"Правдоподобное число вместо null запрещено.")
            base = "не измерена"
        try:
            number = int(dim["number"])
        except ValueError:
            raise BudgetError(f"размерность `{name}`: `number` не число") from None
        bad = value > number
        failed = failed or bad
        lines.append(f"  {'\u2717' if bad else '\u2713'} {name}: измерено {value} / порог {number} / "
                     f"база {base}" + (" — превышение" if bad else ""))
    lines.append("  бюджет: превышения есть" if failed else "  бюджет: превышений нет")
    if failed:
        lines.append("__FAILED__")
    return lines


def resolve(raw: str) -> tuple[str, pathlib.Path]:
    if raw.endswith(".jsonl") or "/" in raw:
        path = pathlib.Path(raw).expanduser()
        return path.stem, path
    base = os.environ.get("CLAUDE_PROJECTS_DIR")
    root = pathlib.Path(base).expanduser() if base else (
        pathlib.Path.home() / ".claude" / "projects" /
        str(pathlib.Path.cwd()).replace("/", "-"))
    return raw, root / f"{raw}.jsonl"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("session_arg", nargs="?", metavar="session",
                    help="идентификатор сессии либо путь к файлу транскрипта")
    ap.add_argument("--session", dest="session_flag", help="то же самое флагом")
    ap.add_argument("--cold-pause", type=int, default=COLD_PAUSE,
                    help=f"длина паузы, выше которой обращение холодное (умолчание {COLD_PAUSE})")
    args = ap.parse_args(argv)
    raw = args.session_arg or args.session_flag or os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not raw:
        print("ОТКАЗ: сессия не названа. Ступени разрешения (§1.4 спутника ADR-102): аргумент "
              "`<session-id | путь>` либо `--session`, затем переменная окружения "
              "$CLAUDE_CODE_SESSION_ID. Обе пусты. Выбора «самый свежий файл по mtime» у "
              "прибора нет: это необъявленное правило счёта.", file=sys.stderr)
        return 1
    sid, path = resolve(raw)
    cfg = None
    try:
        if GATES.is_file():
            cfg = parse_budget(GATES.read_text(encoding="utf-8"))
    except BudgetError as exc:
        print(f"ОШИБКА КОНФИГУРАЦИИ {GATES}: {exc}", file=sys.stderr)
        return 1
    if not path.is_file():
        print(f"{NOT_MEASURED} session={sid} looked-in={path.parent} — транскрипт не найден")
        print("Это состояние прогона, а не вердикт и не поломка инструмента (ADR-102 Д5, "
              "ADR-007 Д1): записи в дереве оно не заводит и порогов не касается.")
        return 0
    actors = [measure("coordinator", path, args.cold_pause)]
    sub = path.parent / path.stem / "subagents"
    if sub.is_dir():
        actors += [measure(f.stem, f, args.cold_pause) for f in sorted(sub.glob("*.jsonl"))]
    lines = report(actors, sid, args.cold_pause)
    rc = 0
    if cfg is None:
        lines.append("бюджет цены сессии не объявлен: ключа `sessionCostBudget` в "
                     f"{GATES.name} нет — тихий проход (ADR-031 Д3), отчёт выше остаётся "
                     "измерением.")
    else:
        try:
            verdict = check_budget(cfg, dimensions_of(actors), args.cold_pause)
        except BudgetError as exc:
            print("\n".join(lines))
            print(f"ОШИБКА КОНФИГУРАЦИИ {GATES}: {exc}", file=sys.stderr)
            return 1
        base = cfg["comparisonBase"]
        lines.append(f"бюджет цены сессии (база сравнения: session={base['session']}, "
                     f"measuredAt={base['measuredAt']}, охват {base['scope']}):")
        if "__FAILED__" in verdict:
            verdict.remove("__FAILED__")
            rc = 3      # ИЗМЕРИЛ и не сошлось — отдельный код от «не смог» (§13.2)
        lines += verdict
    print("\n".join(lines))
    return rc


if __name__ == "__main__":
    sys.exit(main())
