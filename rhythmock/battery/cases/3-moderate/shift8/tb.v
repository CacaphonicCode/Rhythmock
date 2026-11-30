`timescale 1ns/1ps
// Self-checking testbench: synchronous reset, then 300 clock cycles of random
// inputs (fixed seed, so every run is the same); a reference model here is compared
// with the design after every rising clock edge. Prints PASS or FAIL.
module tb;
  reg clk, rst;
  reg load, dir, sin; reg [7:0] d; wire [7:0] q; wire sout; reg [7:0] m;
  integer i, errors, checks, seed;
  shift8 dut(.clk(clk), .rst(rst), .load(load), .dir(dir), .sin(sin), .d(d), .q(q), .sout(sout));
  task tick; begin #5 clk = 1; #5 clk = 0; end endtask
  initial begin
    errors = 0; checks = 0; seed = 1;
    clk = 0; rst = 1;
    {load, dir, sin, d} = 0; load = load & (0 % 4 == 0);
    tick;
    m = 0;
    rst = 0;
    for (i = 0; i < 300; i = i + 1) begin
      // inputs change while the clock is low; rst is raised now and then
      rst = ($random(seed) % 23) == 0;
      {load, dir, sin, d} = $random(seed); load = load & ($random(seed) % 4 == 0);
      #1;
      if (rst) begin
        m = 0;
      end else begin
        if (load) m = d; else if (dir) m = {m[6:0], sin}; else m = {sin, m[7:1]};
      end
      tick;
      checks = checks + 1;
      if ({q, sout} !== {m, dir ? m[7] : m[0]}) begin
        errors = errors + 1;
        if (errors <= 10) $display("FAIL at cycle %0d: q=%b expected %b", q, m, "", i);
      end
    end
    if (errors == 0) $display("PASS %0d checks", checks);
    else $display("FAIL %0d of %0d checks", errors, checks);
    $finish;
  end
endmodule
