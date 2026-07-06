// Chapter 13 — async FIFO across two clock domains (100/200 MHz) + 2 ILA cores.
// Board: A7-LITE, xc7a100tfgg484-2. Top has exactly two external ports.
module fifo_test(
    input clk ,
    input rst_n
);
localparam CNT_MAX = 200-1;
wire  rst = ~rst_n;
wire  locked;
wire  fifo_rst;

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

dc_fifo dc_fifo (
    .rst(!locked),
    .wr_clk(wr_clk), .rd_clk(rd_clk),
    .din(din), .wr_en(wr_en), .rd_en(rd_en),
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
    .probe0(wr_en),
    .probe1(din)
);

ila_fifo ila_rd_clk (
    .clk(rd_clk),
    .probe0(rd_en),
    .probe1(dout)
);
endmodule
