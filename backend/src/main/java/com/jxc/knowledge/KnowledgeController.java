package com.jxc.knowledge;

import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.common.Result;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;

/**
 * 功能：知识库 HTTP——列表/详情/保存/发布/下线/重建索引。
 * 数据流向：REST → KnowledgeService → H2 knowledge_doc + Python 索引
 * 数据形状：保存 {title,category,content}；列表 [{id,title,category,status}]
 */
@RestController
@RequestMapping("/api/knowledge")
public class KnowledgeController {
    private final KnowledgeService service;

    public KnowledgeController(KnowledgeService service) {
        this.service = service;
    }

    public record SaveReq(Long id, String title, String category, String content) {}

    @GetMapping
    public Result<List<Map<String, Object>>> list(@RequestParam(required = false) String status) {
        AuthContext.requireLogin();
        return Result.ok(service.list(status));
    }

    @GetMapping("/{id}")
    public Result<Map<String, Object>> get(@PathVariable long id) {
        AuthContext.requireLogin();
        return Result.ok(service.get(id));
    }

    @PostMapping
    public Result<Map<String, Object>> save(@RequestBody SaveReq req) {
        return Result.ok(service.save(req.id(), req.title(), req.category(), req.content()));
    }

    @PostMapping("/{id}/publish")
    public Result<Map<String, Object>> publish(@PathVariable long id) {
        return Result.ok(service.publish(id));
    }

    @PostMapping("/{id}/unpublish")
    public Result<Map<String, Object>> unpublish(@PathVariable long id) {
        return Result.ok(service.unpublish(id));
    }

    @PostMapping("/{id}/reindex")
    public Result<Map<String, Object>> reindex(@PathVariable long id) {
        AuthContext.require(Role.OPERATOR);
        return Result.ok(service.reindex(id));
    }

    /** 仅 admin 查看权限演示用：角色门禁示例。 */
    @GetMapping("/admin-only")
    public Result<Map<String, Object>> adminOnly() {
        AuthContext.require(Role.ADMIN);
        return Result.ok(Map.of("ok", true));
    }
}
