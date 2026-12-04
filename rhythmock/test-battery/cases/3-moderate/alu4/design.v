// 4-bit ALU: op 0 adds, 1 subtracts (a - b), 2 is AND, 3 is OR; zero says y is 0.
module alu4(input [3:0] a, input [3:0] b, input [1:0] op, output reg [3:0] y, output zero);
  always @(*)
    case (op)
      2'd0: y = a + b;
      2'd1: y = a - b;
      2'd2: y = a & b;
      default: y = a | b;
    endcase
  assign zero = (y == 4'd0);
endmodule
