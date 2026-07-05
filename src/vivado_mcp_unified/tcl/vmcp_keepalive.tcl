# Keep Vivado TCL event loop alive for vivado-mcp-server TCP plugin.
if {![info exists ::vmcp::core::started] || !$::vmcp::core::started} {
    puts "ERROR: vmcp plugin not loaded. Check Vivado_init.tcl"
    exit 1
}
puts "vmcp keepalive: waiting for TCP clients on port $::vmcp::core::port"
vwait forever
