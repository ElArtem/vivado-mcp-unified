# vivado-mcp-unified

Единый MCP-сервер для AMD/Xilinx Vivado. Объединяет сильные стороны четырёх
открытых Vivado-MCP (см. `../plan.md`): транспорт через TCL-плагин внутри
Vivado, менеджер сессий с тремя режимами подключения, инструменты с фокусом
на структурированных ответах для LLM.

## Архитектура

```
LLM (stdio MCP)
   │
Python MCP server (FastMCP)
   ├── SessionManager ── attach / spawn-gui / spawn-headless
   │        │ TCP, NDJSON (localhost)
   │        ▼
   │   TCL-плагин внутри Vivado (модульный, hot-reload, push-события)
   └── Offline-слой (планируется): парсеры отчётов без Vivado
```

Режимы подключения:

| Режим | Что происходит |
|---|---|
| `attach` | Подключение к уже запущенному Vivado (плагин автозагружается через `Vivado_init.tcl` после `vivado-mcp-unified install`) |
| `gui` | MCP сам запускает `vivado -mode gui` — видно, что делает агент |
| `headless` | `vivado -mode batch` + keepalive — полностью автоматический режим |

## Установка

```bash
uv venv && uv pip install -e .
# для attach-режима (один раз):
vivado-mcp-unified install
# диагностика окружения:
vivado-mcp-unified doctor
```

Конфиг MCP-клиента (Cursor / Claude Code):

Linux / macOS:

```json
{
  "mcpServers": {
    "vivado": {
      "command": "/path/to/vivado-mcp-unified/.venv/bin/vivado-mcp-unified",
      "args": ["serve"]
    }
  }
}
```

Windows (после `uv venv` / `python -m venv .venv`):

```json
{
  "mcpServers": {
    "vivado": {
      "command": "C:\\path\\to\\vivado-mcp-unified\\.venv\\Scripts\\vivado-mcp-unified.exe",
      "args": ["serve"]
    }
  }
}
```

На Windows USB-UART виден как `COMx` (драйвер CH340 / CP210x / FTDI VCP). Правила udev не нужны. `connect_hw` без кабеля закономерно возвращает `NO_HW_TARGET` — для проверки MCP, синтеза и xsim плата не требуется.

## Инструменты (этапы 1–5)

**Сессии и инфраструктура**: `start_session`, `stop_session`, `list_sessions`,
`session_status`, `list_vivado_installs`, `get_recent_events`,
`run_tcl` (escape hatch), `reload_plugin`, `get_version` (сверяет CRC32
bundled / installed / загруженного в Vivado плагина — показывает, нужен ли
`install` или перезапуск Vivado).

**Проект**: `open_project`, `create_project`, `close_project`,
`get_project_info`, `add_sources`, `add_constraints`, `set_top`,
`write_checkpoint`, `open_checkpoint`, `write_xdc`.

**Flow / runs** (асинхронная модель: запуск возвращается сразу, статус —
опросом): `run_synthesis`, `run_implementation`, `generate_bitstream`,
`get_run_status`, `wait_on_run`, `reset_run`, `list_strategies`,
`set_run_strategy`, `get_run_stats`.

**Отчёты**: `get_timing_summary`, `get_timing_paths`, `get_utilization`,
`get_messages`; большие отчёты пишутся в файл (`~/.vivado-mcp-unified/reports/`)
и читаются постранично через `read_report_section`: `get_drc`,
`get_power_report`, `get_cdc_report`, `get_methodology_violations`,
`get_io_report`, `get_fanout_report`.

**Netlist**: `get_cells`, `get_nets`, `get_ports`, `get_clocks`,
`get_design_hierarchy` — с пагинацией через `pattern`/`limit`.

**Симуляция (xsim)**: `launch_simulation` (behavioral / post-synth /
post-impl), `run_simulation` (время или `all`; возвращает хвост
`simulate.log` с выводом `$display`), `step_simulation`,
`restart_simulation`, `close_simulation`, `get_simulation_time`,
`get_signal_value`, `get_signal_values`, `add_signals_to_wave`,
`get_simulation_objects`, `get_scopes`, `set_simulation_top`,
`add_breakpoint`, `remove_breakpoints`. Команды xsim синхронные —
продвигайте время ограниченными шагами; `time='all'` только для
testbench с `$finish`.

