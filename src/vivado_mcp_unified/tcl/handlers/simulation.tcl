# ==============================================================================
# vivado-mcp-socket :: handlers/simulation.tcl
# ------------------------------------------------------------------------------
# xsim simulation control:
#   - launch_simulation / close_simulation / restart_simulation
#   - run_simulation / step_simulation / get_simulation_time
#   - get_signal_value / get_signal_values
#   - add_wave_signals
#   - get_sim_objects / get_scopes
#   - set_sim_top
#   - add_breakpoint / remove_breakpoints
#
# NOTE: run_simulation is synchronous inside Vivado's TCL — the dispatcher is
# busy for its duration. Callers should keep sim time bounded per call.
# ==============================================================================

namespace eval ::vmcp::handlers::sim {}

# ------------------------------------------------------------------------------
# Helper: require an active simulation.
# ------------------------------------------------------------------------------
proc ::vmcp::handlers::sim::_require_sim {client_id req_id} {
    if {[catch {current_sim} cs] || $cs eq ""} {
        ::vmcp::protocol::send_error $client_id $req_id \
            "NO_SIMULATION" "No active simulation. Call launch_simulation first."
        return 0
    }
    return 1
}

# ------------------------------------------------------------------------------
# Helper: current simulation time as a string ("" if unavailable).
# ------------------------------------------------------------------------------
proc ::vmcp::handlers::sim::_now {} {
    set t ""
    catch { set t [current_time] }
    return $t
}

# ------------------------------------------------------------------------------
# Helper: locate the newest simulate.log of the current project's sim runs.
# Returns "" when not found.
# ------------------------------------------------------------------------------
proc ::vmcp::handlers::sim::_log_path {} {
    set path ""
    catch {
        set pdir  [get_property DIRECTORY [current_project]]
        set pname [get_property NAME      [current_project]]
        set logs  [glob -nocomplain \
            [file join $pdir "${pname}.sim" * * xsim simulate.log] \
            [file join $pdir "${pname}.sim" * * * xsim simulate.log]]
        set best ""
        set best_mtime 0
        foreach f $logs {
            set m [file mtime $f]
            if {$m > $best_mtime} { set best $f; set best_mtime $m }
        }
        set path $best
    }
    return $path
}

# ------------------------------------------------------------------------------
# Helper: tail of a file (last max_bytes bytes, from a line boundary).
# ------------------------------------------------------------------------------
proc ::vmcp::handlers::sim::_file_tail {path {max_bytes 4000}} {
    if {$path eq "" || ![file exists $path]} { return "" }
    set text ""
    catch {
        set size [file size $path]
        set fh [open $path r]
        if {$size > $max_bytes} {
            seek $fh [expr {$size - $max_bytes}]
            gets $fh ;# drop the partial first line
        }
        set text [read $fh]
        close $fh
    }
    return $text
}

# ------------------------------------------------------------------------------
# launch_simulation
# params:
#   mode    (string, optional, default "behavioral"):
#           behavioral | post_synth_func | post_synth_timing |
#           post_impl_func | post_impl_timing
#   top     (string, optional) — set as sim fileset top before launching
#   fileset (string, optional, default "sim_1")
# ------------------------------------------------------------------------------
proc ::vmcp::handlers::sim::launch {client_id req_id params} {
    set mode    [expr {[dict exists $params mode]    ? [dict get $params mode]    : "behavioral"}]
    set fileset [expr {[dict exists $params fileset] ? [dict get $params fileset] : "sim_1"}]

    # Friendly mode names -> launch_simulation arguments.
    switch -- $mode {
        behavioral        { set args [list -mode behavioral] }
        post_synth_func   { set args [list -mode post-synthesis     -type functional] }
        post_synth_timing { set args [list -mode post-synthesis     -type timing] }
        post_impl_func    { set args [list -mode post-implementation -type functional] }
        post_impl_timing  { set args [list -mode post-implementation -type timing] }
        default {
            ::vmcp::protocol::send_error $client_id $req_id \
                "BAD_PARAM" "Unknown mode '$mode' (behavioral, post_synth_func, post_synth_timing, post_impl_func, post_impl_timing)"
            return
        }
    }

    if {[dict exists $params top] && [dict get $params top] ne ""} {
        set top [dict get $params top]
        if {[catch {set_property top $top [get_filesets $fileset]} err]} {
            ::vmcp::protocol::send_error $client_id $req_id \
                "SET_TOP_FAILED" "set_property top $top on $fileset failed: $err"
            return
        }
    }

    ::vmcp::protocol::send_ack $client_id $req_id "launch_simulation ($mode)..."

    # Close a stale simulation first — launch_simulation refuses otherwise.
    catch { close_sim -force -quiet }

    if {[catch {launch_simulation {*}$args} err opts]} {
        ::vmcp::protocol::send_error $client_id $req_id \
            "SIM_LAUNCH_FAILED" "launch_simulation failed: $err" \
            [dict get $opts -errorinfo]
        return
    }

    set top ""
    catch { set top [get_property top [get_filesets $fileset]] }
    ::vmcp::protocol::send_result $client_id $req_id \
        [::vmcp::json::obj [list \
            mode     $mode \
            top      $top \
            time     [::vmcp::handlers::sim::_now] \
            log_path [::vmcp::handlers::sim::_log_path]]]
    return ok
}

