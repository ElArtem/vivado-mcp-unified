// ============================================================
// Module: uart_loop  (mirror of tests/09_UART, chapter 9)
// UART echo / loopback: every received byte on rs232_rx is
// immediately transmitted back on rs232_tx.
//   SYS_FRENCY  - clock frequency (Hz)
//   BAUD_FRENCY - baud rate (bit/s)
// ============================================================
module uart_loop #(
    parameter SYS_FRENCY  = 50_000_000,
    parameter BAUD_FRENCY = 38400
)(
    input  clk,
    input  rst_n,
    input  rs232_rx,
    output rs232_tx
);

wire       rx_done;
wire [7:0] rx_data;
wire       tx_done;

uart_rx #(
    .SYS_FRENCY  (SYS_FRENCY),
    .BAUD_FRENCY (BAUD_FRENCY)
) u_uart_rx (
    .clk      (clk),
    .rst_n    (rst_n),
    .rs232_rx (rs232_rx),
    .rx_done  (rx_done),
    .rx_data  (rx_data)
);

uart_tx #(
    .SYS_FRENCY  (SYS_FRENCY),
    .BAUD_FRENCY (BAUD_FRENCY)
) u_uart_tx (
    .clk      (clk),
    .rst_n    (rst_n),
    .send_en  (rx_done),
    .tx_data  (rx_data),
    .tx_done  (tx_done),
    .rs232_tx (rs232_tx)
);

endmodule
