// 2-input NAND: y is 0 only when both inputs are 1.
module nand2(input a, input b, output y);
  assign y = ~(a & b);
endmodule
