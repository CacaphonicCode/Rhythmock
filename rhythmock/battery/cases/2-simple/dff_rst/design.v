// D flip-flop: q takes d at every rising clock edge; rst = 1 at the edge makes q 0.
module dff_rst(input clk, input rst, input d, output reg q);
  always @(posedge clk)
    if (rst) q <= 1'b0;
    else q <= d;
endmodule
