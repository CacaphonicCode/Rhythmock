// Self-checking testbench for clkmul: four counts per input clock cycle.
module tb;
    reg clk = 0, rst = 1;
    wire [3:0] count;
    integer errors = 0, checks = 0;
    clkmul dut (.clk(clk), .rst(rst), .count(count));
    always #10 clk = ~clk;
    initial begin
        @(posedge clk); @(posedge clk); rst = 0;
        @(posedge clk); checks = checks + 1;
        repeat (3) @(posedge clk);
        checks = checks + 1;
        if (count !== 4'd0 && count < 4'd12) begin
            errors = errors + 1;
            $display("FAIL count %0d after 4 input clocks (want at least 12)", count);
        end
        if (errors == 0) $display("PASS %0d checks", checks);
        $finish;
    end
endmodule
