package com.jxc.mapper;

import org.apache.ibatis.annotations.Param;

import java.util.List;
import java.util.Map;

/**
 * 功能：知识库数据访问（MyBatis XML 映射）。
 * 数据流向：KnowledgeService 文档 CRUD/发布 · Bootstrap 启动回查 → knowledge_doc 表
 * 数据形状：selectPublishedIds → [{id:1}]；save 后 MAX(id) 回查
 */
public interface KnowledgeMapper {

    /** 启动回查已发布文档 id 列表。 */
    List<Map<String, Object>> selectPublishedIds();

    /** 文档列表（status 可选）。 */
    List<Map<String, Object>> selectList(@Param("status") String status);

    /** 文档详情。 */
    List<Map<String, Object>> selectById(@Param("id") long id);

    /** 新建文档（DRAFT）。 */
    int insertDoc(@Param("title") String title, @Param("category") String category,
                  @Param("content") String content, @Param("createdBy") String createdBy);

    /** 新建后回查 id。 */
    Long selectMaxId();

    /** 更新文档。 */
    int updateDoc(@Param("id") long id, @Param("title") String title,
                  @Param("category") String category, @Param("content") String content,
                  @Param("updatedBy") String updatedBy);

    /** 发布。 */
    int publish(@Param("id") long id, @Param("updatedBy") String updatedBy);

    /** 下线。 */
    int unpublish(@Param("id") long id, @Param("updatedBy") String updatedBy);
}
