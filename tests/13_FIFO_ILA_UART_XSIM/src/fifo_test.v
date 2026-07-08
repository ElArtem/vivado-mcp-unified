// Chapter 13 — async FIFO across two clock domains (100/200 MHz) + 2 ILA cores.
// Plus a VIO core (runtime monitor/control) and a JTAG-to-AXI master driving a
// BRAM (block design) — added purely as a live-test target for the MCP
// get_vio/set_vio and axi_read/axi_write tools. None of these debug cores add
// external ports on their own.
// Board: A7-LITE, xc7a100tfgg484-2.
//
// rs232_rx/rs232_tx belong to a UART loopback mirror (ported from
// tests/09_UART) added on purpose so the top level exposes a real external
// OUTPUT port (rs232_tx) — needed to exercise MCP tools that require output
// ports (set_output_delay, verify_io_placement, get_io_report, ...).
module fifo_test(
    input  clk ,
    input  rst_n,
    input  rs232_rx,
    output rs232_tx
);
localparam CNT_MAX = 200-1;
wire  locked;
wire  fifo_rst;

// VIO output probes (driven from the host with set_vio; init 0 => normal run):
//   vio_soft_rst - soft reset of the FIFO datapath ONLY (see dc_fifo .rst);
//                  deliberately NOT routed into the PLL reset, because the PLL
//                  output (wr_clk) also clocks the debug hub — resetting the
//                  PLL from a VIO would stop that clock and wedge JTAG/ILA
//                  arming ("core clock is slow", Labtools 27-1395).
//   vio_hold     - when 1, pauses FIFO writes (visible on the write ILA).
wire  vio_soft_rst;
wire  vio_hold;
wire  rst = ~rst_n;   // PLL reset: from the external rst_n only

// wr_clk domain
wire         wr_clk;
reg          wr_en;
wire [7:0]   din;
reg  [7:0]   wr_cnt;
wire         empty;
wire [7:0]   wr_data_count;
wire         wr_rst_busy;

// rd_clk domain
wire         rd_clk;
reg          rd_en;
wire [7:0]   dout;
reg  [7:0]   rd_cnt;
wire         full;
wire [7:0]   rd_data_count;
wire         rd_rst_busy;

// FIFO must be released on BOTH ports before any write/read is allowed,
// otherwise the first words are lost.
assign fifo_rst = wr_rst_busy | rd_rst_busy;

clock inst_clock (
    .clk_out1(wr_clk), .clk_out2(rd_clk),
    .reset(rst), .locked(locked),
    .clk_in1(clk)
);

// wr_en: deasserted at wr_cnt==CNT_MAX, asserted when FIFO drained (empty)
always @(posedge wr_clk or posedge fifo_rst) begin
    if (fifo_rst)             wr_en <= 1'b0;
    else if (wr_cnt==CNT_MAX) wr_en <= 1'b0;
    else if (empty)           wr_en <= 1'b1;
end

always @(posedge wr_clk or posedge fifo_rst) begin
    if (fifo_rst)   wr_cnt <= 0;
    else if (wr_en) wr_cnt <= (wr_cnt==CNT_MAX) ? 0 : wr_cnt + 1'b1;
    else            wr_cnt <= 0;
end

assign din = wr_cnt + 1'b1; // 1..200

// vio_hold gates the write-enable so the host can pause the burst at runtime.
wire wr_en_eff = wr_en & ~vio_hold;

dc_fifo dc_fifo (
    .rst(!locked | vio_soft_rst),   // soft reset clears the FIFO without touching the PLL/dbg_hub clock
    .wr_clk(wr_clk), .rd_clk(rd_clk),
    .din(din), .wr_en(wr_en_eff), .rd_en(rd_en),
    .dout(dout), .full(full), .empty(empty),
    .rd_data_count(rd_data_count), .wr_data_count(wr_data_count),
    .wr_rst_busy(wr_rst_busy), .rd_rst_busy(rd_rst_busy)
);

// rd_en: start only once the whole 200-word burst is in the FIFO,
// stop after 200 words are read out
always @(posedge rd_clk or posedge fifo_rst) begin
    if (fifo_rst)                rd_en <= 1'b0;
    else if (rd_data_count==200) rd_en <= 1'b1;
    else if (rd_cnt==CNT_MAX)    rd_en <= 1'b0;
end

always @(posedge rd_clk or posedge fifo_rst) begin
    if (fifo_rst)   rd_cnt <= 0;
    else if (rd_en) rd_cnt <= (rd_cnt==CNT_MAX) ? 0 : rd_cnt + 1'b1;
    else            rd_cnt <= 0;
end

// One ILA per clock domain — a single ILA cannot capture signals from a
// foreign domain without metastability.
ila_fifo ila_wr_clk (
    .clk(wr_clk),
    .probe0(wr_en_eff),
    .probe1(din)
);

ila_fifo ila_rd_clk (
    .clk(rd_clk),
    .probe0(rd_en),
    .probe1(dout)
);

// VIO — clocked by wr_clk (100 MHz). Inputs are observed with get_vio,
// outputs are driven with set_vio.
//   probe_in0  = wr_cnt [7:0]      probe_in1  = rd_cnt [7:0]
//   probe_in2  = {full, empty}     probe_out0 = vio_soft_rst
//   probe_out1 = vio_hold
vio_fifo vio_fifo (
    .clk(wr_clk),
    .probe_in0(wr_cnt),
    .probe_in1(rd_cnt),
    .probe_in2({full, empty}),
    .probe_out0(vio_soft_rst),
    .probe_out1(vio_hold)
);

// JTAG-to-AXI master -> AXI BRAM controller -> 8 KB dual-port BRAM,
// mapped at 0xC0000000 (range 0x2000). Clocked by wr_clk, held out of reset
// by rst_n. Exercise it with axi_write / axi_read against that base address.
axi_bram_bd_wrapper inst_axi_bram (
    .clock(wr_clk),
    .resetn(rst_n)
);

// UART loopback mirror. Clocked from wr_clk (a PLL output, 100 MHz) rather
// than the raw top clk: the top clk must feed the PLL CLKIN1 directly (ZHOLD
// compensation, DRC REQP-1712) and adding fabric fanout on it breaks that.
// Its only purpose is to give the top level a genuine external output
// (rs232_tx) plus an input (rs232_rx).
uart_loop #(
    .SYS_FRENCY (100_000_000),
    .BAUD_FRENCY(38400)
) inst_uart_loop (
    .clk     (wr_clk),
    .rst_n   (rst_n),
    .rs232_rx(rs232_rx),
    .rs232_tx(rs232_tx)
);
endmodule
