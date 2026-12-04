// 6 x 6 bit unsigned multiplier.
module mult6(input [5:0] a, input [5:0] b, output [11:0] p);
  assign p = a * b;
endmodule