# ------------------------------------------------------------------------------
# close_simulation
# ------------------------------------------------------------------------------
proc ::vmcp::handlers::sim::close_sim_h {client_id req_id params} {
    if {[catch {close_sim -force} err]} {
        ::vmcp::protocol::send_error $client_id $req_id \
            "SIM_CLOSE_FAILED" "close_sim failed: $err"
        return
    }
    ::vmcp::protocol::send_result $client_id $req_id \
        [::vmcp::json::obj [list closed [::vmcp::json::bool 1]]]
    return ok
}

# ------------------------------------------------------------------------------
# restart_simulation — back to time 0, keeps waves/breakpoints setup.
# ------------------------------------------------------------------------------
proc ::vmcp::handlers::sim::restart {client_id req_id params} {
    if {![::vmcp::handlers::sim::_require_sim $client_id $req_id]} return
    if {[catch {::restart} err]} {
        ::vmcp::protocol::send_error $client_id $req_id \
            "SIM_RESTART_FAILED" "restart failed: $err"
        return
    }
    ::vmcp::protocol::send_result $client_id $req_id \
        [::vmcp::json::obj [list time [::vmcp::handlers::sim::_now]]]
    return ok
}

# ------------------------------------------------------------------------------
# run_simulation
# params:
#   time (string, optional, default "100ns"; "all" = run -all until $finish)
# Returns new sim time plus the tail of simulate.log ($display output etc.).
# ------------------------------------------------------------------------------
proc ::vmcp::handlers::sim::run {client_id req_id params} {
    if {![::vmcp::handlers::sim::_require_sim $client_id $req_id]} return
    set t [expr {[dict exists $params time] ? [dict get $params time] : "100ns"}]

    ::vmcp::protocol::send_ack $client_id $req_id "run $t..."

    # NOTE: ::run — the local proc `run` shadows xsim's global command.
    if {[string tolower $t] eq "all"} {
        set cmd [list ::run -all]
    } else {
        set cmd [list ::run $t]
    }
    if {[catch {{*}$cmd} err opts]} {
        ::vmcp::protocol::send_error $client_id $req_id \
            "SIM_RUN_FAILED" "run $t failed: $err" \
            [dict get $opts -errorinfo]
        return
    }

    set log [::vmcp::handlers::sim::_log_path]
    ::vmcp::protocol::send_result $client_id $req_id \
        [::vmcp::json::obj [list \
            ran      $t \
            time     [::vmcp::handlers::sim::_now] \
            log_path $log \
            log_tail [::vmcp::handlers::sim::_file_tail $log]]]
    return ok
}

