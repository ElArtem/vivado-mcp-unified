# TESTS.md — что проверено живьём

Хроника live-верификации на реальном Vivado 2025.2 (Fedora) и реальном
железе. Принцип проекта: **юнит-тесты (461) обязательны, но каждый тул
дополнительно прогоняется на живом Vivado** — все четыре донорских бага ниже
юнит-тесты доноров не ловили.

Плата: **A7-LITE** (Artix-7, `xc7a100tfgg484-2`), JTAG через FT232H
(`hw_server localhost:3121`). Эталон корректных настроек проекта —
`tests/07_PWM` (рабочий проект пользователя).

## Сводная таблица

| Дата | Что проверялось | Дизайн / железо | Результат |
|---|---|---|---|
| 2026-07-05 | Этап 2: create→synth→impl→bitstream, отчёты | blinky, xc7a35tcpg236-1, headless | ✅ synth 24 s, bitstream 36 s, WNS 7.32 |
| 2026-07-05 | Этап 3: xsim (14 тулов) | tb_blinky, headless | ✅ breakpoint @1995 ns, `run all`→`$finish`, «TB: PASS» |
| 2026-07-05 | Прошивка реального железа через run_tcl | 07_PWM (breath_led), A7-LITE | ✅ WNS 16.08, запрограммирован xc7a100t_0 |
| 2026-07-05 | get_version (3-way CRC bundled/installed/loaded) | headless | ✅ |
| 2026-07-06 | Этап 4: диагностика/XDC/офлайн (24 проверки) | diag_demo (blinky+XDC c ошибками), headless | ✅ полный цикл lint→auto_fix→synth→impl→READY→bitstream→parse_bit_header |
| 2026-07-06 | Этап 5: constraints (36 проверок) | двухклоковый CDC-дизайн, headless | ✅ все 8 тулов + report_exceptions + write_xdc-персист |
| 2026-07-06 | Этап 5: hardware — негативные пути | без платы | ✅ чистые NO_HW_SERVER / INVALID_PARAMS / NO_DESIGN |
| 2026-07-06 | **Полный сценарий «глава 13»** (см. ниже) | FIFO+2×ILA, GUI-режим, A7-LITE | ✅ XSIM PASSED, битстрим READY, ILA-захваты 1..200 |
| 2026-07-08 | UART-группа (6 тулов, pyserial) + живая проверка `connect_hw`/`program_device`/`get_hw_info` | `13_fifo_ila_xsim` (rs232 loopback), GUI-режим, A7-LITE + отдельный CH340 USB-UART кабель | ✅ прошивка удалась, 2×ILA+VIO+JTAG-AXI поднялись; одиночные байты (text и hex) эхо совпадает 1:1; см. раздел ниже |

## Полный сценарий: глава 13 (FIFO + ILA + XSIM), GUI-режим

Тестовый дизайн `tests/FUTURE_PROJECT_13_FIFO_ILA_XSIM/`: async FIFO между
доменами 100 и 200 МГц (clk_wiz PLL от 50 МГц), запись пачек 1..200,
чтение только после накопления полной пачки; по одному ILA на каждый домен.
Всё — через MCP-тулы, Vivado в GUI (видно глазами):

1. `get_version` — сервер/установленный/загруженный плагин совпали (CRC).
2. `create_project` (part как в 07_PWM) → `add_sources` (RTL + TB в sim_1) →
   `add_constraints` → `set_top` ×2.
3. Три IP через `run_tcl`: clk_wiz (PLL 100/200 МГц), fifo_generator
   (Independent Clocks Block RAM, depth 256, data counts, safety circuit,
   Standard read mode), ila (2 пробы 1+8 бит, depth 1024); `generate_target`.
4. `launch_simulation` behavioral → `run_simulation all` →
   **SELF-CHECK PASSED: 1400 words** (7 полных циклов, латентность
   Standard-FIFO учтена в TB).
5. `run_synthesis` → `run_implementation` (WNS 0.618/WHS 0.036) →
   `check_bitstream_readiness` = WARN из-за реального CW
   (Constraints 18-1055: `-name sys_clk` переопределял автоклок IP) →
   фикс XDC → `generate_bitstream reset=true` →
   `get_critical_warnings compare_with_last=true`: diff `resolved: 1` →
   вердикт **READY**.
6. `connect_hw` (нашёл `xc7a100t_0` за Digilent-кабелем) → `program_device`
   (.bit + .ltx) → `get_hw_info`: 2 ILA, 4 пробы → `list_hw_probes` ×2 →
   `arm_ila` (триггер по фронту: `wr_en R` / `rd_en R`, trigger_position 16)
   → `wait_ila` (triggered) → `read_ila_data` CSV ×2.
7. Проверка данных скриптом: write-захват — **3 полных пачки 1..200 + 96
   слов, все корректны**; read-захват — **2 полных пачки 1..200, все
   корректны** (с учётом 1-тактовой латентности чтения).

## UART-инструменты (`uart_tools.py`), живой тест на A7-LITE

