# ==============================================================================
# vivado-mcp-unified :: handlers/project_ext.tcl
# ------------------------------------------------------------------------------
# Project handlers added on top of the donor set (project.tcl):
#   - create_project    create a new .xpr project
#   - add_sources       add HDL/sim source files to a fileset
#   - open_checkpoint   open a .dcp design checkpoint
# ==============================================================================

namespace eval ::vmcp::handlers::project_ext {}

# ------------------------------------------------------------------------------
# create_project
# params:
#   name      (string, required) — project name
#   directory (string, required) — directory to create the project in
#   part      (string, optional) — target part, e.g. xc7a35tcpg236-1
#   force     (bool,   optional, default false) — overwrite existing project
# ------------------------------------------------------------------------------
proc ::vmcp::handlers::project_ext::create {client_id req_id params} {
    foreach k {name directory} {
        if {![dict exists $params $k]} {
            ::vmcp::protocol::send_error $client_id $req_id \
                "INVALID_PARAMS" "Missing '$k' parameter"
            return
        }
    }
    set name [dict get $params name]
    set dir  [dict get $params directory]
    set force 0
    if {[dict exists $params force] && \
        [string is true -strict [dict get $params force]]} { set force 1 }

    # Refuse to silently discard an open project.
    if {[catch {current_project} cp] == 0 && $cp ne "" && !$force} {
        ::vmcp::protocol::send_error $client_id $req_id \
            "PROJECT_OPEN" \
            "A project is already open: $cp. Close it first or pass force=true."
        return
    }
    catch {close_project -quiet}

    set cmd [list create_project $name $dir]
    if {[dict exists $params part]} { lappend cmd -part [dict get $params part] }
    if {$force} { lappend cmd -force }

    if {[catch {eval $cmd} err opts]} {
        ::vmcp::protocol::send_error $client_id $req_id \
            "VIVADO_ERROR" "create_project failed: $err" \
            [dict get $opts -errorinfo]
        return
    }
    ::vmcp::protocol::send_result $client_id $req_id \
        [::vmcp::handlers::project::_gather_info]
    return ok
}

# ------------------------------------------------------------------------------
# add_sources
# params:
#   files   (array of strings, required) — paths to HDL/sim/mem files
#   fileset (string, optional) — target fileset (default current source fileset)
#   update_compile_order (bool, optional, default true)
# ------------------------------------------------------------------------------
proc ::vmcp::handlers::project_ext::add_sources {client_id req_id params} {
    if {[catch {current_project} cp]} {
        ::vmcp::protocol::send_error $client_id $req_id \
            "NO_PROJECT" "No open project"
        return
    }
    if {![dict exists $params files]} {
        ::vmcp::protocol::send_error $client_id $req_id \
            "INVALID_PARAMS" "Missing 'files' parameter (array of paths)"
        return
    }
    set files [dict get $params files]
    if {[llength $files] == 0} {
        ::vmcp::protocol::send_error $client_id $req_id \
            "INVALID_PARAMS" "'files' is empty"
        return
    }
    set missing [list]
    foreach f $files {
        if {![file exists $f]} { lappend missing $f }
    }
    if {[llength $missing] > 0} {
        ::vmcp::protocol::send_error $client_id $req_id \
            "FILE_NOT_FOUND" "Files not found: [join $missing {, }]"
        return
    }

    set fs ""
    if {[dict exists $params fileset]} { set fs [dict get $params fileset] }
    if {$fs eq ""} {
        if {[catch {current_fileset} fs]} { set fs "sources_1" }
    }

    if {[catch {add_files -fileset $fs -norecurse $files} err opts]} {
        ::vmcp::protocol::send_error $client_id $req_id \
            "VIVADO_ERROR" "add_files failed: $err" \
            [dict get $opts -errorinfo]
        return
    }

    set uco 1
    if {[dict exists $params update_compile_order] && \
        ![string is true -strict [dict get $params update_compile_order]]} {
        set uco 0
    }
    if {$uco} { catch {update_compile_order -fileset $fs} }

    set top ""
    catch { set top [get_property top [current_fileset]] }

    set json_files [list]
    foreach f $files { lappend json_files $f }
    ::vmcp::protocol::send_result $client_id $req_id \
        [::vmcp::json::obj [list \
            fileset $fs \
            added   [::vmcp::json::num [llength $files]] \
            files   [::vmcp::json::arr $json_files] \
            top     $top]]
    return ok
}

# ------------------------------------------------------------------------------
# open_checkpoint
# params:
#   path (string, required) — path to the .dcp file
# ------------------------------------------------------------------------------
proc ::vmcp::handlers::project_ext::open_checkpoint {client_id req_id params} {
    if {![dict exists $params path]} {
        ::vmcp::protocol::send_error $client_id $req_id \
            "INVALID_PARAMS" "Missing 'path' parameter"
        return
    }
    set path [dict get $params path]
    if {![file exists $path]} {
        ::vmcp::protocol::send_error $client_id $req_id \
            "FILE_NOT_FOUND" "Checkpoint not found: $path"
        return
    }
    if {[catch {::open_checkpoint $path} err opts]} {
        ::vmcp::protocol::send_error $client_id $req_id \
            "VIVADO_ERROR" "open_checkpoint failed: $err" \
            [dict get $opts -errorinfo]
        return
    }
    set part ""
    set top  ""
    catch { set part [get_property PART [current_design]] }
    catch { set top  [get_property TOP  [current_design]] }
    ::vmcp::protocol::send_result $client_id $req_id \
        [::vmcp::json::obj [list \
            path   $path \
            opened [::vmcp::json::bool 1] \
            part   $part \
            top    $top]]
    return ok
}

# ------------------------------------------------------------------------------
# Registration.
# ------------------------------------------------------------------------------
::vmcp::dispatcher::register create_project   ::vmcp::handlers::project_ext::create
::vmcp::dispatcher::register add_sources      ::vmcp::handlers::project_ext::add_sources
::vmcp::dispatcher::register open_checkpoint  ::vmcp::handlers::project_ext::open_checkpoint
