package com.jxc.common;

/**
 * 业务异常：code 对外语义（401 未登录 / 403 禁止 / 404 不存在 / 400 参数 / 409 冲突）。
 * GlobalExceptionHandler 映射到同码 HTTP 状态。
 */
public class BizException extends RuntimeException {
    private final int code;

    public BizException(int code, String message) {
        super(message);
        this.code = code;
    }

    public static BizException conflict(String msg) {
        return new BizException(409, msg);
    }

    public static BizException badRequest(String msg) {
        return new BizException(400, msg);
    }

    public static BizException notFound(String msg) {
        return new BizException(404, msg);
    }

    public static BizException unauthorized(String msg) {
        return new BizException(401, msg);
    }

    public static BizException forbidden(String msg) {
        return new BizException(403, msg);
    }

    public int getCode() {
        return code;
    }
}
