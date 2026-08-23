# Third-party notices

This file lists upstream projects whose code or ideas are incorporated into
vivado-mcp-unified. It supplements the [README](README.md) credits table.

## Code incorporated

### newtonsart/vivado-mcp-server (MIT)

- Repository: https://github.com/newtonsart/vivado-mcp-server
- Paths: `src/vivado_mcp_unified/tcl/`, `src/vivado_mcp_unified/transport/`
- Substantially modified and extended.

### mapleleavessssssss-wq/vivado-mcp (Apache License 2.0)

- Repository: https://github.com/mapleleavessssssss-wq/vivado-mcp
- Paths: `src/vivado_mcp_unified/analysis/` (18 modules), related tests in
  `tests/analysis/`
- Ported and adapted; warning/suggestion text translated to English; several
  donor bugs fixed during live Vivado testing.

You may obtain a copy of the Apache License 2.0 at:
http://www.apache.org/licenses/LICENSE-2.0

## Ideas and reference implementations (no direct code copy)

### coreyhahn/vivado_mcp (MIT)

- Repository: https://github.com/coreyhahn/vivado_mcp
- xsim tool design, paginated report reading, timing-path structure — reimplemented
  on the TCL-plugin transport.

### lzw12123/mcp-for-vivado

- Repository: https://github.com/lzw12123/mcp-for-vivado
- Workflow orchestration and GUI-context switching ideas; no code was merged.
