// 4-bit counter: counts up by one at every rising clock edge while en is 1;
// rst = 1 at an edge sets it to 0. tc is 1 while the count is 15.
module counter4(input clk, input rst, input en, output reg [3:0] q, output tc);
  always @(posedge clk)
    if (rst) q <= 4'd0;
    else if (en) q <= q + 4'd1;
  assign tc = &q;
endmodule