Плата подключена одновременно двумя кабелями: JTAG (FT232H, Digilent) и
отдельный USB-UART (CH340, `/dev/ttyUSB1`). Проект `13_fifo_ila_xsim` (тот же,
что в главе 13) уже содержал UART-зеркало (`rs232_rx`→`rs232_tx`, echo-петля
из `tests/09_UART`, 38400 8N1) с прошлой сессии.

1. Права на `/dev/ttyUSB1`: свежий кабель был `crw------- root root` (без тега
   `uaccess`) — обычный пользователь не мог открыть порт. Фикс: udev-правило
   `TAG+="uaccess"` по VID:PID (`60-vivado-mcp-uart.rules`) +
   `udevadm control --reload-rules && udevadm trigger`, без переподключения.
2. Vivado GUI не был запущен на момент теста (закрылся при перезапуске
   Cursor) → `start_session(mode=gui)` → `open_project` → `connect_hw` (нашёл
   `xc7a100t_0` за Digilent-кабелем) → `program_device` (`.bit`+`.ltx` из
   прошлой сессии, т.к. синтез/имплементация были в статусе Out-of-date, но
   сам файл битстрима актуален) → `get_hw_info`: 2×ILA, 1×VIO, 1×AXI-мастер —
   все три Hardware-тула, ранее не проверенные живьём, отработали корректно.
3. `list_serial_ports` нашёл `/dev/ttyUSB1` (CH340) и отдельно `/dev/ttyUSB0`
   (Digilent, занят JTAG) среди прочих `/dev/ttyS*`.
4. `uart_open(port=/dev/ttyUSB1, baudrate=38400)` → `uart_send_and_expect`
   одного байта `'A'` → `matched: true, received: "A"`; то же для hex-байта
   `5A` (`encoding="hex"`) → `received: "5a"`. Оба — 1:1 эхо через RTL-петлю.
5. **Находка (ограничение RTL-дизайна, не баг тула):** пакетная запись
   `uart_write("Hello FPGA")` (10 байт разом через `pyserial`) вернулась
   искажённой (`"Hml!FGA"`, 7 из 10 байт) — `tests/09_UART`'s `uart_tx`
   держит только 1 «отложенный» байт (`send_pending`, не полноценный FIFO);
   на 38400 бод один байт передаётся ~260 мкс, а USB-UART отправляет всю
   строку почти мгновенно — переполнение молча теряет/бьёт байты. Одиночные
   байты и короткие посылки с паузами между `uart_write` идут без искажений.
   Для протоколов поверх этого дизайна нужен либо более медленный
   побайтовый write с задержкой на стороне LLM/скрипта, либо доработка RTL
   (реальный FIFO на передатчике).
6. `uart_close` — успешно.

## Донорские баги, найденные ТОЛЬКО живыми прогонами

| # | Баг | Симптом | Фикс |
|---|---|---|---|
| 1 | `xdc_auto_fix` дописывал ` # comment` в конец строки XDC — в Tcl это аргумент | Vivado молча ронял `set_property IOSTANDARD`, битстрим падал по DRC NSTD-1 | `;#` + NOTE в коде |
| 2 | Проки-хендлеры constraints затеняют одноимённые команды Vivado | `eval $cmd` рекурсил в хендлер: «wrong # args» у всех 7 setter-тулов | `::`-квалификация построенных команд |
| 2а | `get_clocks {*}$g` в set_clock_groups | «Too many positional options» | get_clocks принимает список одним аргументом |
| 3 | `add_constraints`: голый `$path` в `add_files` | Путь с пробелом («Рабочий стол») рвался на два | `[list $path]` |
| 4 | `set_ila_trigger`: TRIGGER_COMPARE_VALUE `==BINARY_R` | «No apostrophe specified in string» | Синтаксис Vivado `<op><width>'<radix><value>` (`eq1'bR`), ширина из пробы |

Плюс исправления против доноров, найденные на этапах 2–4: regex
utilization-парсера под `<0.01`, xsim-глобалы `::run`/`::step`/`::restart`,
фильтры TYPE под xsim 2025.x, лимит .bit-парсера 10MB→512MB (реальный
битстрим k325t ≈11MB), потоковый SHA256.

## Что ещё НЕ проверено живьём

- **VIO** (`get_vio`/`set_vio`) и **JTAG-to-AXI** (`axi_read`/`axi_write`,
  `axi_masters` в get_hw_info) — в тестовых дизайнах нет таких ядер;
  план: добавить VIO + jtag_axi в дизайн главы 13.
- GUI-просмотр волн симуляции (add_wave пишет в WDB — код общий с headless,
  но глазами не смотрели).
- `set_input_delay`/`set_output_delay` на реальном source-synchronous
  интерфейсе (проверены синтаксически на CDC-дизайне).

## Как повторить

```bash
# юнит-тесты + линт
.venv/bin/python -m pytest -q && .venv/bin/ruff check src tests

# живой сценарий главы 13 — через MCP-тулы из Claude Code
# (сервер vivado-mcp-unified зарегистрирован user-scope), см. шаги выше.
# Датасеты-фикстуры офлайн-парсеров: tests/fixtures/
```
