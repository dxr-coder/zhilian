package com.jxc.common;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.web.HttpRequestMethodNotSupportedException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

/**
 * 全局异常：业务异常按 code 返回对应 HTTP 状态；未知异常 500（堆栈只进日志）。
 * 数据形状：{"code":409,"msg":"非法迁移","data":null} + HTTP 409
 */
@RestControllerAdvice
public class GlobalExceptionHandler {
    private static final Logger log = LoggerFactory.getLogger(GlobalExceptionHandler.class);

    @ExceptionHandler(BizException.class)
    public ResponseEntity<Result<Void>> handleBiz(BizException e) {
        HttpStatus st = switch (e.getCode()) {
            case 401 -> HttpStatus.UNAUTHORIZED;
            case 403 -> HttpStatus.FORBIDDEN;
            case 404 -> HttpStatus.NOT_FOUND;
            case 409 -> HttpStatus.CONFLICT;
            case 400 -> HttpStatus.BAD_REQUEST;
            default -> HttpStatus.OK;
        };
        if (e.getCode() >= 500) {
            log.warn("biz error code={} msg={} req={}", e.getCode(), e.getMessage(),
                    MDC.get(RequestIdFilter.MDC_KEY));
        }
        return ResponseEntity.status(st).body(Result.fail(e.getCode(), e.getMessage()));
    }

    /** JSON 坏了 / 编码错 → 400，不要甩 500「系统繁忙」。 */
    @ExceptionHandler(HttpMessageNotReadableException.class)
    public ResponseEntity<Result<Void>> handleBadBody(HttpMessageNotReadableException e) {
        log.warn("bad body req={} err={}", MDC.get(RequestIdFilter.MDC_KEY), e.getMessage());
        return ResponseEntity.badRequest().body(Result.fail(400, "请求体格式错误"));
    }

    /** GET 打到只支持 POST 的接口 → 405。 */
    @ExceptionHandler(HttpRequestMethodNotSupportedException.class)
    public ResponseEntity<Result<Void>> handleMethod(HttpRequestMethodNotSupportedException e) {
        return ResponseEntity.status(HttpStatus.METHOD_NOT_ALLOWED)
                .body(Result.fail(405, "请求方法不支持: " + e.getMethod()));
    }

    @ExceptionHandler(org.springframework.web.servlet.NoHandlerFoundException.class)
    public ResponseEntity<Result<Void>> handleNoHandler(org.springframework.web.servlet.NoHandlerFoundException e) {
        return ResponseEntity.status(404).body(Result.fail(404, "接口不存在"));
    }

    @ExceptionHandler(org.springframework.web.servlet.resource.NoResourceFoundException.class)
    public ResponseEntity<Result<Void>> handleNoResource(org.springframework.web.servlet.resource.NoResourceFoundException e) {
        return ResponseEntity.status(404).body(Result.fail(404, "接口不存在"));
    }

    @ExceptionHandler(Exception.class)
    public ResponseEntity<Result<Void>> handleOther(Exception e) {
        log.error("unhandled req={} ", MDC.get(RequestIdFilter.MDC_KEY), e);
        return ResponseEntity.internalServerError()
                .body(Result.fail(500, "系统繁忙"));
    }
}
