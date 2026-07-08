// ============================================================
// Module: uart_tx  (mirror of tests/09_UART, chapter 9)
// UART (RS-232) transmitter, 8N1.
//   SYS_FRENCY  - clock frequency (Hz)
//   BAUD_FRENCY - baud rate (bit/s)
// ============================================================
module uart_tx #(
    parameter SYS_FRENCY  = 50_000_000,
    parameter BAUD_FRENCY = 38400
)(
    input            clk,
    input            rst_n,
    input            send_en,
    input      [7:0] tx_data,
    output reg       tx_done,
    output reg       rs232_tx
);

localparam CNT_MAX = SYS_FRENCY / BAUD_FRENCY - 1;

reg [7:0] r_tx_data;

reg en_cnt;

// One pending request while a byte is already in flight.
reg send_pending;
always @(posedge clk or negedge rst_n) begin
    if (!rst_n)
        send_pending <= 1'b0;
    else if (send_en && en_cnt)
        send_pending <= 1'b1;
    else if (tx_done)
        send_pending <= 1'b0;
end

always @(posedge clk or negedge rst_n) begin
    if (!rst_n)       r_tx_data <= 8'd0;
    else if (send_en) r_tx_data <= tx_data;
end

always @(posedge clk or negedge rst_n) begin
    if (!rst_n)                        en_cnt <= 1'b0;
    else if (send_en && !en_cnt)       en_cnt <= 1'b1;
    else if (tx_done && !send_pending) en_cnt <= 1'b0;
end

reg [$clog2(CNT_MAX)-1:0] cnt;
always @(posedge clk or negedge rst_n) begin
    if (!rst_n)              cnt <= 'd0;
    else if (!en_cnt)        cnt <= 'd0;
    else if (cnt == CNT_MAX) cnt <= 'd0;
    else                     cnt <= cnt + 1'b1;
end

reg [3:0] bps_cnt;
always @(posedge clk or negedge rst_n) begin
    if (!rst_n)              bps_cnt <= 4'd0;
    else if (!en_cnt)        bps_cnt <= 4'd0;
    else if (cnt == CNT_MAX) bps_cnt <= bps_cnt + 1'b1;
end

always @(posedge clk or negedge rst_n) begin
    if (!rst_n)
        rs232_tx <= 1'b1;
    else if (en_cnt) begin
        case (bps_cnt)
            4'd0:    rs232_tx <= 1'b0;
            4'd1:    rs232_tx <= r_tx_data[0];
            4'd2:    rs232_tx <= r_tx_data[1];
            4'd3:    rs232_tx <= r_tx_data[2];
            4'd4:    rs232_tx <= r_tx_data[3];
            4'd5:    rs232_tx <= r_tx_data[4];
            4'd6:    rs232_tx <= r_tx_data[5];
            4'd7:    rs232_tx <= r_tx_data[6];
            4'd8:    rs232_tx <= r_tx_data[7];
            4'd9:    rs232_tx <= 1'b1;
            default: rs232_tx <= 1'b1;
        endcase
    end
    else rs232_tx <= 1'b1;
end

always @(posedge clk or negedge rst_n) begin
    if (!rst_n)
        tx_done <= 1'b0;
    else
        tx_done <= (bps_cnt == 4'd9) && (cnt == CNT_MAX);
end

endmodule
