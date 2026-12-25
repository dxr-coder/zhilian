package com.jxc.common;

/**
 * 统一响应体。
 * 数据形状：{"code":0,"msg":"ok","data":{...}}
 */
public record Result<T>(int code, String msg, T data) {
    public static <T> Result<T> ok(T data) {
        return new Result<>(0, "ok", data);
    }

    public static <T> Result<T> fail(int code, String msg) {
        return new Result<>(code, msg, null);
    }
}
