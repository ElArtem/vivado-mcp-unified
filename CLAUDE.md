# vivado-mcp-unified — контекст проекта

Единый MCP-сервер для AMD/Xilinx Vivado: набор инструментов, объединяющих
сильные стороны четырёх открытых Vivado-MCP (план и обоснование —
`../plan.md`).
Разработка ведётся поэтапно (этапы 0–5 завершены, этап 6 «полировка» — в
работе); отчёты пользователю — на русском, код/комментарии/описания тулов —
на английском.

## Архитектура

```
LLM (stdio MCP)
   │
Python MCP server (FastMCP)  — src/vivado_mcp_unified/
   ├── SessionManager: attach / spawn-gui / spawn-headless
   │        │ NDJSON over TCP (localhost, пул портов 7654..7663)
   │        ▼
   │   TCL-плагин ВНУТРИ Vivado — src/vivado_mcp_unified/tcl/
   │   (модульный: server/ + handlers/*.tcl, hot-reload, push-события)
   ├── SerialManager: именованные UART-подключения (pyserial), НЕЗАВИСИМО
   │        от SessionManager/Vivado — src/vivado_mcp_unified/serial/
   └── Offline-слой analysis/ — парсеры отчётов/логов БЕЗ Vivado
```

Ключевые решения:
- **Сервер живёт на той же машине, что и Vivado** → большие логи
  (`runme.log`, `*.sim/*/xsim/*.log`) читаются Python-ом напрямую с диска,
  без TCL-обходов.
- **Асинхронная модель runs**: run_synthesis/run_implementation/
  generate_bitstream запускают и сразу возвращаются; статус — `get_run_status`
  / `wait_on_run` (Python-side polling, диспетчер Vivado свободен).
- **Бюджет контекста**: ответы ≤10KB; большие отчёты — в файл
  (`~/.vivado-mcp-unified/reports/<session>/`) + `read_report_section`
  (line-range/regex). Envelope всех тулов: `{ok, data, hint}`.
- **Fingerprint плагина**: chained CRC32 всех `*.tcl` (глубина ≤2), считается
  одинаково в TCL (`::vmcp::server::fingerprint`) и Python
  (`config.tcl_fingerprint`); `get_version` сравнивает bundled / installed
  (`~/.vivado-mcp-unified/tcl`) / loaded-in-Vivado и подсказывает
  install / reload_plugin / перезапуск.

## Структура

| Путь | Что там |
|---|---|
| `src/vivado_mcp_unified/server.py` | Сборка FastMCP, регистрация всех групп тулов, INSTRUCTIONS |
| `src/vivado_mcp_unified/config.py` | env (префикс `VMCPU_`), таймауты команд, fingerprint |
| `src/vivado_mcp_unified/session/` | SessionManager, spawn/attach, installer (`Vivado_init.tcl`) |
| `src/vivado_mcp_unified/serial/` | SerialManager: именованные UART-подключения (pyserial), независимо от Vivado |
| `src/vivado_mcp_unified/transport/` | NDJSON TCP-клиент (порт из vivado-mcp-server, MIT) |
| `src/vivado_mcp_unified/tools/` | Python-обёртки: session, project, flow, report, netlist, sim, diag, xdc, offline, constraint, hardware, uart |
| `src/vivado_mcp_unified/analysis/` | 18 offline-модулей (порт mapleleaves, MIT): парсеры xpr/bit/ltx/xci/отчётов, warning-классификация, xdc lint/fix, suggestion engine, плюс filesystem copy/move/rename проектов и DCP list/clean |
| `src/vivado_mcp_unified/tcl/` | TCL-плагин: `vivado_server.tcl` (bootstrap), `server/` (core/dispatcher/protocol), `handlers/*.tcl`, `lib/json.tcl` |
| `tests/` | 461 pytest (390 — портированные донорские parser-тесты в `tests/analysis/` + fixtures) |
| `tests/07_PWM/` | Заведомо рабочий проект пользователя под плату A7-LITE (эталон настроек: part `xc7a100tfgg484-2`) |
| `tests/FUTURE_PROJECT_13_FIFO_ILA_XSIM/` | Тестовый дизайн «глава 13»: async FIFO 100/200 МГц + 2 ILA + self-check TB (полигон для live-тестов; `proj/` и captures в .gitignore) |

