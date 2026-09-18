#!/usr/bin/env bash
# role-postflight.sh [файл-теста…] — самопроверка роли ОДНИМ вызовом, сводкой, а не тремя выводами.
#
# ЗАЧЕМ (план волны NA-EPIC-52 Т4). Последний шаг роли — три прогона подряд (`check.sh --fast`,
# `validate-content`, точечные тесты), и каждый возвращал в контекст полный вывод; замер §1.2
# спутника ADR-102: 53 вызова `pytest`/`check.sh` за 2,3 волны по правилу исполняемой позиции.
# Здесь шаги идут ЗА ОДИН вызов, а вывод каждого уходит в файл через `run-quiet.sh`.
#
# ПОЧЕМУ ШАГИ НЕ ОБРЫВАЮТСЯ НА ПЕРВОМ КРАСНОМ. Роль, узнавшая только о первом падении, идёт
# гонять остальное руками — то есть возвращает в контекст ровно то, что вынесено. Поэтому
# исполняются ВСЕ шаги, а сводка называет исход каждого поимённо.
#
# ПРОГОН ТЕСТОВ НАЗЫВАЕТ ФАЙЛЫ. Аргументов нет — шаг тестов не исполняется вовсе и это
# сказано: сбор по каталогу внутри роли запрещён ресурсной дисциплиной (ADR-102 Д3, §8.6
# спутника), и обёртка не имеет права его обойти.
#
# Usage: bash scripts/role-postflight.sh [tests/test_x.py tests/test_y.py::test_z …]
set -u

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO" || exit 2
QUIET="$REPO/scripts/run-quiet.sh"
[ -f "$QUIET" ] || { echo "ОШИБКА: нет $QUIET — сводке не через что идти" >&2; exit 2; }
# 17 строк на шаг: три шага плюс заголовок и вердикт укладываются в 56 строк — предел сводки
# постфлайта в контексте роли (план Т2 «≤ 20 строк» на носитель, три носителя плюс рамка).
export NAUTA_QUIET_MAX_LINES="${NAUTA_QUIET_MAX_LINES:-17}"

printf '===== ПОСТФЛАЙТ РОЛИ (%s) =====\n' "$REPO"

printf '[1/3] check.sh --fast\n'
bash "$QUIET" bash "$REPO/scripts/check.sh" --fast
rc_check=$?

printf '[2/3] validate-content.py\n'
bash "$QUIET" uv run "$REPO/scripts/validate-content.py"
rc_content=$?

if [ "$#" -eq 0 ]; then
  printf '[3/3] тесты НЕ названы — шаг не исполнен (сбор по каталогу внутри роли запрещён)\n'
  rc_tests=0
else
  printf '[3/3] pytest %s\n' "$*"
  bash "$QUIET" uv run --with pytest pytest "$@" -q
  rc_tests=$?
fi

rc=0
for r in "$rc_check" "$rc_content" "$rc_tests"; do [ "$r" -ne 0 ] && rc=1; done
printf 'постфлайт: rc=%s — check.sh=%s validate-content=%s pytest=%s\n' \
  "$rc" "$rc_check" "$rc_content" "$rc_tests"
exit "$rc"