# ------------------------------------------------------------------------------
# step_simulation
# params:
#   count (int, optional, default 1) — HDL statements to step through
# ------------------------------------------------------------------------------
proc ::vmcp::handlers::sim::step_h {client_id req_id params} {
    if {![::vmcp::handlers::sim::_require_sim $client_id $req_id]} return
    set count [expr {[dict exists $params count] ? [dict get $params count] : 1}]
    for {set i 0} {$i < $count} {incr i} {
        if {[catch {::step} err]} {
            ::vmcp::protocol::send_error $client_id $req_id \
                "SIM_STEP_FAILED" "step failed after $i steps: $err"
            return
        }
    }
    ::vmcp::protocol::send_result $client_id $req_id \
        [::vmcp::json::obj [list \
            stepped [::vmcp::json::num $count] \
            time    [::vmcp::handlers::sim::_now]]]
    return ok
}

# ------------------------------------------------------------------------------
# get_simulation_time
# ------------------------------------------------------------------------------
proc ::vmcp::handlers::sim::time_h {client_id req_id params} {
    if {![::vmcp::handlers::sim::_require_sim $client_id $req_id]} return
    ::vmcp::protocol::send_result $client_id $req_id \
        [::vmcp::json::obj [list time [::vmcp::handlers::sim::_now]]]
    return ok
}

# ------------------------------------------------------------------------------
# get_signal_value
# params:
#   signal (string, required) — full hierarchical path, e.g. /tb/dut/count
#   radix  (string, optional, default "hex"): hex|bin|dec|unsigned|ascii
# ------------------------------------------------------------------------------
proc ::vmcp::handlers::sim::value {client_id req_id params} {
    if {![::vmcp::handlers::sim::_require_sim $client_id $req_id]} return
    if {![dict exists $params signal]} {
        ::vmcp::protocol::send_error $client_id $req_id \
            "BAD_PARAM" "Missing required param: signal"
        return
    }
    set sig   [dict get $params signal]
    set radix [expr {[dict exists $params radix] ? [dict get $params radix] : "hex"}]
    if {[catch {get_value -radix $radix $sig} val]} {
        ::vmcp::protocol::send_error $client_id $req_id \
            "SIGNAL_NOT_FOUND" "get_value $sig failed: $val"
        return
    }
    ::vmcp::protocol::send_result $client_id $req_id \
        [::vmcp::json::obj [list \
            signal $sig \
            value  $val \
            radix  $radix \
            time   [::vmcp::handlers::sim::_now]]]
    return ok
}

# ------------------------------------------------------------------------------
# get_signal_values
# params:
#   pattern (string, optional, default "/*")
#   radix   (string, optional, default "hex")
#   limit   (int,    optional, default 50)
# ------------------------------------------------------------------------------
proc ::vmcp::handlers::sim::values {client_id req_id params} {
    if {![::vmcp::handlers::sim::_require_sim $client_id $req_id]} return
    set pattern [expr {[dict exists $params pattern] ? [dict get $params pattern] : "/*"}]
    set radix   [expr {[dict exists $params radix]   ? [dict get $params radix]   : "hex"}]
    set limit   [expr {[dict exists $params limit]   ? [dict get $params limit]   : 50}]

    # No TYPE filter: xsim 2025.x reports types like in_port/out_port/reg,
    # not the legacy signal/port values, so filtering would drop everything.
    if {[catch {get_objects $pattern} objs]} {
        ::vmcp::protocol::send_error $client_id $req_id \
            "QUERY_FAILED" "get_objects $pattern failed: $objs"
        return
    }

    set out [list]
    set n 0
    foreach o $objs {
        if {$n >= $limit} break
        set val ""
        catch { set val [get_value -radix $radix $o] }
        lappend out [::vmcp::json::obj [list name $o value $val]]
        incr n
    }
    ::vmcp::protocol::send_result $client_id $req_id \
        [::vmcp::json::obj [list \
            pattern  $pattern \
            radix    $radix \
            time     [::vmcp::handlers::sim::_now] \
            total    [::vmcp::json::num [llength $objs]] \
            returned [::vmcp::json::num [llength $out]] \
            signals  [::vmcp::json::arr $out]]]
    return ok
}

