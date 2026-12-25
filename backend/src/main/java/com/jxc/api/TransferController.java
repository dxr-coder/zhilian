package com.jxc.api;

import com.jxc.common.Result;
import com.jxc.transfer.TransferService;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;

/** 跨仓调拨接口。数据流向：POST/transition → TransferService。 */
@RestController
@RequestMapping("/api/transfer")
public class TransferController {
    private final TransferService transfer;

    public TransferController(TransferService transfer) {
        this.transfer = transfer;
    }

    public record CreateReq(String fromWh, String toWh, List<TransferService.ItemReq> items) {}
    public record TransitionReq(String to) {}

    @PostMapping
    public Result<Map<String, Object>> create(@RequestBody CreateReq req) {
        var user = com.jxc.auth.AuthContext.require(com.jxc.auth.Role.OPERATOR);
        return Result.ok(transfer.create(req.fromWh(), req.toWh(), req.items(), user.username()));
    }

    @PostMapping("/{orderNo}/transition")
    public Result<Map<String, Object>> transition(@PathVariable String orderNo,
                                                  @RequestBody TransitionReq req) {
        var user = com.jxc.auth.AuthContext.require(com.jxc.auth.Role.OPERATOR);
        return Result.ok(transfer.transition(orderNo, req.to(), user.username()));
    }

    @GetMapping
    public Result<List<Map<String, Object>>> list() {
        return Result.ok(transfer.list());
    }

    @GetMapping("/{orderNo}")
    public Result<Map<String, Object>> get(@PathVariable String orderNo) {
        return Result.ok(transfer.get(orderNo));
    }
}
