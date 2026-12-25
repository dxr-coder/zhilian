-- V5：问答反馈（点赞/点踩）——点踩题自动进待修评测集
-- 数据流向：前端 👍👎 → POST /api/ai/knowledge/feedback → 本表
--          → scripts/feedback_to_eval.py 导出为评测 JSON 追加题
CREATE TABLE IF NOT EXISTS qa_feedback (
    id          BIGINT AUTO_INCREMENT PRIMARY KEY,
    question    VARCHAR(500) NOT NULL,
    answer      TEXT,
    vote        VARCHAR(8)  NOT NULL,          -- up / down
    user_name   VARCHAR(64),
    source_doc  VARCHAR(200),                  -- 命中出处（便于归因）
    created_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
    KEY idx_vote (vote),
    KEY idx_q (question(100))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