# ------------------------------------------------------------------------------
# add_wave_signals
# params:
#   signals (list of strings, required)
# In batch mode there is no wave window; add_wave still records into the wave
# database (WDB) so the failure of one signal must not abort the rest.
# ------------------------------------------------------------------------------
proc ::vmcp::handlers::sim::wave {client_id req_id params} {
    if {![::vmcp::handlers::sim::_require_sim $client_id $req_id]} return
    if {![dict exists $params signals]} {
        ::vmcp::protocol::send_error $client_id $req_id \
            "BAD_PARAM" "Missing required param: signals (list)"
        return
    }
    set out [list]
    set added 0
    foreach sig [dict get $params signals] {
        if {[catch {add_wave $sig} err]} {
            lappend out [::vmcp::json::obj [list \
                signal $sig ok [::vmcp::json::bool 0] error $err]]
        } else {
            lappend out [::vmcp::json::obj [list \
                signal $sig ok [::vmcp::json::bool 1]]]
            incr added
        }
    }
    ::vmcp::protocol::send_result $client_id $req_id \
        [::vmcp::json::obj [list \
            added   [::vmcp::json::num $added] \
            results [::vmcp::json::arr $out]]]
    return ok
}

# ------------------------------------------------------------------------------
# get_sim_objects
# params:
#   scope  (string, optional, default "/")
#   filter (string, optional, default "all"): all|signals|ports|internal
#   limit  (int,    optional, default 200)
# ------------------------------------------------------------------------------
proc ::vmcp::handlers::sim::objects {client_id req_id params} {
    if {![::vmcp::handlers::sim::_require_sim $client_id $req_id]} return
    set scope  [expr {[dict exists $params scope]  ? [dict get $params scope]  : "/"}]
    set filter [expr {[dict exists $params filter] ? [dict get $params filter] : "all"}]
    set limit  [expr {[dict exists $params limit]  ? [dict get $params limit]  : 200}]

    set pattern [string trimright $scope "/"]/*
    set cmd [list get_objects]
    # xsim TYPE values: in_port / out_port / inout_port / reg / wire / ...
    switch -- $filter {
        all      {}
        signals  {}
        ports    { lappend cmd -filter {TYPE =~ *port*} }
        internal { lappend cmd -filter {TYPE !~ *port*} }
        default {
            ::vmcp::protocol::send_error $client_id $req_id \
                "BAD_PARAM" "Unknown filter '$filter' (all, signals, ports, internal)"
            return
        }
    }
    lappend cmd $pattern

    if {[catch {{*}$cmd} objs]} {
        ::vmcp::protocol::send_error $client_id $req_id \
            "QUERY_FAILED" "get_objects failed: $objs"
        return
    }

    set out [list]
    set n 0
    foreach o $objs {
        if {$n >= $limit} break
        set type ""
        catch { set type [get_property TYPE $o] }
        lappend out [::vmcp::json::obj [list name $o type $type]]
        incr n
    }
    ::vmcp::protocol::send_result $client_id $req_id \
        [::vmcp::json::obj [list \
            scope    $scope \
            filter   $filter \
            total    [::vmcp::json::num [llength $objs]] \
            returned [::vmcp::json::num [llength $out]] \
            objects  [::vmcp::json::arr $out]]]
    return ok
}

# ------------------------------------------------------------------------------
# get_scopes
# params:
#   parent (string, optional, default "/")
# ------------------------------------------------------------------------------
proc ::vmcp::handlers::sim::scopes {client_id req_id params} {
    if {![::vmcp::handlers::sim::_require_sim $client_id $req_id]} return
    set parent [expr {[dict exists $params parent] ? [dict get $params parent] : "/"}]
    set pattern [string trimright $parent "/"]/*
    if {[catch {get_scopes $pattern} scopes]} {
        ::vmcp::protocol::send_error $client_id $req_id \
            "QUERY_FAILED" "get_scopes failed: $scopes"
        return
    }
    set out [list]
    foreach s $scopes { lappend out "$s" }
    ::vmcp::protocol::send_result $client_id $req_id \
        [::vmcp::json::obj [list \
            parent $parent \
            count  [::vmcp::json::num [llength $scopes]] \
            scopes [::vmcp::json::arr $out]]]
    return ok
}

# ------------------------------------------------------------------------------
# set_sim_top
# params:
#   top     (string, required)
#   fileset (string, optional, default "sim_1")
# ------------------------------------------------------------------------------
proc ::vmcp::handlers::sim::set_top {client_id req_id params} {
    if {![dict exists $params top]} {
        ::vmcp::protocol::send_error $client_id $req_id \
            "BAD_PARAM" "Missing required param: top"
        return
    }
    set top     [dict get $params top]
    set fileset [expr {[dict exists $params fileset] ? [dict get $params fileset] : "sim_1"}]
    if {[catch {set_property top $top [get_filesets $fileset]} err]} {
        ::vmcp::protocol::send_error $client_id $req_id \
            "SET_TOP_FAILED" "set_property top failed: $err"
        return
    }
    ::vmcp::protocol::send_result $client_id $req_id \
        [::vmcp::json::obj [list top $top fileset $fileset]]
    return ok
}

# ------------------------------------------------------------------------------
# add_breakpoint — HDL source breakpoint (xsim add_bp <file> <line>).
# params:
#   file (string, required) — HDL source file path
#   line (int,    required)
# ------------------------------------------------------------------------------
proc ::vmcp::handlers::sim::bp_add {client_id req_id params} {
    if {![::vmcp::handlers::sim::_require_sim $client_id $req_id]} return
    if {![dict exists $params file] || ![dict exists $params line]} {
        ::vmcp::protocol::send_error $client_id $req_id \
            "BAD_PARAM" "Missing required params: file, line"
        return
    }
    set f [dict get $params file]
    set l [dict get $params line]
    if {[catch {add_bp $f $l} bp]} {
        ::vmcp::protocol::send_error $client_id $req_id \
            "BP_FAILED" "add_bp $f $l failed: $bp"
        return
    }
    ::vmcp::protocol::send_result $client_id $req_id \
        [::vmcp::json::obj [list \
            file $f \
            line [::vmcp::json::num $l] \
            bp   $bp]]
    return ok
}

# ------------------------------------------------------------------------------
# remove_breakpoints — removes ALL breakpoints.
# ------------------------------------------------------------------------------
proc ::vmcp::handlers::sim::bp_remove {client_id req_id params} {
    if {![::vmcp::handlers::sim::_require_sim $client_id $req_id]} return
    if {[catch {remove_bps -all} err]} {
        ::vmcp::protocol::send_error $client_id $req_id \
            "BP_FAILED" "remove_bps -all failed: $err"
        return
    }
    ::vmcp::protocol::send_result $client_id $req_id \
        [::vmcp::json::obj [list removed_all [::vmcp::json::bool 1]]]
    return ok
}

# ------------------------------------------------------------------------------
# Registration.
# ------------------------------------------------------------------------------
::vmcp::dispatcher::register launch_simulation    ::vmcp::handlers::sim::launch
::vmcp::dispatcher::register close_simulation     ::vmcp::handlers::sim::close_sim_h
::vmcp::dispatcher::register restart_simulation   ::vmcp::handlers::sim::restart
::vmcp::dispatcher::register run_simulation       ::vmcp::handlers::sim::run
::vmcp::dispatcher::register step_simulation      ::vmcp::handlers::sim::step_h
::vmcp::dispatcher::register get_simulation_time  ::vmcp::handlers::sim::time_h
::vmcp::dispatcher::register get_signal_value     ::vmcp::handlers::sim::value
::vmcp::dispatcher::register get_signal_values    ::vmcp::handlers::sim::values
::vmcp::dispatcher::register add_wave_signals     ::vmcp::handlers::sim::wave
::vmcp::dispatcher::register get_sim_objects      ::vmcp::handlers::sim::objects
::vmcp::dispatcher::register get_sim_scopes       ::vmcp::handlers::sim::scopes
::vmcp::dispatcher::register set_sim_top          ::vmcp::handlers::sim::set_top
::vmcp::dispatcher::register add_breakpoint       ::vmcp::handlers::sim::bp_add
::vmcp::dispatcher::register remove_breakpoints   ::vmcp::handlers::sim::bp_remove
