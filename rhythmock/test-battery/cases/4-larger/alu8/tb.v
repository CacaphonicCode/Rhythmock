`timescale 1ns/1ps
// Self-checking testbench: synchronous reset, then 400 clock cycles of random
// inputs (fixed seed, so every run is the same); a reference model here is compared
// with the design after every rising clock edge. Prints PASS or FAIL.
module tb;
  reg clk, rst;
  reg [7:0] a, b; reg [1:0] op; wire [7:0] y; wire zero; reg [7:0] m; reg mz;
  integer i, errors, checks, seed;
  alu8 dut(.clk(clk), .rst(rst), .a(a), .b(b), .op(op), .y(y), .zero(zero));
  task tick; begin #5 clk = 1; #5 clk = 0; end endtask
  initial begin
    errors = 0; checks = 0; seed = 1;
    clk = 0; rst = 1;
    a = 0; b = 0; op = 0; if (0 % 5 == 0) b = a;
    tick;
    m = 0; mz = 0;
    rst = 0;
    for (i = 0; i < 400; i = i + 1) begin
      // inputs change while the clock is low; rst is raised now and then
      rst = ($random(seed) % 23) == 0;
      a = $random(seed); b = $random(seed); op = $random(seed); if ($random(seed) % 5 == 0) b = a;
      #1;
      if (rst) begin
        m = 0; mz = 0;
      end else begin
        m = op == 0 ? a + b : op == 1 ? a + (~b) + 1 : op == 2 ? a & b : a ^ b;
        mz = (m == 0);
      end
      tick;
      checks = checks + 1;
      if ({y, zero} !== {m, mz}) begin
        errors = errors + 1;
        if (errors <= 10) $display("FAIL at cycle %0d: y=%d expected %d", y, m, "", i);
      end
    end
    if (errors == 0) $display("PASS %0d checks", checks);
    else $display("FAIL %0d of %0d checks", errors, checks);
    $finish;
  end
endmodule
