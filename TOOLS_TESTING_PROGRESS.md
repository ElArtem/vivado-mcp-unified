# TOOLS_TESTING_PROGRESS — live-верификация MCP-тулов

Чеклист для пошаговой проверки всех инструментов `vivado-mcp-unified` на
живом Vivado. Группы соответствуют модулям в `src/vivado_mcp_unified/tools/`.

**Всего: 94 тула.**

Легенда: `[ ]` — не проверен.

---

## Session (`session_tools.py`) — 9

- [ ] `list_vivado_installs`
- [ ] `start_session`
- [ ] `stop_session`
- [ ] `list_sessions`
- [ ] `session_status`
- [ ] `run_tcl`
- [ ] `get_recent_events`
- [ ] `get_version`
- [ ] `reload_plugin`

## Project (`project_tools.py`) — 10

- [ ] `open_project`
- [ ] `create_project`
- [ ] `close_project`
- [ ] `get_project_info`
- [ ] `add_sources`
- [ ] `add_constraints`
- [ ] `set_top`
- [ ] `write_checkpoint`
- [ ] `open_checkpoint`
- [ ] `write_xdc`

## Flow (`flow_tools.py`) — 9

- [ ] `run_synthesis`
- [ ] `run_implementation`
- [ ] `generate_bitstream`
- [ ] `get_run_status`
- [ ] `wait_on_run`
- [ ] `reset_run`
- [ ] `list_strategies`
- [ ] `set_run_strategy`
- [ ] `get_run_stats`

## Reports (`report_tools.py`) — 11

- [ ] `get_timing_summary`
- [ ] `get_timing_paths`
- [ ] `get_utilization`
- [ ] `get_messages`
- [ ] `get_drc`
- [ ] `get_power_report`
- [ ] `get_cdc_report`
- [ ] `get_methodology_violations`
- [ ] `get_io_report`
- [ ] `get_fanout_report`
- [ ] `read_report_section`

## Netlist (`netlist_tools.py`) — 5

- [ ] `get_cells`
- [ ] `get_nets`
- [ ] `get_ports`
- [ ] `get_clocks`
- [ ] `get_design_hierarchy`

## Simulation (`sim_tools.py`) — 14

- [ ] `launch_simulation`
- [ ] `run_simulation`
- [ ] `step_simulation`
- [ ] `restart_simulation`
- [ ] `close_simulation`
- [ ] `get_simulation_time`
- [ ] `get_signal_value`
- [ ] `get_signal_values`
- [ ] `add_signals_to_wave`
- [ ] `get_simulation_objects`
- [ ] `get_scopes`
- [ ] `set_simulation_top`
- [ ] `add_breakpoint`
- [ ] `remove_breakpoints`

## Diagnostics (`diag_tools.py`) — 7

- [ ] `get_critical_warnings`
- [ ] `check_bitstream_readiness`
- [ ] `analyze_timing_failure`
- [ ] `get_next_suggestion`
- [ ] `get_pre_commit_summary`
- [ ] `inspect_ip_params`
- [ ] `get_ip_status`

## XDC (`xdc_tools.py`) — 3

- [ ] `xdc_lint`
- [ ] `xdc_auto_fix`
- [ ] `verify_io_placement`

## Offline (`offline_tools.py`) — 6

- [ ] `parse_xpr`
- [ ] `parse_bit_header`
- [ ] `parse_ltx`
- [ ] `parse_report_file`
- [ ] `compare_xci`
- [ ] `verilog_compile_check`

## Constraints (`constraint_tools.py`) — 8

- [ ] `create_clock`
- [ ] `create_generated_clock`
- [ ] `set_input_delay`
- [ ] `set_output_delay`
- [ ] `set_false_path`
- [ ] `set_multicycle_path`
- [ ] `set_clock_groups`
- [ ] `report_exceptions`

## Hardware (`hardware_tools.py`) — 12

- [ ] `connect_hw`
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
