package com.jxc.api;

import com.jxc.common.Result;
import com.jxc.serial.SerialService;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;

/** 序列号接口。数据流向：追踪/列表 → SerialService。 */
@RestController
@RequestMapping("/api/serial")
public class SerialController {
    private final SerialService serial;

    public SerialController(SerialService serial) {
        this.serial = serial;
    }

    @GetMapping("/trace/{serialNo}")
    public Result<List<Map<String, Object>>> trace(@PathVariable String serialNo) {
        return Result.ok(serial.trace(serialNo));
    }

    @GetMapping("/product/{productId}")
    public Result<List<Map<String, Object>>> byProduct(@PathVariable long productId,
                                                       @RequestParam(defaultValue = "20") int limit) {
        return Result.ok(serial.listByProduct(productId, limit));
    }
}
