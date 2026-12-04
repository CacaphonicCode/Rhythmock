// 4-bit up/down counter: while en is 1, counts up at each rising clock edge when
// up is 1 and down when it is 0 (wrapping around); rst = 1 sets it to 0.
module updown4(input clk, input rst, input en, input up, output reg [3:0] q);
  always @(posedge clk)
    if (rst) q <= 4'd0;
    else if (en) q <= up ? q + 4'd1 : q - 4'd1;
endmodule
