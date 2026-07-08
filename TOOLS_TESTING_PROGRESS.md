# TOOLS_TESTING_PROGRESS — live-верификация MCP-тулов

Чеклист для пошаговой проверки всех инструментов `vivado-mcp-unified` на
живом Vivado. Группы соответствуют модулям в `src/vivado_mcp_unified/tools/`.

**Всего: 100 тулов** (94 + 6 UART-тулов, добавленных сверх исходного плана).

Легенда:
- `[x]` — проверен, OK
- `[!]` — проверен, есть проблема / ограничение (см. «Заметки»)
- `[ ]` — не проверен

**Сводка (2026-07-08, сессия 3, Vivado 2025.2): 82 OK / 1 с оговоркой / 11 не проверены (все 11 — hardware-тулы, нужна плата+hw_server).**

**Сессия 4 (2026-07-08): добавлена группа UART (`uart_tools.py`, 6 тулов, pyserial) поверх группы Hardware — независимо от Vivado/hw_server. Итого 100 тулов. Живьём в сессии 4 проверены все 6 UART-тулов + 3 hardware-тула (`connect_hw`/`get_hw_info`/`program_device`) — 91 OK / 1 с оговоркой / 8 не проверены.**

Проект: `tests/13_FIFO_ILA_XSIM/proj/13_fifo_ila_xsim.xpr` (`xc7a100tfgg484-2`).
С сессии 3 в топ `fifo_test` добавлено UART-зеркало (loopback из гл. 9): топ теперь
имеет 4 внешних порта — `clk`, `rst_n`, `rs232_rx` (in), `rs232_tx` (**out**).

### Заметки по сессиям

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

## Project (`project_tools.py`) — 10 / 10 OK

- [x] `open_project`
- [x] `create_project` (сессия 3, scratch в headless-2)
- [x] `close_project`
- [x] `get_project_info`
- [x] `add_sources` (сессия 3, 3 UART-файла в live + scratch)
- [x] `add_constraints`
- [x] `set_top`
- [x] `write_checkpoint`
- [x] `open_checkpoint`
- [x] `write_xdc`

## Flow (`flow_tools.py`) — 9 / 9 OK

- [x] `run_synthesis`
- [x] `run_implementation`
- [x] `generate_bitstream`
- [x] `get_run_status`
- [x] `wait_on_run` (Out-of-date fix, сессия 1)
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

## Offline (`offline_tools.py`) — 6 / 6 OK

- [x] `parse_xpr`
- [x] `parse_bit_header`
- [x] `parse_ltx` (сессия 3: 2 ILA + VIO + jtag_axi + dbg_hub, 10 проб)
- [x] `parse_report_file` (timing/io .rpt; не runme.log)
- [x] `compare_xci` (JSON .xci fix, сессия 2)
- [x] `verilog_compile_check` (без iverilog, hint)

## Constraints (`constraint_tools.py`) — 8 / 8 OK

- [x] `create_clock`
- [x] `create_generated_clock`
- [x] `set_input_delay`
- [x] `set_output_delay` (сессия 3: полноценно на `rs232_tx`, max + min/add)
- [x] `set_false_path`
- [x] `set_multicycle_path`
- [x] `set_clock_groups`
- [x] `report_exceptions`

## Hardware (`hardware_tools.py`) — 12 / 3 OK

- [x] `connect_hw` (сессия 4: A7-LITE, `xc7a100t_0` за Digilent-кабелем)
- [ ] `disconnect_hw`
- [x] `get_hw_info` (сессия 4: 2×ILA + 1×VIO + 1×AXI-мастер найдены корректно)
- [x] `program_device` (сессия 4: `.bit`+`.ltx` `13_fifo_ila_xsim`, programmed=true)
- [ ] `list_hw_probes`
- [ ] `arm_ila`
- [ ] `wait_ila`
- [ ] `read_ila_data`
- [ ] `get_vio`
- [ ] `set_vio`
- [ ] `axi_read`
- [ ] `axi_write`

## UART (`uart_tools.py`) — 6 / 6 OK

Независимо от Vivado/hw_server; юнит-тесты на `serial.serial_for_url("loop://")`
пройдены (`tests/test_uart_tools.py`). Живая проверка (сессия 4) — на
`/dev/ttyUSB1` (CH340), 38400 8N1, через UART-петлю (`rs232_rx`/`rs232_tx`) в
проекте `13_fifo_ila_xsim`. Подробности и находка про пакетную запись — в
`TESTS.md`.

- [x] `list_serial_ports` (нашёл `/dev/ttyUSB1` CH340 и `/dev/ttyUSB0` Digilent)
- [x] `uart_open` (`/dev/ttyUSB1`, 38400 8N1)
- [x] `uart_close`
- [x] `uart_write` (одиночные байты и короткие строки — без искажений)
- [x] `uart_read`
- [x] `uart_send_and_expect` (`'A'`→`'A'` и hex `5A`→`5a`, `matched: true`)