## Команды разработки

```bash
.venv/bin/python -m pytest -q          # все тесты
.venv/bin/ruff check src tests         # линт
.venv/bin/vivado-mcp-unified install   # переустановить плагин (после правок tcl/)
.venv/bin/vivado-mcp-unified doctor    # диагностика окружения
```

Сервер зарегистрирован в Claude Code user-scope как `vivado-mcp-unified`
(stdio, `.venv/bin/vivado-mcp-unified serve`) — в свежих сессиях тулы
доступны напрямую как `mcp__vivado-mcp-unified__*`.

## Железные правила проекта

1. **Каждый новый тул проверяется живьём** на реальном Vivado (2025.2,
   `/home/ortem/AMD/2025.2/Vivado/bin/vivado`) — юнит-тесты ловят не всё:
   4 донорских бага найдены ТОЛЬКО живыми прогонами (см. TESTS.md).
2. После правки `tcl/` — обязательно `vivado-mcp-unified install`; в живой
   сессии хендлеры можно перегрузить `reload_plugin` без перезапуска Vivado
   (bootstrap/протокол — только перезапуск).
3. attach-режим никогда не убивает Vivado пользователя; spawn-процессы —
   дети сервера, зачищаются при shutdown.
4. Описания тулов пишутся «для LLM без контекста»: что делает, когда звать,
   какие следующие шаги; ответы дополняются `hint`.
5. Новые тулы схлопывать, когда действие естественно одно (пример:
   list_hw_axis → get_hw_info, set_ila_trigger → arm_ila, copy/move/rename →
   manage_project_files, write/open checkpoint + DCP hygiene →
   manage_checkpoints). Жёсткого лимита на число тулов нет.

## Известные грабли (проверено живьём)

- **Tcl `#` посреди строки — аргумент, а не комментарий** → только `;#`
  (баг xdc_auto_fix донора: Vivado молча ронял set_property, битстрим падал
  по DRC NSTD-1).
- **Проки-хендлеры затеняют одноимённые команды Vivado в своём namespace**
  (`create_clock`, `set_false_path`, xsim `run`/`step`/`restart`) —
  построенные команды всегда `::`-квалифицировать.
- **`add_files`/`get_clocks` принимают СПИСОК** — одиночный путь/паттерн с
  пробелом («Рабочий стол») оборачивать в `[list ...]`; `{*}`-разворачивание
  в get_clocks даёт «Too many positional options».
- **TRIGGER_COMPARE_VALUE**: синтаксис `<op><width>'<radix><value>`
  (`eq1'bR`), не `==BINARY_R`.
- **run_tcl возвращает результат выражения, а не puts** — многокомандные
  скрипты аккумулируют вывод в переменную и заканчиваются `set out`.
- **create_clock -name в пользовательском XDC** поверх автоклока порта,
  на который ссылаются констрейнты clk_wiz → CW Constraints 18-1055
  (клок «completely overrides»); имя опускать.
- **wait_on_run сразу после generate_bitstream** может вернуться на
  устаревшем «route_design Complete!» — ждать «write_bitstream Complete».
- **ILA CSV**: строка 2 — радиксы, данные шин в HEX; Standard FIFO даёт
  1 такт латентности чтения (dout валиден на такт позже rd_en).
- **`wait_on_hw_ila -timeout` — в МИНУТАХ** (не секундах) и **не бросает**
  исключение по таймауту в 2025.x → факт срабатывания определять по
  `STATUS.CORE_STATUS` (`Full` = захват; `Waiting For Trigger`/`Pre-Trigger` =
  таймаут). `SAMPLE_COUNT` ненадёжен: при `trigger_position>0` ядро
  преднакапливает столько сэмплов и без триггера (см. фикс `wait_ila`, сессия 5).