**Диагностика**: `get_critical_warnings` (классификация ERROR/CW по
message-ID с советами, снапшоты + diff через `compare_with_last`),
`check_bitstream_readiness` (ворота READY/WARN/BLOCK перед прошивкой),
`analyze_timing_failure` (паттерн каждого violating-пути: CDC /
IO_UNREGISTERED / HIGH_FANOUT / LONG_COMBO + конкретный совет),
`get_next_suggestion` (что делать дальше по состоянию проекта),
`get_pre_commit_summary` (метрики для git commit body),
`inspect_ip_params`, `get_ip_status`.

**XDC**: `xdc_lint` (статический анализ <1s: конфликты пинов, пропущенные
IOSTANDARD, clock без периода; -dict и классический синтаксис),
`xdc_auto_fix` (dry-run по умолчанию, .bak при записи),
`verify_io_placement` (XDC vs report_io, GT-несовпадения = CRITICAL).

**Офлайн (без Vivado)**: `parse_xpr`, `parse_bit_header` (part/дата/SHA256),
`parse_ltx` (ILA-пробы), `parse_report_file` (timing/utilization/io из
сохранённого отчёта), `compare_xci` (diff конфигураций IP),
`verilog_compile_check` (iverilog/verilator за секунды вместо синтеза).

Офлайн-слой (`analysis/`, 18 модулей) портирован из
[mapleleavessssssss/vivado-mcp](https://github.com/mapleleavessssssss) (MIT).

**Constraints** (действуют на открытый in-memory дизайн; сохранение —
`write_xdc` + повторный прогон flow): `create_clock`,
`create_generated_clock`, `set_input_delay`, `set_output_delay`,
`set_false_path`, `set_multicycle_path`, `set_clock_groups`,
`report_exceptions`. В `from_`/`to`/`through` передаются простые
имена/паттерны (`clk_a`, `sync0_reg*`) — Vivado сам резолвит их в объекты,
обёртки `[get_clocks ...]` не нужны и не работают.

**Hardware / JTAG** (нужен hw_server; обычно `localhost:3121`):
`connect_hw`, `disconnect_hw`, `get_hw_info` (устройства + ILA/VIO +
JTAG-to-AXI мастера), `program_device` (.bit + опционально .ltx),
`list_hw_probes`, `arm_ila` (опционально с триггером по одной пробе),
`wait_ila`, `read_ila_data` (CSV/VCD), `get_vio`, `set_vio`,
`axi_read`, `axi_write`.

**Hardware / UART** (отдельный USB-UART кабель, `pyserial`; не требует
`hw_server`/JTAG и не требует `start_session`): `list_serial_ports`,
`uart_open`/`uart_close` (именованные подключения с «текущим» по умолчанию —
как Vivado-сессии), `uart_write`/`uart_read` (`encoding`: `text`/`hex`),
`uart_send_and_expect` (запись + чтение до совпадения подстроки или таймаута
— один вызов для типового запрос-ответ сценария, например AT-команды или
echo-петля).

Дальше по плану: полировка (ревизия description, агентский сценарий,
README eng, CI).

## Переменные окружения

| Переменная | Default | Описание |
|---|---|---|
| `VMCPU_HOST` | `127.0.0.1` | Хост TCP-подключения к плагину |
| `VMCPU_BASE_PORT` | `7654` | Первый порт пула |
| `VMCPU_PORT_POOL_SIZE` | `10` | Размер пула портов (probe/spawn) |
| `VMCPU_VIVADO` | — | Явный путь к `vivado` (минуя discovery) |
| `VMCPU_HOME` | `~/.vivado-mcp-unified` | Каталог состояния (плагин, логи сессий) |
| `VMCPU_LOGLEVEL` | `INFO` | Уровень логов Python-стороны |
| `VMCPU_UART_BAUD` | `115200` | Дефолтный baudrate для `uart_open` |
| `VMCPU_UART_TIMEOUT` | `1.0` | Дефолтный таймаут чтения UART, сек |
| `VMCPU_UART_MAX_READ` | `65536` | Максимум байт за один `uart_read`/`uart_send_and_expect` |

## Разработка

```bash
uv pip install -e '.[dev]'
# Linux / macOS:
.venv/bin/python -m pytest
# Windows:
.venv\Scripts\python -m pytest
```

TCL-плагин: `src/vivado_mcp_unified/tcl/` (порт из
[newtonsart/vivado-mcp-server](https://github.com/newtonsart/vivado-mcp-server), MIT).
Транспортный слой (`transport/`) портирован оттуда же.
