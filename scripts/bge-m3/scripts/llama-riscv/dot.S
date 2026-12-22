// SG2042 only. Keep vendor instructions out of the generic ggml build.
// int nest_dot32(const int8_t *x, const int8_t *y)
.text
.balign 4
.global nest_dot32
.type nest_dot32, @function
nest_dot32:
    li t0, 32
    th.vsetvli t1, t0, e8, m2
    bne t1, t0, .Lbadvl
    th.vlb.v v4, (a0)
    th.vlb.v v6, (a1)
    th.vwmul.vv v8, v4, v6
    th.vsetvli zero, t0, e16, m4
    th.vmv.v.x v0, zero
    th.vwredsum.vs v16, v8, v0
    li t0, 1
    th.vsetvli zero, t0, e32, m1
    th.vmv.x.s a0, v16
    sext.w a0, a0
.global nest_dot32_done
nest_dot32_done:
    ret
.Lbadvl:
    unimp
.size nest_dot32, .-nest_dot32
.section .note.GNU-stack,"",@progbits