// 8-bit ALU: op 0 adds, 1 subtracts (a - b), 2 is AND, 3 is XOR. The result y and
// the flag zero (result is 0) are stored at each rising clock edge. rst = 1 clears them.
module alu8(input clk, input rst, input [7:0] a, input [7:0] b, input [1:0] op,
            output reg [7:0] y, output reg zero);
  reg [7:0] r;
  always @(*)
    case (op)
      2'b00: r = a + b;
      2'b01: r = a - b;
      2'b10: r = a & b;
      default: r = a ^ b;
    endcase
  always @(posedge clk)
    if (rst) begin y <= 8'd0; zero <= 1'b0; end
    else begin y <= r; zero <= (r == 8'd0); end
endmodule
