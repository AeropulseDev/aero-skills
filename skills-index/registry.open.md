# Реестр открытых навыков

Версия реестра: 2026-12-04 · публичный, коммитится. Только навыки этого репозитория (aero-skills); командные и закрытые сюда не писать — они в закрытом реестре пользователя.

## skills-index — указатель навыков и протокол передач
Доступ: открытый · Исходник: `aero-skills/skills-index` · Версия: 2026-12-03
Что: выбор навыков по облакам слов, границы открытого/закрытого реестров и сверка версий; создание передач — отдельный файл в `docs/`, строка сверху `HANDOFFS.md`, специфичный заголовок и slug, раздельные рабочие потоки, ссылки на доказательства и упорядоченные критерии следующего шага.
Когда: начать задачу, найти или обновить навык/реестр, оформить передачу, задать точную фразу старта, разделить независимые продолжения.
Облако: skills-index, реестр навыков, индекс навыков, передача, handoff, название передачи, заголовок передачи, тема передачи, slug передачи, отдельная передача, отдельный чат, новый чат, начни, критерии готовности, контекст передачи, ссылки на issue, стартовая фраза, HANDOFFS.md.

## loop-watch — наблюдение за GitHub без затрат токенов
Доступ: открытый · Исходник: `aero-skills/loop-watch` · Версия: 2026-11-18
Что: `watch.py run` из планировщика Windows (задача `loop-watch`, каждые 15 мин, ставит `setup.cmd`) опрашивает GitHub по `config.yaml` — issue по номерам и меткам, новые issue, коммиты, PR; новое — в SQLite `watch.db` с дедупликацией по id, одно уведомление на запуск (тост Windows, по желанию Telegram), важность 🔴/🟡 по упоминаниям, `vip` и ключевым словам. Агент без сети и токена читает `unread`/`show`, отмечает `ack`, чинит по `status`.
Когда: «что нового на гите / в issue», «следи за issue», добавить issue, метку или репозиторий, «loop-watch молчит», дочитать пропущенное (`backfill`).
Облако: loop-watch, наблюдатель, следи, слежение, мониторинг, watch, issue, комментарии, новые issue, метка, label, labels, any, attention!, коммиты, PR, pull request, watch.db, sqlite, inbox.md, config.yaml, watch.py, setup.cmd, планировщик Windows, Task Scheduler, GITHUB_TOKEN, токен, тост, уведомление, Telegram, vip, unread, ack, status, backfill, что нового, active_hours, часовой пояс.

## codemap — карта кода проекта
Доступ: открытый · Исходник: `aero-skills/codemap` · Версия: 2026-10-20
Что: `codemap.py` (только stdlib) строит карту Python / GAS / JS / HTML по AST и regex: файлы → классы, функции, сигнатуры, декораторы; отдельно роуты FastAPI/aiohttp (с префиксом и Depends), хендлеры aiogram 3 с фильтрами, FSM; вывод Markdown по правилам manuals (`<СЕРВИС>_FUNCTION_MAP.md`) и JSON; `codemap.py diff a.json b.json` — что добавлено, удалено, изменено между двумя версиями проекта; описания файлов — sidecar `codemap.files.md` в проекте.
Когда: карта функций/роутов сервиса, регенерация FUNCTION_MAP, «что нового в чужой версии бота/проекта», быстро разобраться в незнакомом коде без чтения файлов целиком.
Облако: codemap, карта кода, карта функций, function map, FUNCTION_MAP, genmap, структура проекта, роуты, эндпоинты, хендлеры, handlers, aiogram, FastAPI, aiohttp, FSM, StatesGroup, Depends, APIRouter, GAS, Apps Script, google.script.run, AST, diff карт, что изменилось, сравнить версии, добавлено удалено изменено, codemap.files.md, sidecar, --json, --overview, --nested, --depth, build_index.

## git-repo-context-economy — экономия контекста при работе с GitHub
Доступ: открытый · Исходник: `aero-skills/git-repo-context-economy` · Версия: 2026-11-05
Что: правила чтения issues/PR/комментариев через gh, git, GitHub API без раздувания контекста: фильтры в запросе, сабагенты для сквозных проходов, батчинг, сводки решений в project docs, учёт того, где выполняется команда (device_bash).
Когда: разбор issues, PR, ревью, комментариев, состояния репозитория, массовые запросы к GitHub API.
Облако: issues, issue, PR, pull request, пулреквест, ревью, review, комментарии, gh, GitHub API, REST, search API, label, milestone, state, since, per_page, пагинация, фильтр, сабагент, subagent, батч, параллельные запросы, decisions log, сводка, project docs, project_write, контекст, токены, экономия, git fetch, device_bash, где выполняется команда.

## brain-aero — локальный поиск по текстам проекта
Доступ: открытый · Исходник: `aero-skills/brain-aero` · Версия: 2026-12-04
Что: локальная SQLite-база по мануалам, передачам, карте, workflow и базе знаний; FTS5/BM25 и опциональный semantic rerank через FastEmbed-векторы; у manual/handoff в гибрид входит только ближайший смысловой фрагмент; настраиваемые read-only источники issue/TODO; brief, eval, связи с правилами/ресурсами карты. Векторизация локальная, закрытые тексты и конфиги остаются на компьютере.
Когда: найти раздел по перефразированному вопросу, собрать свежую сводку по теме, оценить поиск, показать правила и источники по узлу карты.
Облако: brain-aero, brain, через brain, спроси brain, узнай, найди, где описано, как работает, что это, brain.py, локальный индекс, SQLite, FTS5, BM25, FastEmbed, embeddings, эмбеддинги, semantic search, поиск по смыслу, поиск по мануалам, поиск по передачам, brain.db, brain.config.json, eval.txt, q rules, issue, TODO, brief, node, check, brain падает, база brain не пересобрана, local embeddings need FastEmbed, ModuleNotFoundError: fastembed.

## project-review — доказательная проверка статуса проекта
Доступ: открытый · Исходник: `aero-skills/project-review` · Версия: 2026-12-01
Что: stdlib Python-прототип для ограниченного read-only обзора handoff, GitHub issue snapshots и локальных источников: явные неизвестные/частичные результаты, provenance и статусная матрица. Лексический сигнал `done/complete/готов` — только эвристическая подсказка; `Budget` — синтетическая телеметрия, не счётчик DSH/API и не полный ограничитель вызовов. Не является DSH Tool или плагином.
Когда: сверить статус и свежесть handoff с выбранным issue/источниками, проверить blockers и неполные данные; прогнать офлайн-тесты проекта.
Облако: project-review, обзор проекта, проверка проекта, статус проекта, project status, progress review, handoff review, handoff-status, статусная матрица, blockers, stale claim, частичный обзор, partial review, неизвестный статус, evidence, доказательства, source of truth, provenance, свежесть источника, issue snapshot, комментарии GitHub.
