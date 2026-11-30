// 8-bit parity: odd is 1 when an odd number of the bits of d are 1.
module parity8(input [7:0] d, output odd);
  assign odd = ^d;
endmodule
