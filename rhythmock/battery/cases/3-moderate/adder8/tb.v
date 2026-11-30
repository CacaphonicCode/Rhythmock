`timescale 1ns/1ps
// Self-checking testbench: tries every input combination and compares with a
// reference written differently from the design. Prints PASS or FAIL.
module tb;
  reg [7:0] a, b; reg cin; wire [7:0] sum; wire cout;
  integer i, errors, checks;
  adder8 dut(.a(a), .b(b), .cin(cin), .sum(sum), .cout(cout));
  initial begin
    errors = 0; checks = 0;
    for (i = 0; i < 131072; i = i + 1) begin
      {cin, a, b} = i[16:0];
      #1;
      checks = checks + 1;
      if ({cout, sum} !== a + b + cin) begin
        errors = errors + 1;
        if (errors <= 10) $display("FAIL at a=%d b=%d cin=%b", a, b, cin);
      end
    end
    if (errors == 0) $display("PASS %0d checks", checks);
    else $display("FAIL %0d of %0d checks", errors, checks);
    $finish;
  end
endmodule
