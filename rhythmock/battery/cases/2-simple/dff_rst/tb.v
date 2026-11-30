`timescale 1ns/1ps
// Self-checking testbench: synchronous reset, then 100 clock cycles of random
// inputs (fixed seed, so every run is the same); a reference model here is compared
// with the design after every rising clock edge. Prints PASS or FAIL.
module tb;
  reg clk, rst;
  reg d; wire q; reg m;
  integer i, errors, checks, seed;
  dff_rst dut(.clk(clk), .rst(rst), .d(d), .q(q));
  task tick; begin #5 clk = 1; #5 clk = 0; end endtask
  initial begin
    errors = 0; checks = 0; seed = 1;
    clk = 0; rst = 1;
    d = 0;
    tick;
    m = 0;
    rst = 0;
    for (i = 0; i < 100; i = i + 1) begin
      // inputs change while the clock is low; rst is raised now and then
      rst = ($random(seed) % 23) == 0;
      d = $random(seed);
      #1;
      if (rst) begin
        m = 0;
      end else begin
        m = d;
      end
      tick;
      checks = checks + 1;
      if (q !== m) begin
        errors = errors + 1;
        if (errors <= 10) $display("FAIL at cycle %0d: q=%b expected %b", q, m, "", i);
      end
    end
    if (errors == 0) $display("PASS %0d checks", checks);
    else $display("FAIL %0d of %0d checks", errors, checks);
    $finish;
  end
endmodule
