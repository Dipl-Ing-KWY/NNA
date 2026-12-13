`default_nettype none

module w3_aon_guard #(
    parameter integer HOST_TICKS  = 24,
    parameter integer STAGE_TICKS = 64,
    parameter integer TOTAL_TICKS = 320,
    parameter integer ACK_TICKS   = 16
) (
    input  wire        clk_ref,
    input  wire        por_n,
    input  wire        arm,
    input  wire [7:0]  epoch,
    input  wire        precheck_ok,
    input  wire        host_toggle,
    input  wire        req_toggle,
    input  wire [7:0]  event_epoch,
    input  wire [3:0]  event_code,
    output logic       ack_toggle,
    input  wire        cpu_ok_async,
    input  wire        safe_ack_async,
    output logic       release_cpu,
    output logic       isolate_req,
    output logic [2:0] stage,
    output logic [3:0] reason,
    output logic       complete,
    output logic       contained,
    output logic       unknown
);

    localparam logic [1:0] S_IDLE    = 2'd0;
    localparam logic [1:0] S_ACTIVE  = 2'd1;
    localparam logic [1:0] S_ACKWAIT = 2'd2;
    localparam logic [1:0] S_DONE    = 2'd3;

    localparam integer HOST_W  = (HOST_TICKS  < 2) ? 1 : $clog2(HOST_TICKS  + 1);
    localparam integer STAGE_W = (STAGE_TICKS < 2) ? 1 : $clog2(STAGE_TICKS + 1);
    localparam integer TOTAL_W = (TOTAL_TICKS < 2) ? 1 : $clog2(TOTAL_TICKS + 1);
    localparam integer ACK_W   = (ACK_TICKS   < 2) ? 1 : $clog2(ACK_TICKS   + 1);

    logic [1:0] state;
    logic [2:0] por_count;
    logic [2:0] ready_count;
    logic arm_d;
    logic arm_used;
    logic [7:0] epoch_latched;
    (* ASYNC_REG = "TRUE" *) logic [1:0] host_sync;
    logic host_seen;
    (* ASYNC_REG = "TRUE" *) logic [1:0] req_sync;
    logic req_seen;
    (* ASYNC_REG = "TRUE" *) logic [2:0] cpu_sync;
    (* ASYNC_REG = "TRUE" *) logic [2:0] safe_sync;
    logic [2:0] safe_low_count;
    logic safe_armed;
    logic [HOST_W-1:0] host_ticks;
    logic [STAGE_W-1:0] stage_ticks;
    logic [TOTAL_W-1:0] total_ticks;
    logic [ACK_W-1:0] ack_ticks;
    wire arm_rise = arm && !arm_d;
    // Simulation must reject X/Z identity rather than starting an unknown session.
    wire epoch_known = (^epoch === 1'b0) || (^epoch === 1'b1);

    always_comb begin
        release_cpu = (state == S_ACTIVE);
        isolate_req = (state == S_ACKWAIT) || (state == S_DONE);
    end

    always_ff @(posedge clk_ref or negedge por_n) begin
        if (!por_n) begin
            state          <= S_IDLE;
            por_count      <= 3'd0;
            ready_count    <= 3'd0;
            arm_d          <= 1'b0;
            arm_used       <= 1'b0;
            epoch_latched  <= 8'd0;
            host_sync      <= 2'b00;
            host_seen      <= 1'b0;
            req_sync       <= 2'b00;
            req_seen       <= 1'b0;
            cpu_sync       <= 3'b111;
            safe_sync      <= 3'b000;
            safe_low_count <= 3'd0;
            safe_armed     <= 1'b0;
            host_ticks     <= '0;
            stage_ticks    <= '0;
            total_ticks    <= '0;
            ack_ticks      <= '0;
            ack_toggle     <= 1'b0;
            stage          <= 3'd0;
            reason         <= 4'd0;
            complete       <= 1'b0;
            contained      <= 1'b0;
            unknown        <= 1'b0;
        end else begin
            arm_d     <= arm;
            host_sync <= {host_sync[0], host_toggle};
            req_sync  <= {req_sync[0], req_toggle};
            cpu_sync  <= {cpu_sync[1:0], cpu_ok_async};
            safe_sync <= {safe_sync[1:0], safe_ack_async};

            if (por_count < 3'd5)
                por_count <= por_count + 1'b1;

            /* Five consecutive synchronized samples establish the pre-arm baseline. */
            if (host_sync[1] === 1'b0 && req_sync[1] === 1'b0 &&
                safe_sync[2] === 1'b0 && cpu_sync[2] === 1'b1 &&
                precheck_ok === 1'b1 && epoch_known && epoch != 8'd0) begin
                if (ready_count < 3'd5)
                    ready_count <= ready_count + 1'b1;
            end else begin
                ready_count <= 3'd0;
            end

            case (state)
                S_IDLE: begin
                    if (arm_rise) begin
                        arm_used <= 1'b1;
                        if (arm_used) begin
                            reason         <= 4'd6;
                            state          <= S_ACKWAIT;
                            ack_ticks      <= '0;
                            safe_armed     <= 1'b0;
                            safe_low_count <= 3'd0;
                        end else if (por_count < 3'd5 || ready_count < 3'd5 ||
                                     !epoch_known || epoch == 8'd0 || precheck_ok !== 1'b1 ||
                                     cpu_sync[2] !== 1'b1 || host_sync[1] !== 1'b0 ||
                                     req_sync[1] !== 1'b0) begin
                            reason         <= 4'd1;
                            state          <= S_ACKWAIT;
                            ack_ticks      <= '0;
                            safe_armed     <= 1'b0;
                            safe_low_count <= 3'd0;
                        end else if (safe_sync[2] !== 1'b0) begin
                            reason         <= 4'd8;
                            unknown        <= 1'b1;
                            state          <= S_DONE;
                        end else begin
                            epoch_latched  <= epoch;
                            stage          <= 3'd1;
                            reason         <= 4'd0;
                            complete       <= 1'b0;
                            host_seen      <= host_sync[1];
                            host_ticks     <= '0;
                            stage_ticks    <= '0;
                            total_ticks    <= '0;
                            state          <= S_ACTIVE;
                        end
                    end
                end

                S_ACTIVE: begin
                    /* Priority: precondition/CPU, early ACK, total, stage, host, protocol/event. */
                    if (cpu_sync[2] !== 1'b1 || precheck_ok !== 1'b1 ||
                        epoch !== epoch_latched) begin
                        reason         <= (reason == 4'd0) ? 4'd2 : reason;
                        state          <= S_ACKWAIT;
                        ack_ticks      <= '0;
                        safe_armed     <= 1'b0;
                        safe_low_count <= 3'd0;
                    end else if (safe_sync[2] !== 1'b0) begin
                        reason         <= (reason == 4'd0) ? 4'd8 : reason;
                        unknown        <= 1'b1;
                        state          <= S_DONE;
                    end else if (total_ticks >= TOTAL_TICKS - 1) begin
                        reason         <= (reason == 4'd0) ? 4'd5 : reason;
                        state          <= S_ACKWAIT;
                        ack_ticks      <= '0;
                        safe_armed     <= 1'b0;
                        safe_low_count <= 3'd0;
                    end else if (stage_ticks >= STAGE_TICKS - 1) begin
                        reason         <= (reason == 4'd0) ? 4'd4 : reason;
                        state          <= S_ACKWAIT;
                        ack_ticks      <= '0;
                        safe_armed     <= 1'b0;
                        safe_low_count <= 3'd0;
                    end else if (host_ticks >= HOST_TICKS - 1) begin
                        reason         <= (reason == 4'd0) ? 4'd3 : reason;
                        state          <= S_ACKWAIT;
                        ack_ticks      <= '0;
                        safe_armed     <= 1'b0;
                        safe_low_count <= 3'd0;
                    end else begin
                        /* Every active tick counts, including ticks carrying events. */
                        total_ticks <= total_ticks + 1'b1;
                        if (host_sync[1] != host_seen) begin
                            host_seen  <= host_sync[1];
                            host_ticks <= '0;
                        end else begin
                            host_ticks <= host_ticks + 1'b1;
                        end
                        stage_ticks <= stage_ticks + 1'b1;

                        if (arm !== 1'b0) begin
                            reason         <= (reason == 4'd0) ? 4'd6 : reason;
                            state          <= S_ACKWAIT;
                            ack_ticks      <= '0;
                            safe_armed     <= 1'b0;
                            safe_low_count <= 3'd0;
                        end else if (req_sync[1] != req_seen) begin
                            req_seen   <= req_sync[1];
                            ack_toggle <= req_sync[1];
                            case ({event_epoch, event_code})
                                {epoch_latched, 4'd1}, {epoch_latched, 4'd2},
                                {epoch_latched, 4'd3}, {epoch_latched, 4'd4},
                                {epoch_latched, 4'd5}, {epoch_latched, 4'd6}: begin
                                    if (event_code != stage) begin
                                        reason         <= (reason == 4'd0) ? 4'd6 : reason;
                                        state          <= S_ACKWAIT;
                                        ack_ticks      <= '0;
                                        safe_armed     <= 1'b0;
                                        safe_low_count <= 3'd0;
                                    end else if (event_code == 4'd6) begin
                                        complete       <= 1'b1;
                                        stage          <= 3'd6;
                                        state          <= S_ACKWAIT;
                                        ack_ticks      <= '0;
                                        safe_armed     <= 1'b0;
                                        safe_low_count <= 3'd0;
                                    end else begin
                                        stage          <= stage + 1'b1;
                                        stage_ticks    <= '0;
                                    end
                                end
                                {epoch_latched, 4'd15}: begin
                                    reason         <= (reason == 4'd0) ? 4'd7 : reason;
                                    state          <= S_ACKWAIT;
                                    ack_ticks      <= '0;
                                    safe_armed     <= 1'b0;
                                    safe_low_count <= 3'd0;
                                end
                                default: begin
                                    reason         <= (reason == 4'd0) ? 4'd6 : reason;
                                    state          <= S_ACKWAIT;
                                    ack_ticks      <= '0;
                                    safe_armed     <= 1'b0;
                                    safe_low_count <= 3'd0;
                                end
                            endcase
                        end
                    end
                end

                S_ACKWAIT: begin
                    /* Nth ACK tick expires before any possible late acceptance. */
                    if (ack_ticks >= ACK_TICKS - 1) begin
                        unknown <= 1'b1;
                        state   <= S_DONE;
                    end else if (safe_sync[2] !== 1'b0) begin
                        if (safe_sync[2] !== 1'b1 || !safe_armed) begin
                            unknown <= 1'b1;
                            state   <= S_DONE;
                        end else begin
                            contained <= 1'b1;
                            state     <= S_DONE;
                        end
                    end else if (contained) begin
                        unknown   <= 1'b1;
                        contained <= 1'b0;
                        state     <= S_DONE;
                    end else if (safe_low_count < 3'd4) begin
                        safe_low_count <= safe_low_count + 1'b1;
                        if (safe_low_count == 3'd3)
                            safe_armed <= 1'b1;
                    end
                    if (ack_ticks < ACK_TICKS - 1)
                        ack_ticks <= ack_ticks + 1'b1;
                end

                default: begin
                    /* Terminal state: preserve the first cause and never reopen. */
                    if (contained && safe_sync[2] !== 1'b1) begin
                        unknown   <= 1'b1;
                        contained <= 1'b0;
                    end
                end
            endcase
        end
    end

endmodule

`default_nettype wire
