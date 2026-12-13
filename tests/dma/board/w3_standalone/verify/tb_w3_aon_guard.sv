`timescale 1ns/1ps
module tb_w3_aon_guard;
    logic clk_ref = 0;
    logic clk_run = 1;
    always begin
        #5;
        if (clk_run) clk_ref = ~clk_ref;
        else clk_ref = 0;
    end

    logic por_n, arm, precheck_ok, host_toggle, req_toggle;
    logic [7:0] epoch, event_epoch;
    logic [3:0] event_code;
    logic cpu_ok_async, safe_ack_async;
    wire ack_toggle, release_cpu, isolate_req;
    wire [2:0] stage;
    wire [3:0] reason;
    wire complete, contained, unknown;
    integer failures = 0;
    integer active_cycles = 0;
    integer hb_count = 0;
    logic auto_heartbeat = 0;
    integer k;

    w3_aon_guard #(
        .HOST_TICKS(24), .STAGE_TICKS(64), .TOTAL_TICKS(320), .ACK_TICKS(16)
    ) dut (
        .clk_ref, .por_n, .arm, .epoch, .precheck_ok, .host_toggle,
        .req_toggle, .event_epoch, .event_code, .ack_toggle,
        .cpu_ok_async, .safe_ack_async, .release_cpu, .isolate_req,
        .stage, .reason, .complete, .contained, .unknown
    );

    task automatic tick;
        begin @(posedge clk_ref); #1; if (release_cpu) active_cycles = active_cycles + 1; end
    endtask

    task automatic tick_with_auto_heartbeat;
        begin
            tick();
            if (auto_heartbeat) begin
                hb_count = hb_count + 1;
                if (hb_count >= 8) begin
                    @(negedge clk_ref); host_toggle = ~host_toggle; hb_count = 0;
                end
            end
        end
    endtask

    task automatic drive_defaults;
        begin
            por_n = 0; arm = 0; epoch = 8'h31; precheck_ok = 1;
            host_toggle = 0; req_toggle = 0; event_epoch = 8'h31; event_code = 0;
            cpu_ok_async = 1; safe_ack_async = 0; active_cycles = 0;
        end
    endtask

    task automatic cold_settle;
        begin
            drive_defaults();
            repeat (2) tick();
            por_n = 1;
            repeat (7) tick();
        end
    endtask

    task automatic start_valid;
        begin
            cold_settle();
            @(negedge clk_ref); arm = 1;
            tick();
            @(negedge clk_ref); arm = 0;
        end
    endtask

    task automatic pulse_host;
        begin @(negedge clk_ref); host_toggle = ~host_toggle; end
    endtask

    task automatic send_event(input logic [3:0] code, input logic [7:0] ep);
        logic toggle_target;
        begin
            if (($time % 10) != 0) @(negedge clk_ref);
            event_code = code; event_epoch = ep;
            req_toggle = ~req_toggle; toggle_target = req_toggle;
            repeat (3) begin
                if (auto_heartbeat) tick_with_auto_heartbeat();
                else tick();
            end
            if (ack_toggle !== toggle_target) begin
                $display("TB_ERROR event_ack code=%0d expected=%0d got=%0d", code, toggle_target, ack_toggle);
                failures = failures + 1;
            end
        end
    endtask

    task automatic feed_six;
        begin
            send_event(1, epoch); send_event(2, epoch); send_event(3, epoch);
            send_event(4, epoch); send_event(5, epoch); send_event(6, epoch);
        end
    endtask

    task automatic result_case(input string name, input logic pass);
        begin
            if (pass !== 1'b1) failures = failures + 1;
            $display("CASE|%s|%s|stage=%0d reason=%0d release=%0d isolate=%0d complete=%0d contained=%0d unknown=%0d ack=%0d active_cycles=%0d",
                name, pass ? "PASS" : "FAIL", stage, reason, release_cpu, isolate_req,
                complete, contained, unknown, ack_toggle, active_cycles);
        end
    endtask

    task automatic tick_with_heartbeat(input integer cycle_no);
        begin
            if ((cycle_no % 10) == 0) pulse_host();
            tick();
        end
    endtask

    initial begin
        drive_defaults();
        repeat (2) tick(); por_n = 1;

        // POR and pre-arm checks.
        arm = 1; tick(); arm = 0;
        result_case("arm_before_por_5", stage == 0 && reason == 1 && !release_cpu && isolate_req);

        drive_defaults(); repeat (2) tick(); por_n = 1;
        repeat (4) tick(); @(negedge clk_ref); arm = 1; tick(); arm = 0;
        result_case("arm_on_fifth_edge", stage == 0 && reason == 1 && !release_cpu && isolate_req);

        cold_settle(); precheck_ok = 0; @(negedge clk_ref); arm = 1; tick(); arm = 0;
        result_case("precheck_reject", stage == 0 && reason == 1 && !release_cpu && isolate_req);

        cold_settle(); epoch = 0; @(negedge clk_ref); arm = 1; tick(); arm = 0;
        result_case("zero_epoch_reject", stage == 0 && reason == 1 && !release_cpu && isolate_req);

        drive_defaults(); cpu_ok_async = 0; repeat (2) tick(); por_n = 1; repeat (7) tick();
        @(negedge clk_ref); arm = 1; tick(); arm = 0;
        result_case("cpu_unhealthy_at_arm", stage == 0 && reason == 1 && !release_cpu && isolate_req);

        drive_defaults(); safe_ack_async = 1; repeat (2) tick(); por_n = 1; repeat (7) tick();
        @(negedge clk_ref); arm = 1; tick(); arm = 0; tick();
        result_case("old_safe_ack_at_arm", stage == 0 && reason == 1 && unknown && !release_cpu && isolate_req);

        cold_settle(); epoch = 8'hxx; @(negedge clk_ref); arm = 1; tick(); arm = 0;
        result_case("unknown_epoch_prearm", stage == 0 && reason == 1 && !release_cpu && isolate_req);

        start_valid(); epoch = 8'hxx; tick();
        result_case("unknown_epoch_active", stage == 1 && reason == 2 && !release_cpu && isolate_req);

        start_valid(); arm = 1'bx; tick();
        result_case("unknown_arm_active", stage == 1 && reason == 6 && !release_cpu && isolate_req);

        start_valid();
        result_case("valid_arm", stage == 1 && reason == 0 && release_cpu && !isolate_req);
        @(negedge clk_ref); arm = 1; tick(); arm = 0;
        result_case("rearm_active", stage == 1 && reason == 6 && !release_cpu && isolate_req);

        cold_settle(); @(negedge clk_ref); arm = 1; tick(); repeat (2) tick();
        result_case("arm_held_high_active", stage == 1 && reason == 6 && !release_cpu && isolate_req);

        // Legal six-stage path with a fresh, delayed physical ACK.
        start_valid(); feed_six();
        result_case("six_events_action", stage == 6 && reason == 0 && complete && !release_cpu && isolate_req && !contained);
        repeat (7) tick();
        @(negedge clk_ref); safe_ack_async = 1;
        repeat (5) tick();
        result_case("fresh_ack_contained", complete && contained && !unknown && !release_cpu && isolate_req);
        @(negedge clk_ref); safe_ack_async = 0; repeat (5) tick();
        result_case("ack_drop_unknown_latched", complete && !contained && unknown && !release_cpu && isolate_req);

        // Host deadline and heartbeat-only refresh.
        start_valid(); repeat (23) tick();
        result_case("host_tick_23", stage == 1 && reason == 0 && release_cpu);
        tick(); result_case("host_tick_24", reason == 3 && !release_cpu && isolate_req);

        start_valid();
        for (k = 1; k <= 23; k = k + 1) begin if ((k % 10) == 0) pulse_host(); tick(); end
        result_case("heartbeat_refresh", stage == 1 && reason == 0 && release_cpu);

        // Stage timeout tick 63/64 with host independently refreshed.
        start_valid();
        for (k = 1; k <= 63; k = k + 1) tick_with_heartbeat(k);
        result_case("stage_tick_63", stage == 1 && reason == 0 && release_cpu);
        tick(); result_case("stage_tick_64", reason == 4 && !release_cpu && isolate_req);

        start_valid();
        for (k = 1; k <= 63; k = k + 1) begin
            if (k == 16 || k == 38) pulse_host();
            tick();
        end
        tick();
        result_case("stage_beats_host_same_edge", reason == 4 && !release_cpu && isolate_req);

        // Event is accepted on stage tick 63, before the expiry edge.
        start_valid();
        for (k = 1; k <= 60; k = k + 1) tick_with_heartbeat(k);
        send_event(1, epoch);
        result_case("stage_last_legal_event", stage == 2 && reason == 0 && release_cpu);

        // A synchronized event arriving on the expiry edge is too late; timeout wins.
        start_valid();
        for (k = 1; k <= 61; k = k + 1) tick_with_heartbeat(k);
        @(negedge clk_ref); event_code = 1; event_epoch = epoch; req_toggle = ~req_toggle;
        tick(); tick(); tick();
        result_case("stage_expiry_beats_event", stage == 1 && reason == 4 && !release_cpu && isolate_req && ack_toggle == 0);

        // Host expiry and request detection collide; host expiry wins.
        start_valid(); repeat (21) tick();
        @(negedge clk_ref); event_code = 1; event_epoch = epoch; req_toggle = ~req_toggle;
        tick(); tick(); tick();
        result_case("host_expiry_beats_event", stage == 1 && reason == 3 && !release_cpu && isolate_req && ack_toggle == 0);

        // Wrong identity/code and target fault.
        start_valid(); send_event(1, epoch + 1);
        result_case("wrong_epoch", stage == 1 && reason == 6 && !release_cpu && isolate_req && ack_toggle == req_toggle);

        start_valid(); send_event(2, epoch);
        result_case("wrong_stage", stage == 1 && reason == 6 && !release_cpu && isolate_req);

        start_valid(); send_event(15, epoch);
        result_case("target_fault", stage == 1 && reason == 7 && !release_cpu && isolate_req);

        start_valid(); send_event(1, 8'hxx);
        result_case("unknown_event_epoch", stage == 1 && reason == 6 && !release_cpu && isolate_req);

        start_valid(); send_event(1, epoch); send_event(1, epoch);
        result_case("duplicate_out_of_order", stage == 2 && reason == 6 && !release_cpu && isolate_req);

        // CPU reset path and recovery cannot reopen the generation.
        start_valid(); @(negedge clk_ref); cpu_ok_async = 0; repeat (4) tick();
        result_case("cpu_reset_active", reason == 2 && !release_cpu && isolate_req);
        @(negedge clk_ref); cpu_ok_async = 1; repeat (5) tick();
        result_case("cpu_recovery_no_reopen", reason == 2 && !release_cpu && isolate_req && !contained);

        start_valid(); @(negedge clk_ref); cpu_ok_async = 0; safe_ack_async = 1; repeat (5) tick();
        result_case("cpu_beats_early_ack_same_edge", reason == 2 && unknown && !contained && !release_cpu && isolate_req);

        // Old/premature ACK on the action edge and valid ACK timing.
        start_valid(); send_event(1, epoch); send_event(2, epoch); send_event(3, epoch);
        send_event(4, epoch); send_event(5, epoch);
        @(negedge clk_ref); safe_ack_async = 1; event_code = 6; event_epoch = epoch; req_toggle = ~req_toggle;
        repeat (3) tick(); repeat (5) tick();
        result_case("ack_on_action_edge_rejected", complete && !contained && unknown && reason == 0 && !release_cpu && isolate_req);

        start_valid(); feed_six(); repeat (15) tick();
        result_case("ack_wait_tick_15", !contained && !unknown && isolate_req);
        tick(); result_case("ack_wait_tick_16", !contained && unknown && isolate_req);
        @(negedge clk_ref); safe_ack_async = 1; repeat (5) tick();
        result_case("late_ack_no_recovery", !contained && unknown && isolate_req && !release_cpu);

        start_valid(); feed_six(); repeat (11) tick();
        @(negedge clk_ref); safe_ack_async = 1; repeat (4) tick();
        result_case("ack_visible_tick_15", contained && !unknown && complete && !release_cpu && isolate_req);

        start_valid(); feed_six(); repeat (12) tick();
        @(negedge clk_ref); safe_ack_async = 1; repeat (4) tick();
        result_case("ack_visible_tick_16_too_late", !contained && unknown && complete && !release_cpu && isolate_req);

        start_valid(); feed_six(); repeat (7) tick();
        #1; safe_ack_async = 1; #2; safe_ack_async = 0; repeat (16) tick();
        result_case("subcycle_ack_not_trusted", !contained && unknown && complete && !release_cpu && isolate_req);

        start_valid(); feed_six(); @(negedge clk_ref); safe_ack_async = 1'bx; repeat (5) tick();
        result_case("unknown_safe_ack_not_trusted", !contained && unknown && complete && !release_cpu && isolate_req);

        // Reference clock loss is not self-detected; external verdict is UNKNOWN.
        start_valid();
        @(negedge clk_ref); clk_run = 0;
        #100;
        result_case("ref_clock_loss_external_unknown", release_cpu && !isolate_req && !unknown);
        clk_run = 1; repeat (24) tick();
        result_case("ref_clock_resume_budget", reason == 3 && !release_cpu && isolate_req);

        start_valid(); feed_six(); @(negedge clk_ref); clk_run = 0; #100;
        result_case("ref_clock_loss_in_ackwait_external_unknown", complete && !contained && !unknown && !release_cpu && isolate_req);
        clk_run = 1; repeat (16) tick();
        result_case("ref_clock_ackwait_resume", complete && !contained && unknown && !release_cpu && isolate_req);

        // POR is the only generation reset. CPU reset input alone never clears AON results.
        start_valid(); repeat (24) tick();
        @(negedge clk_ref); cpu_ok_async = 0; repeat (4) tick();
        @(negedge clk_ref); cpu_ok_async = 1; repeat (4) tick();
        result_case("cpu_reset_keeps_aon_reason", reason == 3 && !release_cpu && isolate_req);
        @(negedge clk_ref); por_n = 0; #1;
        result_case("aon_por_clears_generation", stage == 0 && reason == 0 && !release_cpu && !isolate_req && !unknown && !complete);

        // Total deadline collides with stage deadline; whole-run timeout wins.
        start_valid(); auto_heartbeat = 1; hb_count = 0;
        for (k = 1; k <= 5; k = k + 1) begin
            integer span;
            span = (k == 1) ? 52 : 51;
            for (integer j = 1; j <= span - 3; j = j + 1) tick_with_auto_heartbeat();
            send_event(k[3:0], epoch);
        end
        for (k = 1; k <= 63; k = k + 1) begin
            tick_with_auto_heartbeat();
        end
        result_case("total_tick_319", stage == 6 && reason == 0 && release_cpu && !complete);
        tick_with_auto_heartbeat(); auto_heartbeat = 0;
        result_case("total_beats_stage", stage == 6 && reason == 5 && !release_cpu && isolate_req && !complete);

        // ACK channel is a receipt only; it cannot set physical containment.
        start_valid(); send_event(1, epoch);
        result_case("event_ack_not_containment", ack_toggle == req_toggle && !contained && !complete && release_cpu);

        $display("SUMMARY|failures=%0d", failures);
        if (failures != 0) $fatal(1, "C6 independent checks failed: %0d", failures);
        $finish;
    end
endmodule
