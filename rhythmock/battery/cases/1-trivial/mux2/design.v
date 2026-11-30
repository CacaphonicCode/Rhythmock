// 2-to-1 multiplexer: y follows a when s is 0, b when s is 1.
module mux2(input a, input b, input s, output y);
  assign y = s ? b : a;
endmodule
