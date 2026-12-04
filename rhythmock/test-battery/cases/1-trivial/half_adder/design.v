// Half adder: adds two bits; s is the sum bit, c the carry.
module half_adder(input a, input b, output s, output c);
  assign s = a ^ b;
  assign c = a & b;
endmodule
