# TOOLS_TESTING_PROGRESS — live-верификация MCP-тулов

Чеклист для пошаговой проверки всех инструментов `vivado-mcp-unified` на
живом Vivado. Группы соответствуют модулям в `src/vivado_mcp_unified/tools/`.

**Всего: 94 тула.**

Легенда:
- `[x]` — проверен, OK
- `[!]` — проверен, есть проблема / ограничение (см. «Заметки»)
- `[ ]` — не проверен

**Сводка (2026-07-08, сессия `gui-1`, Vivado 2025.2 GUI): ~78 OK / 2 с оговорками / 14 не проверены.**

Проект: `tests/13_FIFO_ILA_XSIM/proj/13_fifo_ila_xsim.xpr` (`xc7a100tfgg484-2`).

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

---

## Session (`session_tools.py`) — 9 / 8 OK

- [x] `list_vivado_installs`
- [x] `start_session` (режим `gui`)
- [ ] `stop_session`
- [x] `list_sessions`
- [x] `session_status`
- [x] `run_tcl`
- [x] `get_recent_events`
- [x] `get_version`
- [x] `reload_plugin`

## Project (`project_tools.py`) — 10 / 8 OK

- [x] `open_project`
- [ ] `create_project`
- [x] `close_project`
- [x] `get_project_info`
- [ ] `add_sources`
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

## Offline (`offline_tools.py`) — 6 / 5 OK, 1 не доведён

- [x] `parse_xpr`
- [x] `parse_bit_header`
- [ ] `parse_ltx` (артефакт есть, тул не вызывали)
- [x] `parse_report_file` (timing/io .rpt; не runme.log)
- [x] `compare_xci` (JSON .xci fix, сессия 2)
- [x] `verilog_compile_check` (без iverilog, hint)

## Constraints (`constraint_tools.py`) — 8 / 8 OK

- [x] `create_clock`
- [x] `create_generated_clock`
- [x] `set_input_delay`
- [x] `set_output_delay` (корректный отказ: нет output ports)
- [x] `set_false_path`
- [x] `set_multicycle_path`
- [x] `set_clock_groups`
- [x] `report_exceptions`

## Hardware (`hardware_tools.py`) — 12 / 0 OK

- [!] `connect_hw` (нет hw_server/платы)
- [ ] `disconnect_hw`
- [ ] `get_hw_info`
- [ ] `program_device`
- [ ] `list_hw_probes`
- [ ] `arm_ila`
- [ ] `wait_ila`
- [ ] `read_ila_data`
- [ ] `get_vio`
- [ ] `set_vio`
- [ ] `axi_read`
- [ ] `axi_write`
