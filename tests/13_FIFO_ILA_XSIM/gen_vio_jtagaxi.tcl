# gen_vio_jtagaxi.tcl — regenerate the VIO + JTAG-to-AXI debug cores for the
# chapter-13 FIFO/ILA test design. `proj/` is gitignored, so this script is the
# source of truth for the two cores that src/fifo_test.v instantiates:
#   * vio_fifo             — VIO 3.0, monitor/control (get_vio / set_vio target)
#   * axi_bram_bd(_wrapper) — jtag_axi -> axi_bram_ctrl -> blk_mem_gen block
#                             design at 0xC0000000 (axi_read / axi_write target)
#
# Usage (project already open, e.g. via the MCP or the Vivado Tcl console):
#   source gen_vio_jtagaxi.tcl
# then: update_compile_order -fileset sources_1; launch synth/impl/bitstream.
# Verified live on Vivado 2025.2, part xc7a100tfgg484-2 (WNS +1.09 ns, clean DRC).

# ---------------------------------------------------------------- VIO core ----
if {[llength [get_ips -quiet vio_fifo]] == 0} {
    create_ip -name vio -vendor xilinx.com -library ip -version 3.0 \
        -module_name vio_fifo
    set_property -dict [list \
        CONFIG.C_NUM_PROBE_IN    3 \
        CONFIG.C_PROBE_IN0_WIDTH 8 \
        CONFIG.C_PROBE_IN1_WIDTH 8 \
        CONFIG.C_PROBE_IN2_WIDTH 2 \
        CONFIG.C_NUM_PROBE_OUT    2 \
        CONFIG.C_PROBE_OUT0_WIDTH 1 \
        CONFIG.C_PROBE_OUT1_WIDTH 1 \
        CONFIG.C_PROBE_OUT0_INIT_VAL 0x0 \
        CONFIG.C_PROBE_OUT1_INIT_VAL 0x0 \
    ] [get_ips vio_fifo]
    generate_target all [get_ips vio_fifo]
}

# ----------------------------------------- jtag_axi + BRAM block design -------
if {[llength [get_files -quiet axi_bram_bd.bd]] == 0} {
    create_bd_design axi_bram_bd

    create_bd_port -dir I -type clk -freq_hz 100000000 clock
    create_bd_port -dir I -type rst resetn

    set jtag [create_bd_cell -type ip -vlnv xilinx.com:ip:jtag_axi:1.2 jtag_axi_0]
    set ctrl [create_bd_cell -type ip -vlnv xilinx.com:ip:axi_bram_ctrl:4.1 axi_bram_ctrl_0]
    set bram [create_bd_cell -type ip -vlnv xilinx.com:ip:blk_mem_gen:8.4 axi_bram_ctrl_0_bram]
    set_property CONFIG.Memory_Type {True_Dual_Port_RAM} $bram

    connect_bd_intf_net [get_bd_intf_pins axi_bram_ctrl_0/BRAM_PORTA] [get_bd_intf_pins axi_bram_ctrl_0_bram/BRAM_PORTA]
    connect_bd_intf_net [get_bd_intf_pins axi_bram_ctrl_0/BRAM_PORTB] [get_bd_intf_pins axi_bram_ctrl_0_bram/BRAM_PORTB]
    connect_bd_intf_net [get_bd_intf_pins jtag_axi_0/M_AXI]           [get_bd_intf_pins axi_bram_ctrl_0/S_AXI]
    connect_bd_net [get_bd_ports clock]  [get_bd_pins axi_bram_ctrl_0/s_axi_aclk]    [get_bd_pins jtag_axi_0/aclk]
    connect_bd_net [get_bd_ports resetn] [get_bd_pins axi_bram_ctrl_0/s_axi_aresetn] [get_bd_pins jtag_axi_0/aresetn]

    assign_bd_address -offset 0xC0000000 -range 0x00002000 \
        -target_address_space [get_bd_addr_spaces jtag_axi_0/Data] \
        [get_bd_addr_segs axi_bram_ctrl_0/S_AXI/Mem0] -force

    validate_bd_design
    save_bd_design

    set bd [get_files axi_bram_bd.bd]
    generate_target all [get_files $bd]
    add_files -norecurse [make_wrapper -files [get_files $bd] -top]
}

update_compile_order -fileset sources_1
puts "VIO + jtag_axi cores ready. Top: [get_property top [current_fileset]]"