- **`get_hw_vios -of_objects <имя-пробы-строкой>` → пусто** — резолвить через
  объект: `get_hw_vios -of_objects [get_hw_probes $probe]`. Иначе `set_vio`
  молча не коммитит (`commit_hw_vio` пропускается), `get_vio` не рефрешит
  (стейл-значения) — оба исправлены в сессии 5.
- **`set_vio` коммитит VIO-core целиком** (все output-пробы разом), а
  `program_device` НЕ сбрасывает Vivado-свойства `OUTPUT_VALUE` к init
  устройства → установка одной пробы может протолкнуть стейл-значение соседней.
  После перепрошивки задавать нужные output-пробы явно.
- **VIO/soft-reset НЕ заводить в reset PLL/MMCM**, если выход PLL тактирует
  `dbg_hub`: сброс через VIO глушит клок хаба → `Labtools 27-1395 «core clock
  is slow»`, ILA не взводится. Сбрасывать датапас (FIFO `.rst`), не клок.
  Хабу нужен free-running клок. Также hold-нарушения (`THS<0`, напр. стратегия
  `Flow_Quick`) ломают runtime-сброс CDC-логики (FIFO reset-хендшейк застревает)
  — для дизайнов с рантайм-сбросом закрывать hold (стратегия Defaults).
- **xsim 2025.x**: get_objects TYPE = `in_port`/`out_port`/`reg` (старые
  фильтры `signal|port` не матчатся); вывод `$display` — только через хвост
  `simulate.log`.
- В constraint-тулах `from_`/`to`/`through` — простые имена/паттерны;
  значения НЕ проходят Tcl-подстановку, `[get_clocks ...]` не работает.
- **USB-UART без udev-правила недоступен обычному пользователю**: свежий
  `/dev/ttyUSB*` часто `crw------- root root` (нет тега `uaccess`). Фикс —
  udev-правило `TAG+="uaccess"` по VID:PID (см. `/etc/udev/rules.d/
  60-vivado-mcp-uart.rules`), `udevadm control --reload-rules && udevadm
  trigger` — без переподключения кабеля. `uart_open` иначе падает с
  `PermissionError`.
- **`tests/09_UART` echo-петля не держит пакетную запись**: `uart_tx` хранит
  только 1 отложенный байт (`send_pending`, не FIFO) — `uart_write` пачкой
  через pyserial (байты уходят почти мгновенно, передача одного байта на
  38400 бод ~260 мкс) теряет/бьёт байты. Одиночные `uart_write`/
  `uart_send_and_expect` по байту — 1:1, надёжно (проверено живьём).

## Доноры и лицензии

- `newtonsart/vivado-mcp-server` (MIT) — TCL-плагин, транспорт.
- `mapleleavessssssss/vivado-mcp` (MIT) — analysis/, диагностика.
- `coreyhahn/vivado_mcp` (xsim-идеи), `lzw12123/mcp-for-vivado` — референсы.
Атрибуция — в README; советы/классификация переведены на английский.

## Статус и что дальше

Этапы 0–5 ✅ (детали и даты — `../plan.md`). Хронология live-верификации —
`TESTS.md`. Не проверено живьём: `get_vio`/`set_vio`/`axi_read`/`axi_write`
(ядра есть в дизайне главы 13, но чтение/запись пока не вызывались),
GUI-просмотр волн симуляции. UART-группа (`uart_tools.py`, 6 тулов) добавлена
сверх исходного плана — юнит-тесты на `loop://` и живая проверка на реальном
USB-UART кабеле (CH340) пройдены полностью (см. TOOLS_TESTING_PROGRESS.md,
TESTS.md). Этап 6: ревизия description, агентский сценарий, README eng, CI.
