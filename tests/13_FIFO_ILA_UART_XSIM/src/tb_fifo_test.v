`timescale 1ns / 1ps
// Self-checking testbench for fifo_test: verifies dout == 1..200 sequence
// while rd_en is active. Prints SELF-CHECK PASSED / FAILED to the sim log.
module tb_fifo_test();
reg clk;
reg rst_n;

// rs232_rx idle-high (UART line at rest); rs232_tx left open — the UART
// loopback mirror is exercised on hardware, the self-check below only cares
// about the FIFO datapath.
fifo_test fifo_test(
    .clk (clk),
    .rst_n(rst_n),
    .rs232_rx(1'b1),
    .rs232_tx()
);

// 50 MHz input clock
initial begin
    clk = 1;
    forever #10 clk = ~clk;
end

// hold reset for 20 top-level clock cycles
initial begin
    rst_n = 0;
    repeat(20) @(posedge clk);
    rst_n = 1;
end

// --- self-checker (hierarchical refs are fine in behavioral sim) ---------
integer expected_val;
integer errors = 0;
integer checked = 0;
reg rd_en_d = 0; // delayed rd_en: Standard (non-FWFT) FIFO has 1-cycle read latency

always @(posedge tb_fifo_test.fifo_test.rd_clk) begin
    rd_en_d <= tb_fifo_test.fifo_test.rd_en;
    if (rd_en_d) begin
        // expect the sequence 1..200; rd_cnt is one step ahead of dout
        expected_val = ((tb_fifo_test.fifo_test.rd_cnt == 0) ? 200
                                                             : tb_fifo_test.fifo_test.rd_cnt);
        checked = checked + 1;
        if (tb_fifo_test.fifo_test.dout !== expected_val) begin
            $display("[%0t] MISMATCH: expected %0d, got %0d", $time,
                     expected_val, tb_fifo_test.fifo_test.dout);
            errors = errors + 1;
        end
    end
end

initial begin
    #25000; // several full write->read cycles (~3.1 us each after PLL lock)
    if (checked == 0)
        $display("SELF-CHECK FAILED: no read cycles observed (rd_en never rose)");
    else if (errors == 0)
        $display("SELF-CHECK PASSED: %0d words checked, dout sequence matches din", checked);
    else
        $display("SELF-CHECK FAILED: %0d mismatches out of %0d words", errors, checked);
    $finish;
end
endmodule
