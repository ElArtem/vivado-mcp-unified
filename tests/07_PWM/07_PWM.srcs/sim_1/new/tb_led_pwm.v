`timescale 1ns / 1ps
//////////////////////////////////////////////////////////////////////////////////
// Company: 
// Engineer: 
// 
// Create Date: 23.04.2026 15:20:11
// Design Name: 
// Module Name: tb_led_pwm
// Project Name: 
// Target Devices: 
// Tool Versions: 
// Description: 
// 
// Dependencies: 
// 
// Revision:
// Revision 0.01 - File Created
// Additional Comments:
// 
//////////////////////////////////////////////////////////////////////////////////


module tb_led_pwm(

    );
    localparam integer TB_CNT_10MS = 20;
    localparam integer TB_OFFSET   = 2;

    reg clk;
    reg rst_n;
    wire led;

    integer cycle_cnt;
    integer high_cnt;
    integer period_idx;
    integer prev_high_cnt;
    integer direction; // 1: вверх, -1: вниз
    integer trend_changes;

    led_pwm #(
        .CNT_10MS(TB_CNT_10MS),
        .OFFSET(TB_OFFSET)
    ) dut (
        .clk(clk),
        .rst_n(rst_n),
        .led(led)
    );

    // 100 MHz тактирование (10 ns период)
    initial clk = 1'b0;
    always #5 clk = ~clk;

    initial begin
        rst_n         = 1'b0;
        cycle_cnt     = 0;
        high_cnt      = 0;
        period_idx    = 0;
        prev_high_cnt = -1;
        direction     = 0;
        trend_changes = 0;

        #50;
        rst_n = 1'b1;

        // Достаточно для нескольких циклов "дыхания"
        #(10 * TB_CNT_10MS * 40);

        if (trend_changes < 2) begin
            $error("Breathing trend changes are too few: %0d", trend_changes);
            $finish;
        end

        $display("TB PASSED: detected %0d breathing direction changes", trend_changes);
        $finish;
    end

    // Считаем количество '1' на LED в каждом PWM-периоде
    always @(posedge clk) begin
        if (!rst_n) begin
            cycle_cnt <= 0;
            high_cnt  <= 0;
        end else begin
            cycle_cnt <= cycle_cnt + 1;
            if (led)
                high_cnt <= high_cnt + 1;

            if (cycle_cnt == TB_CNT_10MS - 1) begin
                period_idx <= period_idx + 1;
                $display("period=%0d high_cnt=%0d led=%b cnt_pwm=%0d inc=%b",
                         period_idx, high_cnt, led, dut.cnt_pwm, dut.inc_flag);

                if (prev_high_cnt >= 0) begin
                    if (high_cnt > prev_high_cnt) begin
                        if (direction == -1)
                            trend_changes <= trend_changes + 1;
                        direction <= 1;
                    end else if (high_cnt < prev_high_cnt) begin
                        if (direction == 1)
                            trend_changes <= trend_changes + 1;
                        direction <= -1;
                    end
                end

                prev_high_cnt <= high_cnt;
                cycle_cnt <= 0;
                high_cnt  <= 0;
            end
        end
    end

endmodule
