# TOOLS_TESTING_PROGRESS — live-верификация MCP-тулов

Чеклист для пошаговой проверки всех инструментов `vivado-mcp-unified` на
живом Vivado. Группы соответствуют модулям в `src/vivado_mcp_unified/tools/`.

Число тулов не фиксировано: схлопываем, когда действие естественно одно.

Легенда:
- `[x]` — проверен, OK
- `[!]` — проверен, есть проблема / ограничение (см. «Заметки»)
- `[ ]` — не проверен

**Сводка (2026-07-08, сессия 6, Vivado 2025.2): 100 OK. Живьём перепроверены
3 улучшенных тула (`wait_on_run`, `create_clock`, `uart_write`/`uart_send_and_expect`
с `paced`). Пакетная запись UART закрыта параметром `paced=true` (см. сессию 6).**

**Сессия 5 (2026-07-08): проверены оставшиеся 9 hardware-тулов живьём на плате
(ILA-захват, VIO, AXI, disconnect). Найдены и исправлены 3 бага (`set_vio`,
`get_vio`, `wait_ila`) + поправлен тест-дизайн (см. заметку сессии 5).**

**Сессия 6 (2026-07-08): закрыты грабли из аудита CLAUDE.md — доработаны тулы
по пунктам N7/N6/N16 (+ усилены docstring'и constraint-тулов по N14). Живая
проверка на плате A7-LITE, проект `tests/13_FIFO_ILA_UART_XSIM` (headless-спавн,
JTAG `/dev/ttyUSB0` Digilent, UART `/dev/ttyUSB1` CH340 38400). См. заметку
сессии 6.**

Проект: `tests/13_FIFO_ILA_UART_XSIM/proj/13_fifo_ila_xsim.xpr` (`xc7a100tfgg484-2`).
С сессии 3 в топ `fifo_test` добавлено UART-зеркало (loopback из гл. 9): топ теперь
имеет 4 внешних порта — `clk`, `rst_n`, `rs232_rx` (in), `rs232_tx` (**out**).

### Заметки по сессиям

**2026-08-23 (сессия 7, Windows, Vivado 2025.2):**
- Схлопнуты `write_checkpoint`/`open_checkpoint` в `manage_checkpoints`
  (list/clean offline; write/open/open_run/close/current с сессией).
  `manage_project_files` — copy/move/rename без delete.
- **Грабля `current_design`:** в 2025.2 без открытого design команда
  возвращает пустую строку, а не ошибку. Хендлеры `current_design` /
  `close_design` / `write_checkpoint` / `open_run` трактуют `""` как «нет design».
- Filesystem live на копиях `C:\AMDDesignTools\Projects` (оригиналы не трогали;
  scratch `_mcp_scratch`): copy `01_LED` сохранил `.runs` и `.bit`; rename
  сиблингов ок; `09_UART` incremental DCP — `breath_led.dcp` (чужой PWM) **есть
  на диске**, list не считает missing; clean incremental снимает ref и файл.
- Plugin handlers live: `open_run synth_1` → `write_checkpoint` (158 KB dcp) →
  `current_design` → `close_design`. После copy+rename `led_renamed.xpr`
  runs остались Complete.
- Жёсткий бюджет «100 тулов» убран из README/CLAUDE.

**2026-08-23 (сессия 8, после перезапуска MCP в Cursor):**
- Поверхность тулов: `manage_checkpoints` и `manage_project_files` видны;
  отдельных `write_checkpoint`/`open_checkpoint` нет. CRC bundled = installed =
  loaded (`90090cb5`).
- MCP live, offline: `manage_checkpoints list` на оригиналах `01_LED`/`09_UART`
  (6 dcp, missing=0; у UART incremental — чужой `breath_led.dcp`, файл на диске);
  `clean dry_run` + `clean` incremental на копии PWM; `manage_project_files`
  copy `07_PWM` → `_mcp_scratch`, rename `pwm_renamed`, move; `delete` →
  `INVALID_PARAMS`.
- MCP live, сессия attach:7654: `open_project` копии `led_renamed.xpr` (runs
  Complete после copy+rename) → `current` (open=false) → `write`+`run=synth_1`
  (`mcp_via_tool.dcp`) → `current` (flash_led) → `close` → `open` этого dcp
  (part/top ок) → `close`. Оригиналы не трогали.

**2026-07-07 (сессия 1):**
- **Баг `wait_on_run` (исправлен, коммит d35a8f5):** статус `Out-of-date` + progress 100
  не считался завершением → таймаут. Фикс в `flow_tools.py`.
- В проект случайно попал `/tmp/gui_test_constraints.xdc` (исчез после reboot).

**2026-07-08 (сессия 2):**
- **`inspect_ip_params` (исправлен):** у `get_ips` нет свойства `VLNV`, нужен `IPDEF`
  (в TCL-консоли: `get_property VLNV failed due to earlier errors`).
- **`get_ip_status` (исправлен):** парсер заточен под текст 2019.1; Vivado 2025.2
  отдаёт pipe-таблицу с переносами строк в ячейках.
- **`compare_xci` (исправлен):** Vivado 2020.1+ пишет `.xci` как JSON, не SPIRIT XML.
- **`get_run_stats` (исправлен):** чтение `STATS.WPWS` / `STATS.FAILED_ROUTES` на
  synth-run давало `[Common 17-673]` в консоль (даже внутри `catch`). Теперь только
  для `IS_IMPLEMENTATION=1`.
- **`get_nets`:** на impl netlist паттерн `wr_en` без glob → 0; `*wr_en*` на synth
  design → 3 сети. Тул OK, нужен glob.
- **`set_output_delay`:** корректный отказ Vivado — в дизайне только входные порты
  (`clk`, `rst_n`), output port нет.
- **`parse_report_file`:** OK на `*_timing_summary_routed.rpt` и `*_io_placed.rpt`;
  `runme.log` — не отчёт (ошибка выбора файла, не баг тула).
- **`connect_hw`:** нет `hw_server`/платы — ожидаемый отказ.
- **`verilog_compile_check`:** iverilog не установлен, тул отработал с hint.
- **`parse_ltx`:** `.ltx` есть после bitstream, тул ещё не перепроверен.
- Flow: `run_synthesis` 16 с, `generate_bitstream` 49 с, `wait_on_run` без зависаний.
  После тестовых констрейнтов WHS/THS отрицательные — не регрессия тула.

**2026-07-08 (сессия 3, attach `attach-1` + spawn `headless-2`):**
- **UART-зеркало добавлено в дизайн:** порт из `tests/09_UART` (uart_rx/uart_tx/
  uart_loop) инстанцирован в `fifo_test` как loopback — специально чтобы у топа
  появился реальный **output-порт** `rs232_tx` (и вход `rs232_rx`, пины U2/V2).
  Теперь у топа 4 внешних порта (было 2).
- **Грабля REQP-1712 (ZHOLD):** первая версия тактовала UART от сырого top `clk`
  → появился фабричный fanout на входе PLL, `place_design` упал на DRC
  `REQP-1712` («CLKIN1 … must be driven by a clock capable IO», COMPENSATION
  ZHOLD). Фикс: тактовать UART от `wr_clk` (выход PLL, 100 МГц), top `clk` идёт
  только в PLL. После этого synth+impl+bitstream прошли (WNS +0.37; WHS/THS
  отрицательные — из-за оставшейся с сессии 2 стратегии `Flow_Quick`, не UART).
- **`add_sources` (OK):** добавил 3 UART-файла в live-проект (attach) и в
  scratch-проект (headless) — оба раза `added:3`, compile order обновился,
  top задетектился (`uart_loop` в scratch).
- **`set_output_delay` (теперь полноценно OK):** раньше был только «корректный
  отказ — нет output-портов»; на `rs232_tx` отработали и `max`, и `min`(+add).
- **`verify_io_placement` (OK с output):** post-route, 4/4 констрейна совпали
  (включая output `rs232_tx`).
- **`get_io_report` / `get_ports`:** теперь показывают 4 IO, `rs232_tx` = OUT/V2.
- **`parse_ltx` (OK):** на `impl_1/fifo_test.ltx` — 2 ILA + VIO(+probe_out) +
  jtag_axi + dbg_hub, 10 проб, нети смаплены.
- **`create_project` / `close_project` / `stop_session` (OK):** проверены на
  отдельной spawn-сессии `headless-2` (чтобы не трогать GUI-проект пользователя):
  create → add_sources → synth(10 с) → close → stop, child-процесс зачищен.
- **Регрессия симуляции:** после добавления UART `SELF-CHECK PASSED: 1400 words`
  — датапас FIFO не сломан. `run_simulation` принимает аргумент `time` (не
  `duration`); `time:"all"` доходит до `$finish` на 25 us.

**2026-07-08 (сессия 5, headless-спавн + плата A7-LITE):** доведена группа
Hardware до 12/12 живьём на дизайне `13_FIFO_ILA_XSIM` (2×ILA + VIO + jtag_axi).
Найдены и исправлены **3 бага в `handlers/hardware.tcl`** — все проявились ТОЛЬКО
живьём:
- **`set_vio` (исправлен):** commit пропускался. `get_hw_vios -of_objects $probe`
  с именем-строкой пробы возвращает пусто → блок `if {$vio ne ""} {commit_hw_vio}`
  не выполнялся, а тул всё равно рапортовал `committed:true`. OUTPUT_VALUE
  выставлялся, но в FPGA не уходил. Фикс: резолвить VIO-core через
  `get_hw_vios -of_objects [get_hw_probes $probe]` (объект, не строку), фолбэк на
  `[get_hw_vios]`, и коммитить всегда.
- **`get_vio` (исправлен):** та же причина → `refresh_hw_vio` пропускался,
  значения были стейл. Тот же фикс резолва core.
- **`wait_ila` (исправлен, 2 части):** (1) `wait_on_hw_ila -timeout` в Vivado — в
  **минутах**, тул передавал секунды (30 → 30 мин), Python-транспорт отваливался
  по своему лимиту `timeout+30`. Фикс: `-timeout [expr {$to/60.0}]`. (2)
  `wait_on_hw_ila` в 2025.x **не бросает** исключение по таймауту → старый
  `catch → triggered=0` не срабатывал (всегда `true`). `SAMPLE_COUNT` тоже
  ненадёжен: при `trigger_position>0` ядро преднакапливает столько сэмплов и без
  триггера. Фикс: `triggered` по `STATUS.CORE_STATUS` (`Full` = захват завершён;
  `Waiting For Trigger`/`Pre-Trigger` = таймаут); в ответ добавлен `sample_count`.
- **Правка тест-дизайна `13_FIFO_ILA_XSIM` (с разрешения пользователя):**
  `vio_soft_rst` был заведён в reset PLL, а PLL тактирует и `dbg_hub` → soft-reset
  через VIO глушил клок debug-hub и ILA переставал взводиться (`Labtools 27-1395
  «core clock is slow»`). Фикс в `src/fifo_test.v`: PLL сбрасывается только от
  `rst_n`, а `vio_soft_rst` заведён в `.rst` самого FIFO (`!locked | vio_soft_rst`)
  — сброс чистит датапас, не трогая клок. Плюс пересобрано со стратегией
  `Vivado Implementation Defaults` вместо `Flow_Quick` (у Quick был `THS -9.16 нс`
  → runtime-сброс FIFO с CDC-хендшейком застревал; на Defaults `WNS +1.10`,
  `WHS +0.048`, `THS 0` — soft-reset восстанавливает дизайн чисто, подтверждено
  ILA-захватом `Full`/1024 после сброса).
- **Грабля whole-core-commit:** `set_vio` коммитит VIO-core целиком, т.е.
  пушит OUTPUT_VALUE ВСЕХ output-проб. После `program_device` Vivado-свойства
  OUTPUT_VALUE не сбрасываются к init устройства → установка одной пробы может
  протолкнуть стейл-значение другой. Явно задавать нужные output-пробы после
  перепрошивки.
- **AXI round-trip:** `axi_write 0xCAFEDECA @0xC0000000` → `axi_read` = `cafedeca`;
  burst из 4 слов пишется/читается (в строке `data` beat'ы идут в обратном
  порядке — так Vivado конкатенирует DATA, значения верны).

**2026-07-08 (сессия 6, headless-спавн + плата A7-LITE):** перепроверены
улучшения по аудиту «известных граблей» (CLAUDE.md). Проект переименован в
`tests/13_FIFO_ILA_UART_XSIM` (отражает UART-зеркало в дизайне).
- **`wait_on_run` (улучшен, N7):** добавлен параметр `expect` (`auto`/`impl`/
  `bitstream`). `expect='bitstream'` не принимает устаревший `route_design
  Complete!` сразу после `generate_bitstream` на уже завершённом impl-run.
  Живьём: `generate_bitstream(reset=true)` → `wait_on_run(expect='bitstream')`
  → `write_bitstream Complete!`, WNS +1.10 (~1 мин инкрементальная пересборка).
  В TCL-поллинге (`implementation.tcl`) убран слепой fallback `*Complete*` для
  bitstream-режима.
- **`create_clock` (улучшен, N6):** перед созданием клока проверяется
  `get_clocks -of_objects` — если порт уже имеет клок и задан `name`, в ответе
  `existing_clock` + WARNING-hint про полное переопределение (не merge).
  Живьём: `create_clock(port='clk', period=20, name='sys_clk')` →
  `existing_clock:'clk'`, hint про override clk_wiz-констрейнов.
- **`uart_write` / `uart_send_and_expect` (улучшены, N16):** параметр
  `paced=true` — побайтовая запись с паузой ~1 byte period вместо bulk
  `ser.write()`. Живьём на echo-loop `uart_loop` @ 38400, 16 байт
  `0123456789ABCDEF`: без `paced` → `013468ABEEF` (11 байт, `matched:false`);
  с `paced` → полный echo 16/16 (`matched:true`). После `program_device` —
  снова OK.
- **`set_false_path` / `set_multicycle_path` (docstring, N14):** усилено
  предупреждение — `[get_clocks ...]` передаётся буквально, матчит 0 объектов
  без ошибки; pattern recognition в коде намеренно не добавлялся.
- **Прошивка:** `program_device` с `fifo_test.bit` + `fifo_test.ltx` → 2×ILA +
  VIO + AXI master видны в `get_hw_info`.

**2026-07-08 (сессия 4):** добавлена группа `uart_tools.py` (pyserial,
независимо от Vivado/hw_server) — `list_serial_ports`, `uart_open`,
`uart_close`, `uart_write`, `uart_read`, `uart_send_and_expect`.
- **Права на `/dev/ttyUSB1` (CH340, 1a86:7523):** свежий кабель был
  `crw------- root root` (нет тега `uaccess`) — обычный пользователь не мог
  открыть порт. Фикс: `/etc/udev/rules.d/60-vivado-mcp-uart.rules` с
  `TAG+="uaccess"`, `udevadm control --reload-rules && udevadm trigger` —
  сработало без переподключения кабеля (подтверждено `getfacl` + пробным
  `os.open` из непривилегированного процесса).
- Юнит-тесты — на `serial.serial_for_url("loop://")` (виртуальный loopback
  pyserial), без реального железа.
- Живая проверка на плате (JTAG + UART, дизайн с ILA/AXI/UART-зеркалом
  `rs232_rx`/`rs232_tx`, 38400 8N1) — см. раздел UART ниже и `TESTS.md`.

---

## Session (`session_tools.py`) — 9 / 9 OK

- [x] `list_vivado_installs`
- [x] `start_session` (режимы `gui` / `attach` / `headless`)
- [x] `stop_session` (сессия 3, headless-2 child зачищен)
- [x] `list_sessions`
- [x] `session_status`
- [x] `run_tcl`
- [x] `get_recent_events`
- [x] `get_version`
- [x] `reload_plugin`

## Project (`project_tools.py`) — 9 / 9 (manage_checkpoints: unit + filesystem + plugin live)

- [x] `open_project`
- [x] `create_project` (сессия 3, scratch в headless-2)
- [x] `close_project`
- [x] `get_project_info`
- [x] `add_sources` (сессия 3, 3 UART-файла в live + scratch)
- [x] `add_constraints`
- [x] `set_top`
- [x] `manage_checkpoints` (list/clean/write/open/open_run/close/current — MCP live после рестарта, сессия 8)
- [x] `write_xdc`

## Flow (`flow_tools.py`) — 9 / 9 OK

- [x] `run_synthesis`
- [x] `run_implementation`
- [x] `generate_bitstream`
- [x] `get_run_status`
- [x] `wait_on_run` (Out-of-date fix, сессия 1; `expect='bitstream'`, сессия 6)
- [x] `reset_run`
- [x] `list_strategies`
- [x] `set_run_strategy`
- [x] `get_run_stats` (без варнов на synth, сессия 2)

## Reports (`report_tools.py`) — 11 / 11 OK

- [x] `get_timing_summary`
- [x] `get_timing_paths`
- [x] `get_utilization`
- [x] `get_messages`
- [x] `get_drc`
- [x] `get_power_report`
- [x] `get_cdc_report`
- [x] `get_methodology_violations`
- [x] `get_io_report`
- [x] `get_fanout_report`
- [x] `read_report_section`

## Netlist (`netlist_tools.py`) — 5 / 5 OK

- [x] `get_cells`
- [x] `get_nets` (нужен glob, напр. `*wr_en*`)
- [x] `get_ports`
- [x] `get_clocks`
- [x] `get_design_hierarchy`

## Simulation (`sim_tools.py`) — 14 / 14 OK

- [x] `launch_simulation`
- [x] `run_simulation` (SELF-CHECK PASSED в логе)
- [x] `step_simulation`
- [x] `restart_simulation`
- [x] `close_simulation`
- [x] `get_simulation_time`
- [x] `get_signal_value`
- [x] `get_signal_values`
- [x] `add_signals_to_wave`
- [x] `get_simulation_objects`
- [x] `get_scopes`
- [x] `set_simulation_top`
- [x] `add_breakpoint`
- [x] `remove_breakpoints`

## Diagnostics (`diag_tools.py`) — 7 / 7 OK

- [x] `get_critical_warnings`
- [x] `check_bitstream_readiness`
- [x] `analyze_timing_failure`
- [x] `get_next_suggestion`
- [x] `get_pre_commit_summary`
- [x] `inspect_ip_params` (IPDEF fix, сессия 2)
- [x] `get_ip_status` (pipe-table parser, сессия 2)

## XDC (`xdc_tools.py`) — 3 / 3 OK

- [x] `xdc_lint`
- [x] `xdc_auto_fix` (dry_run)
- [x] `verify_io_placement`

## Offline (`offline_tools.py`) — 7 / 7 (manage_project_files — unit + filesystem live)

- [x] `parse_xpr`
- [x] `parse_bit_header`
- [x] `parse_ltx` (сессия 3: 2 ILA + VIO + jtag_axi + dbg_hub, 10 проб)
- [x] `parse_report_file` (timing/io .rpt; не runme.log)
- [x] `compare_xci` (JSON .xci fix, сессия 2)
- [x] `verilog_compile_check` (без iverilog, hint)
- [x] `manage_project_files` (copy/move/rename, без delete; MCP live copy/rename/move PWM-копии, сессия 8)

## Constraints (`constraint_tools.py`) — 8 / 8 OK

- [x] `create_clock` (warning на override существующего клока, сессия 6)
- [x] `create_generated_clock`
- [x] `set_input_delay`
- [x] `set_output_delay` (сессия 3: полноценно на `rs232_tx`, max + min/add)
- [x] `set_false_path`
- [x] `set_multicycle_path`
- [x] `set_clock_groups`
- [x] `report_exceptions`

## Hardware (`hardware_tools.py`) — 12 / 12 OK

- [x] `connect_hw` (сессия 4/5: A7-LITE, `xc7a100t_0` за Digilent-кабелем)
- [x] `disconnect_hw` (сессия 5: `disconnected=true`)
- [x] `get_hw_info` (сессия 4/5: 2×ILA + 1×VIO + 1×AXI-мастер найдены корректно)
- [x] `program_device` (сессия 4/5: `.bit`+`.ltx` `13_fifo_ila_xsim`, programmed=true)
- [x] `list_hw_probes` (сессия 5: ILA `dout`/`rd_en`, `din`/`wr_en_eff`; VIO 4 in + 2 out)
- [x] `arm_ila` (сессия 5: триггеры `wr_en_eff==1`, `rd_en==1`)
- [x] `wait_ila` (**исправлен**, сессия 5: см. заметку — минуты + детект по CORE_STATUS)
- [x] `read_ila_data` (сессия 5: din/dout идут 1..200 инкрементом, целостность OK)
- [x] `get_vio` (**исправлен**, сессия 5: refresh больше не пропускается)
- [x] `set_vio` (**исправлен**, сессия 5: commit больше не пропускается)
- [x] `axi_read` (сессия 5: round-trip `cafedeca`, burst 4 слова)
- [x] `axi_write` (сессия 5: `0xCAFEDECA`→`0xC0000000`, burst OK)

## UART (`uart_tools.py`) — 6 / 6 OK

Независимо от Vivado/hw_server; юнит-тесты на `serial.serial_for_url("loop://")`
пройдены (`tests/test_uart_tools.py`). Живая проверка (сессии 4 и 6) — на
`/dev/ttyUSB1` (CH340), 38400 8N1, через UART-петлю (`rs232_rx`/`rs232_tx`) в
проекте `13_fifo_ila_xsim`. Пакетная запись без `paced` на DUT с однобайтовым
TX-holding-register ломает байты — использовать `paced=true` или одиночные
записи (сессия 6).

- [x] `list_serial_ports` (нашёл `/dev/ttyUSB1` CH340 и `/dev/ttyUSB0` Digilent)
- [x] `uart_open` (`/dev/ttyUSB1`, 38400 8N1)
- [x] `uart_close`
- [x] `uart_write` (одиночные байты OK; multi-byte — `paced=true`, сессия 6)
- [x] `uart_read`
- [x] `uart_send_and_expect` (сессия 4: `'A'`→`'A'`; сессия 6: 16 байт с
  `paced=true` → полный echo, без `paced` → искажения)
