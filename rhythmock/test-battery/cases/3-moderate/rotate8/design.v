// Rotates d left by sh places (0 to 7): bits that leave on the left come back on the right.
module rotate8(input [7:0] d, input [2:0] sh, output [7:0] y);
  wire [15:0] twice = {d, d};
  assign y = twice[15 - sh -: 8];
endmodule
