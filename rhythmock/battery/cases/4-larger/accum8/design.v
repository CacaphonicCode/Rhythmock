// 8-bit accumulator: while en is 1, adds d to acc at each rising clock edge; carry
// is the carry out of that addition (kept until the next one). rst = 1 clears both.
module accum8(input clk, input rst, input en, input [7:0] d, output reg [7:0] acc, output reg carry);
  always @(posedge clk)
    if (rst) begin acc <= 8'd0; carry <= 1'b0; end
    else if (en) {carry, acc} <= acc + d;
endmodule
