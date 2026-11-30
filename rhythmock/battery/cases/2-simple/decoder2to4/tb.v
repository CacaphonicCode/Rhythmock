`timescale 1ns/1ps
// Self-checking testbench: tries every input combination and compares with a
// reference written differently from the design. Prints PASS or FAIL.
module tb;
  reg [1:0] a; reg en; wire [3:0] y;
  integer i, errors, checks;
  decoder2to4 dut(.a(a), .en(en), .y(y));
  initial begin
    errors = 0; checks = 0;
    for (i = 0; i < 8; i = i + 1) begin
      {en, a} = i[2:0];
      #1;
      checks = checks + 1;
      if (y !== (en ? (4'b1 << a) : 4'b0)) begin
        errors = errors + 1;
        if (errors <= 10) $display("FAIL at en=%b a=%d", en, a);
      end
    end
    if (errors == 0) $display("PASS %0d checks", checks);
    else $display("FAIL %0d of %0d checks", errors, checks);
    $finish;
  end
endmodule
