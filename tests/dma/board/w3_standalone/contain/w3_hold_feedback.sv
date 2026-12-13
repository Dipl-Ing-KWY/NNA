// Model only. These are independent, already sampled actuator observations.
// This circuit cannot stop a physical CPU, fence a bus, or cancel a write.
`default_nettype none
module w3_hold_feedback (
    input wire clk_ref, por_n, isolate_req,
    input wire [7:0] epoch, feedback_epoch,
    input wire blocked, both_held, masters_held, empty,
    output logic qualified
);
    wire [3:0] evidence = {blocked,both_held,masters_held,empty};
    wire known_id = (^epoch === 1'b0) || (^epoch === 1'b1);
    logic [7:0] baseline_id;
    logic requested;
    wire credible = known_id && (epoch != 8'd0) && (epoch === baseline_id) && (feedback_epoch === epoch);
    logic clean, revoked;
    logic [1:0] streak;
    always_ff @(posedge clk_ref or negedge por_n) begin
        if (!por_n) begin
            baseline_id <= 0;
            requested <= 0;
            clean <= 0;
            revoked <= 0;
            qualified <= 0;
            streak <= 0;
        end else if (isolate_req === 1'b0) begin
            // A sample from before the request must not count towards it.
            baseline_id <= epoch;
            clean <= (evidence === 4'b0000);
            streak <= 0;
            qualified <= 0;
            if (requested) revoked <= 1;
        end else if (isolate_req !== 1'b1 || revoked || !clean || !credible) begin
            qualified <= 0;
            revoked <= 1;
            streak <= 0;
        end else begin
            requested <= 1;
            if (evidence !== 4'b1111) begin
                streak <= 0;
                if (qualified) revoked <= 1;
                qualified <= 0;
            end else if (streak == 2) begin
                qualified <= 1;
            end else begin
                streak <= streak + 1'b1;
            end
        end
    end
endmodule
`default_nettype wire
