"""Hardware Manager tools: JTAG connect, programming, ILA capture, VIO, AXI.

Typical flows:
  program:      connect_hw -> program_device(bitstream, probes=.ltx)
  ILA capture:  connect_hw -> get_hw_info -> list_hw_probes -> arm_ila
                (with trigger) -> wait_ila -> read_ila_data -> parse CSV
  VIO poke:     get_vio / set_vio
  AXI access:   get_hw_info (lists JTAG-to-AXI masters) -> axi_read/axi_write

All of these need a hw_server running (Vivado starts one automatically on
localhost:3121 when a cable is plugged in).
"""

from __future__ import annotations

from ..session.manager import SessionManager
from .common import ok, tool_errors


def register(mcp, manager: SessionManager) -> None:

    @mcp.tool()
    @tool_errors
    async def connect_hw(
        server_url: str = "localhost:3121",
        target: str | None = None,
        device: str | None = None,
        session_id: str | None = None,
    ) -> str:
        """Connect to a hw_server and open a JTAG target (Hardware Manager).

        target/device are optional substring filters when several cables or
        chips are present; by default the first of each is selected. Returns
        the discovered targets and devices. Safe to call again to reconnect.
        """
        session = manager.get(session_id)
        params: dict = {"server_url": server_url}
        if target:
            params["target"] = target
        if device:
            params["device"] = device
        data = await session.send_command("connect_hw", params)
        return ok(data, hint="Next: program_device to flash, or get_hw_info to see ILA/VIO cores.")

    @mcp.tool()
    @tool_errors
    async def disconnect_hw(session_id: str | None = None) -> str:
        """Close the JTAG target and disconnect from the hw_server (best effort)."""
        session = manager.get(session_id)
        data = await session.send_command("disconnect_hw", {})
        return ok(data)

    @mcp.tool()
    @tool_errors
    async def get_hw_info(session_id: str | None = None) -> str:
        """Inventory of the connected hardware: devices, ILA cores (with depth/
        trigger settings), VIO cores, probe count, JTAG-to-AXI masters.

        Call after program_device to see which debug cores came up (ILAs/VIOs
        appear only if the bitstream contains them and the matching .ltx was
        loaded). The starting point for any ILA/VIO/AXI work.
        """
        session = manager.get(session_id)
        data = await session.send_command("get_hw_info", {})
        try:
            axis = await session.send_command("list_hw_axis", {})
            data["axi_masters"] = axis.get("masters", [])
        except Exception:  # noqa: BLE001 — AXI inventory is optional extra info
            data["axi_masters"] = []
        return ok(data)

    @mcp.tool()
    @tool_errors
    async def program_device(
        bitstream: str,
        probes: str | None = None,
        device: str | None = None,
        session_id: str | None = None,
    ) -> str:
        """Program the FPGA with a .bit file over JTAG (program_hw_devices).

        bitstream must be an absolute path. Pass probes=<.ltx path> when the
        design contains ILA/VIO cores, or they will not be visible afterwards.
        Run check_bitstream_readiness before flashing a fresh build. Requires
        connect_hw first.
        """
        session = manager.get(session_id)
        params: dict = {"bitstream": bitstream}
        if probes:
            params["probes"] = probes
        if device:
            params["device"] = device
        data = await session.send_command("program_device", params)
        return ok(data, hint="Device programmed. get_hw_info shows debug cores if an .ltx was loaded.")

    @mcp.tool()
    @tool_errors
    async def list_hw_probes(core: str, session_id: str | None = None) -> str:
        """List probes (name, width, type) of an ILA or VIO core.

        core is a name substring (e.g. 'hw_ila_1' or just 'ila'). Use the
        exact probe names returned here for arm_ila triggers and get/set_vio.
        """
        session = manager.get(session_id)
        data = await session.send_command("list_hw_probes", {"core": core})
        return ok(data)

    @mcp.tool()
    @tool_errors
    async def arm_ila(
        ila: str,
        trigger_probe: str | None = None,
        trigger_value: str | None = None,
        trigger_operator: str = "==",
        trigger_radix: str = "BINARY",
        data_depth: int | None = None,
        trigger_position: int | None = None,
        trigger_mode: str | None = None,
        session_id: str | None = None,
    ) -> str:
        """Configure and arm an ILA core for capture (run_hw_ila).

        Optionally sets a single-probe trigger first: trigger_probe (name
        substring) + trigger_value (in trigger_radix: BINARY/HEX/UNSIGNED/
        SIGNED; BINARY supports don't-care 'X' bits), trigger_operator ('==',
        '!=', '<', '>', ...). Without a trigger, capture uses the ILA's current
        settings (set trigger_mode='BASIC_OR_TRIG_IMMEDIATE' to fire at once).
        After arming: cause the event, then wait_ila -> read_ila_data.
        """
        session = manager.get(session_id)
        trigger = None
        if trigger_probe is not None and trigger_value is not None:
            trigger = await session.send_command("set_ila_trigger", {
                "ila": ila, "probe": trigger_probe, "value": trigger_value,
                "operator": trigger_operator, "radix": trigger_radix})
        params: dict = {"ila": ila}
        if data_depth is not None:
            params["data_depth"] = data_depth
        if trigger_position is not None:
            params["trigger_position"] = trigger_position
        if trigger_mode:
            params["trigger_mode"] = trigger_mode
        data = await session.send_command("arm_ila", params)
        if trigger is not None:
            data["trigger"] = trigger
        return ok(data, hint="ILA armed. Trigger the event in your system, then wait_ila.")

    @mcp.tool()
    @tool_errors
    async def wait_ila(
        ila: str,
        timeout: int = 30,
        session_id: str | None = None,
    ) -> str:
        """Block until the armed ILA triggers and fills its buffer, or timeout (s).

        triggered=false after the timeout means the trigger condition never
        occurred — check the condition with list_hw_probes/arm_ila, or use
        trigger_mode='BASIC_OR_TRIG_IMMEDIATE' to capture unconditionally.
        """
        session = manager.get(session_id)
        data = await session.send_command(
            "wait_ila", {"ila": ila, "timeout": timeout},
            timeout=float(timeout) + 30.0)
        return ok(data)

    @mcp.tool()
    @tool_errors
    async def read_ila_data(
        ila: str,
        path: str,
        session_id: str | None = None,
    ) -> str:
        """Upload the captured ILA buffer and write it to a file.

        path extension picks the format: .csv (one column per probe — easy to
        inspect with read_report_section or a script) or .vcd (for waveform
        viewers). Call after wait_ila reports triggered=true.
        """
        session = manager.get(session_id)
        data = await session.send_command("read_ila_data", {"ila": ila, "path": path})
        return ok(data, hint="Capture saved. CSV can be read with read_report_section(path).")

    @mcp.tool()
    @tool_errors
    async def get_vio(probe: str, session_id: str | None = None) -> str:
        """Read a VIO input probe (refreshes the core first).

        probe is a name substring; find names with list_hw_probes. VIO inputs
        observe design signals live — a zero-effort way to check status bits
        on real hardware without re-arming an ILA.
        """
        session = manager.get(session_id)
        data = await session.send_command("get_vio", {"probe": probe})
        return ok(data)

    @mcp.tool()
    @tool_errors
    async def set_vio(
        probe: str,
        value: str,
        radix: str = "BINARY",
        session_id: str | None = None,
    ) -> str:
        """Write a VIO output probe and commit it to the hardware.

        value is interpreted in radix (BINARY/HEX/UNSIGNED/SIGNED). VIO
        outputs drive design signals — use for soft resets, enables, test
        stimuli on the running FPGA.
        """
        session = manager.get(session_id)
        data = await session.send_command(
            "set_vio", {"probe": probe, "value": value, "radix": radix})
        return ok(data)

    @mcp.tool()
    @tool_errors
    async def axi_read(
        axi: str,
        addr: str,
        len: int = 1,
        session_id: str | None = None,
    ) -> str:
        """Read from a memory-mapped address via a JTAG-to-AXI master.

        axi: master name substring (see get_hw_info's axi_masters); addr: hex
        address without 0x (e.g. '40000000'); len: number of 32-bit beats.
        Returns raw DATA as hex. Works on any AXI slave reachable from the
        JTAG-to-AXI core — registers, BRAM, DDR through an interconnect.
        """
        session = manager.get(session_id)
        data = await session.send_command(
            "axi_read", {"axi": axi, "addr": addr, "len": len})
        return ok(data)

    @mcp.tool()
    @tool_errors
    async def axi_write(
        axi: str,
        addr: str,
        data: str,
        session_id: str | None = None,
    ) -> str:
        """Write to a memory-mapped address via a JTAG-to-AXI master.

        addr: hex without 0x; data: one hex word (e.g. 'DEADBEEF') or a
        space-separated list for a burst (one 32-bit beat each). No readback
        is performed — follow with axi_read to verify.
        """
        session = manager.get(session_id)
        result = await session.send_command(
            "axi_write", {"axi": axi, "addr": addr, "data": data})
        return ok(result)
