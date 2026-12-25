package com.jxc.api;

import com.jxc.auth.AuthContext;
import com.jxc.auth.Role;
import com.jxc.common.Result;
import com.jxc.feed.FeedService;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;

/** 关注供应商 + 到货收件箱。POST /api/supplier/{id}/follow {follow} · GET /api/feed */
@RestController
@RequestMapping("/api")
public class FollowController {
    private final FeedService feed;

    public FollowController(FeedService feed) {
        this.feed = feed;
    }

    @PostMapping("/supplier/{id}/follow")
    public Result<Map<String, Object>> follow(@PathVariable long id,
                                              @RequestBody(required = false) Map<String, Object> body) {
        var user = AuthContext.require(Role.VIEWER);
        boolean follow = body == null || !Boolean.FALSE.equals(body.get("follow"));
        boolean now = feed.toggleFollow(id, follow);
        feed.syncReverse(id, user.username(), now);
        return Result.ok(Map.of("supplier_id", id, "following", now));
    }

    @GetMapping("/supplier/{id}/followed")
    public Result<Map<String, Object>> followed(@PathVariable long id) {
        AuthContext.requireLogin();
        return Result.ok(Map.of("supplier_id", id, "following", feed.isFollowing(id)));
    }

    @GetMapping("/feed")
    public Result<List<Map<String, Object>>> feed(
            @RequestParam(required = false) Long before_score,
            @RequestParam(defaultValue = "20") int limit) {
        AuthContext.requireLogin();
        return Result.ok(feed.myFeed(before_score, Math.min(Math.max(limit, 1), 50)));
    }
}
