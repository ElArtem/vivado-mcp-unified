// ============================================================
// Module: uart_rx  (mirror of tests/09_UART, chapter 9)
// UART (RS-232) receiver, 8N1.
//   SYS_FRENCY  - clock frequency (Hz)
//   BAUD_FRENCY - baud rate (bit/s)
// ============================================================
module uart_rx #(
    parameter SYS_FRENCY  = 50_000_000,
    parameter BAUD_FRENCY = 38400
)(
    input            clk,
    input            rst_n,
    input            rs232_rx,
    output reg       rx_done,
    output reg [7:0] rx_data
);

localparam CNT_MAX = SYS_FRENCY / BAUD_FRENCY - 1;

// Double-flop synchronizer on the async RX input.
reg [1:0] rx_sync;
always @(posedge clk or negedge rst_n) begin
    if (!rst_n) rx_sync <= 2'b11;
    else        rx_sync <= {rx_sync[0], rs232_rx};
end
wire rx_s = rx_sync[1];

// Falling-edge (start bit) detection.
reg [1:0] rx_d;
always @(posedge clk or negedge rst_n) begin
    if (!rst_n) rx_d <= 2'b11;
    else        rx_d <= {rx_d[0], rx_s};
end
wire nedge = rx_d[1] & ~rx_d[0];

reg en_rx;

// Bit-period sample counter.
reg [$clog2(CNT_MAX)-1:0] cnt;
always @(posedge clk or negedge rst_n) begin
    if (!rst_n)              cnt <= 'd0;
    else if (!en_rx)         cnt <= 'd0;
    else if (cnt == CNT_MAX) cnt <= 'd0;
    else                     cnt <= cnt + 1'b1;
end

wire bps_vld = (cnt == CNT_MAX >> 1);

reg [3:0] bps_cnt;
always @(posedge clk or negedge rst_n) begin
    if (!rst_n)              bps_cnt <= 4'd0;
    else if (!en_rx)         bps_cnt <= 4'd0;
    else if (cnt == CNT_MAX) bps_cnt <= bps_cnt + 1'b1;
end

reg [9:0] rx_data_r;
always @(posedge clk or negedge rst_n) begin
    if (!rst_n)
        rx_data_r <= 10'h3ff;
    else if (en_rx && bps_vld)
        rx_data_r <= {rx_s, rx_data_r[9:1]};
end

wire rx_done_r = (cnt == CNT_MAX - (CNT_MAX >> 2)) && (bps_cnt == 4'd9);

always @(posedge clk or negedge rst_n) begin
    if (!rst_n)               en_rx <= 1'b0;
    else if (nedge && !en_rx) en_rx <= 1'b1;
    else if (rx_done_r)       en_rx <= 1'b0;
end

always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        rx_data <= 8'd0;
        rx_done <= 1'b0;
    end
    else if (rx_done_r) begin
        rx_done <= 1'b1;
        if (!rx_data_r[0] && rx_data_r[9])
            rx_data <= rx_data_r[8:1];
        else
            rx_data <= 8'd0;
    end
    else begin
        rx_done <= 1'b0;
        rx_data <= rx_data;
    end
end

endmodule
