`timescale 1ns/1ps
// Independent unit criteria for w3_hold_feedback (model-only sampled inputs):
// 1) qualified can rise only when isolate_req=1, epoch is known/nonzero and
//    feedback_epoch exactly matches, after an idle all-low clean sample;
// 2) blocked, both_held, masters_held and empty must all be exactly 1 for
//    three consecutive clk_ref samples; any missing/X sample clears the streak;
// 3) old-high evidence, bad/X epoch identity, or isolate_req X is fail closed;
// 4) once qualified, any one of the four feedback bits dropping or becoming X
//    clears qualified and permanently revokes it until asynchronous POR;
// 5) POR assertion clears qualification/revocation, but a fresh generation
//    still needs an idle all-low sample before its request; a request held
//    across POR is not treated as a fresh clean generation. These checks
//    cover only four-state RTL behavior, not physical actuation or CDC.
module tb_w3_hold_feedback;
    logic clk_ref = 0;
    always #5 clk_ref = ~clk_ref;

    logic por_n, isolate_req;
    logic [7:0] epoch, feedback_epoch;
    logic blocked, both_held, masters_held, empty;
    wire qualified;
    integer failures = 0;
    integer i;

    w3_hold_feedback dut (.*);

    task automatic tick;
        begin @(posedge clk_ref); #1; end
    endtask

    task automatic set_good;
        begin blocked = 1; both_held = 1; masters_held = 1; empty = 1; end
    endtask

    task automatic set_low;
        begin blocked = 0; both_held = 0; masters_held = 0; empty = 0; end
    endtask

    task automatic clear_idle;
        begin
            isolate_req = 0;
            set_low();
            epoch = 8'h2a;
            feedback_epoch = 8'h2a;
            tick();
        end
    endtask

    task automatic request_good;
        begin isolate_req = 1; set_good(); end
    endtask

    task automatic ack_three;
        begin
            tick();
            if (qualified !== 1'b0) failures = failures + 1;
            tick();
            if (qualified !== 1'b0) failures = failures + 1;
            tick();
            if (qualified !== 1'b1) failures = failures + 1;
        end
    endtask

    task automatic mark(input string name, input logic pass);
        begin
            if (pass !== 1'b1) failures = failures + 1;
            $display("CASE|%s|%s|qualified=%b", name, pass === 1'b1 ? "PASS" : "FAIL", qualified);
        end
    endtask

    task automatic reset_dut;
        begin
            por_n = 0; isolate_req = 0; epoch = 8'h2a; feedback_epoch = 8'h2a;
            set_low();
            #1;
            if (qualified !== 1'b0) failures = failures + 1;
            repeat (2) tick();
            por_n = 1;
            tick();
        end
    endtask

    task automatic make_missing(input integer which);
        begin
            set_good();
            case (which)
                0: blocked = 0;
                1: both_held = 0;
                2: masters_held = 0;
                3: empty = 0;
            endcase
        end
    endtask

    task automatic make_unknown(input integer which);
        begin
            set_good();
            case (which)
                0: blocked = 1'bx;
                1: both_held = 1'bx;
                2: masters_held = 1'bx;
                3: empty = 1'bx;
            endcase
        end
    endtask

    task automatic restore_field(input integer which);
        begin
            case (which)
                0: blocked = 1;
                1: both_held = 1;
                2: masters_held = 1;
                3: empty = 1;
            endcase
        end
    endtask

    task automatic drop_field(input integer which);
        begin
            set_good();
            case (which)
                0: blocked = 0;
                1: both_held = 0;
                2: masters_held = 0;
                3: empty = 0;
            endcase
        end
    endtask

    initial begin
        reset_dut();

        clear_idle(); request_good(); ack_three();
        mark("all_four_three_consecutive_samples", qualified === 1'b1);

        for (i = 0; i < 4; i = i + 1) begin
            reset_dut(); clear_idle(); isolate_req = 1; make_missing(i); repeat (5) tick();
            if (qualified !== 1'b0) failures = failures + 1;
            set_good(); ack_three();
            case (i)
                0: mark("missing_blocked", qualified === 1'b1);
                1: mark("missing_both_held", qualified === 1'b1);
                2: mark("missing_masters_held", qualified === 1'b1);
                3: mark("missing_empty", qualified === 1'b1);
            endcase
        end

        for (i = 0; i < 4; i = i + 1) begin
            reset_dut(); clear_idle(); request_good(); repeat (2) tick();
            make_missing(i); tick(); restore_field(i);
            repeat (2) tick();
            if (qualified !== 1'b0) failures = failures + 1;
            tick();
            case (i)
                0: mark("streak_cleared_blocked", qualified === 1'b1);
                1: mark("streak_cleared_both_held", qualified === 1'b1);
                2: mark("streak_cleared_masters_held", qualified === 1'b1);
                3: mark("streak_cleared_empty", qualified === 1'b1);
            endcase
        end

        for (i = 0; i < 4; i = i + 1) begin
            reset_dut(); clear_idle(); request_good(); make_unknown(i); tick();
            if (qualified !== 1'b0) failures = failures + 1;
            set_good(); ack_three();
            case (i)
                0: mark("unknown_blocked_not_qualified", qualified === 1'b1);
                1: mark("unknown_both_held_not_qualified", qualified === 1'b1);
                2: mark("unknown_masters_held_not_qualified", qualified === 1'b1);
                3: mark("unknown_empty_not_qualified", qualified === 1'b1);
            endcase
        end

        reset_dut();
        isolate_req = 0; set_good(); tick();
        request_good(); repeat (5) tick();
        mark("stale_high_before_idle_clean_rejected", qualified === 1'b0);

        reset_dut(); clear_idle(); request_good(); feedback_epoch = 8'h2b; repeat (5) tick();
        feedback_epoch = epoch; set_good(); repeat (5) tick();
        mark("wrong_feedback_epoch_sticky", qualified === 1'b0);

        reset_dut(); clear_idle(); request_good();
        epoch = 8'h2b; feedback_epoch = 8'h2b; repeat (5) tick();
        mark("request_cannot_switch_to_new_epoch", qualified === 1'b0);

        reset_dut(); clear_idle(); request_good(); epoch = 8'hxx; repeat (5) tick();
        epoch = 8'h2a; repeat (5) tick();
        mark("unknown_epoch_sticky", qualified === 1'b0);

        reset_dut(); clear_idle(); request_good(); feedback_epoch = 8'hxx; repeat (5) tick();
        feedback_epoch = 8'h2a; repeat (5) tick();
        mark("unknown_feedback_epoch_sticky", qualified === 1'b0);

        reset_dut(); clear_idle(); isolate_req = 1'bx; set_good(); repeat (5) tick();
        isolate_req = 1; repeat (5) tick();
        mark("unknown_request_sticky", qualified === 1'b0);

        reset_dut(); clear_idle(); request_good(); tick();
        isolate_req = 0; set_low(); tick();
        request_good(); repeat (5) tick();
        mark("cancelled_request_cannot_requalify", qualified === 1'b0);

        for (i = 0; i < 4; i = i + 1) begin
            reset_dut(); clear_idle(); request_good(); ack_three();
            drop_field(i); tick();
            if (qualified !== 1'b0) failures = failures + 1;
            set_good(); repeat (5) tick();
            case (i)
                0: mark("drop_blocked_revokes", qualified === 1'b0);
                1: mark("drop_both_held_revokes", qualified === 1'b0);
                2: mark("drop_masters_held_revokes", qualified === 1'b0);
                3: mark("drop_empty_revokes", qualified === 1'b0);
            endcase
        end

        reset_dut(); clear_idle(); request_good(); ack_three();
        por_n = 0; #1;
        if (qualified !== 1'b0) failures = failures + 1;
        mark("por_clears_qualified", qualified === 1'b0);
        isolate_req = 0; set_low();
        repeat (2) tick(); por_n = 1; tick();
        clear_idle(); request_good(); ack_three();
        mark("por_allows_new_clean_generation", qualified === 1'b1);

        reset_dut();
        isolate_req = 0; blocked = 1; tick();
        request_good(); repeat (5) tick();
        if (qualified !== 1'b0) failures = failures + 1;
        por_n = 0; #1;
        isolate_req = 0; set_low();
        repeat (2) tick(); por_n = 1; tick();
        clear_idle(); request_good(); ack_three();
        mark("por_clears_revocation", qualified === 1'b1);

        reset_dut(); clear_idle(); request_good(); ack_three();
        isolate_req = 0; tick();
        if (qualified !== 1'b0) failures = failures + 1;
        isolate_req = 1; set_good(); repeat (5) tick();
        mark("request_drop_revokes_until_por", qualified === 1'b0);

        if (failures != 0) $fatal(1, "w3_hold_feedback failures=%0d", failures);
        $display("HOLD_FEEDBACK_OK");
        $finish;
    end
endmodule
