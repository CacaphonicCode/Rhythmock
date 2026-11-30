// 4-bit unsigned comparator: eq, lt (a < b) and gt (a > b).
module comparator4(input [3:0] a, input [3:0] b, output eq, output lt, output gt);
  assign eq = (a == b);
  assign lt = (a < b);
  assign gt = (a > b);
endmodule
