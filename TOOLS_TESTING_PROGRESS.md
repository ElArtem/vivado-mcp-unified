# TOOLS_TESTING_PROGRESS — live-верификация MCP-тулов

Чеклист для пошаговой проверки всех инструментов `vivado-mcp-unified` на
живом Vivado. Группы соответствуют модулям в `src/vivado_mcp_unified/tools/`.

**Всего: 94 тула.**

Легенда:
- `[x]` — проверен, OK
- `[!]` — проверен, есть проблема (см. «Заметки»)
- `[ ]` — не проверен

**Сводка (2026-07-07, сессия `gui-1`, Vivado 2025.2 GUI): ~69 OK / 5 с замечаниями / 20 не проверены.**

Проект: `tests/13_FIFO_ILA_XSIM/proj/13_fifo_ila_xsim.xpr` (`xc7a100tfgg484-2`).

### Заметки по сессии

- **Баг `wait_on_run` (исправлен):** при статусе `Out-of-date` + progress 100
  (run завершён, но проект изменился — например `add_constraints` во время
  ожидания) тул крутился до таймаута, т.к. искал только подстроку `Complete`.
  Фикс: `flow_tools.py` + юнит-тест.
- **`get_ip_status`:** ответ приходит, но парсинг таблицы Vivado даёт мусор
  (`| axi_bram_bd_... |` в полях name/status).
- **`inspect_ip_params`:** `get_property VLNV` — IP not found (нужна доработка).
- **`get_nets`:** паттерн `wr_en` на impl netlist → 0 результатов (не проверяли
  glob `*wr_en*` / открытый synth design).
- **`compare_xci`:** `XML parsing failed` на `dc_fifo.xci`.
- **`connect_hw`:** нет `hw_server`/платы — ожидаемый отказ.
- **`verilog_compile_check`:** iverilog не установлен, тул отработал с hint.
- **`parse_ltx` / `parse_report_file`:** не перепроверяли после пересборки impl
  (в момент вызова артефактов не было из‑за reset run).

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

## Flow (`flow_tools.py`) — 9 / 7 OK

- [ ] `run_synthesis`
- [x] `run_implementation`
- [ ] `generate_bitstream`
- [x] `get_run_status`
- [x] `wait_on_run` (баг Out-of-date → исправлен)
- [ ] `reset_run`
- [x] `list_strategies`
- [x] `set_run_strategy`
- [x] `get_run_stats`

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

## Netlist (`netlist_tools.py`) — 5 / 4 OK, 1 замечание

- [x] `get_cells`
- [!] `get_nets` (пустой ответ на `wr_en`, glob не проверяли)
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

## Diagnostics (`diag_tools.py`) — 7 / 5 OK, 2 замечания

- [x] `get_critical_warnings`
- [x] `check_bitstream_readiness`
- [x] `analyze_timing_failure`
- [x] `get_next_suggestion`
- [x] `get_pre_commit_summary`
- [!] `inspect_ip_params` (TCL: IP not found)
- [!] `get_ip_status` (парсинг таблицы сломан)

## XDC (`xdc_tools.py`) — 3 / 3 OK

- [x] `xdc_lint`
- [x] `xdc_auto_fix` (dry_run)
- [x] `verify_io_placement`

## Offline (`offline_tools.py`) — 6 / 3 OK, 3 не доведены

- [x] `parse_xpr`
- [x] `parse_bit_header`
- [ ] `parse_ltx` (файл отсутствовал в момент вызова)
- [ ] `parse_report_file` (runme.log отсутствовал в момент вызова)
- [!] `compare_xci` (XML parse error)
- [x] `verilog_compile_check` (без iverilog, hint)

## Constraints (`constraint_tools.py`) — 8 / 6 OK, 2 не доведены

- [x] `create_clock`
- [x] `create_generated_clock`
- [x] `set_input_delay`
- [ ] `set_output_delay` (прервано до вызова)
- [x] `set_false_path`
- [x] `set_multicycle_path`
- [ ] `set_clock_groups` (прервано до вызова)
- [x] `report_exceptions`

## Hardware (`hardware_tools.py`) — 12 / 0 OK

- [!] `connect_hw` (нет hw_server)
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
