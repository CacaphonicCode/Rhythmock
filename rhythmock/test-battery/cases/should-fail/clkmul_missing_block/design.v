// A counter that runs on a clock four times faster than its input clock. The fast clock
// comes from ANALOG_PLL, a phase-locked loop: an analog block.
module clkmul (
    input  wire       clk,
    input  wire       rst,
    output reg  [3:0] count
);
    wire fast_clk;

    ANALOG_PLL #(.MULT(4)) pll (
        .ref_clk(clk),
        .out_clk(fast_clk)
    );

    always @(posedge fast_clk)
        if (rst) count <= 4'd0;
        else     count <= count + 4'd1;
endmodule
