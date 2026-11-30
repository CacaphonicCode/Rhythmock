// A small controller: IDLE waits for go; then steps through states A, B, C, D as set
// by mode and stop; done is 1 for one cycle after D. busy is 1 outside IDLE.
module fsm(input clk, input rst, input go, input stop, input [1:0] mode, output reg [2:0] state, output busy, output reg done);
  localparam IDLE=0, A=1, B=2, C=3, D=4;
  always @(posedge clk)
    if (rst) begin state <= IDLE; done <= 0; end
    else begin
      done <= 0;
      case (state)
        IDLE: if (go) state <= A;
        A: state <= mode[0] ? B : C;
        B: if (stop) state <= IDLE; else state <= C;
        C: state <= mode[1] ? D : A;
        D: begin state <= IDLE; done <= 1; end
        default: state <= IDLE;
      endcase
    end
  assign busy = state != 0;
endmodule
