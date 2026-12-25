package com.jxc.mapper;

import org.apache.ibatis.annotations.Param;

import java.util.List;
import java.util.Map;

/**
 * 功能：门店/用户范围数据访问（MyBatis XML 映射）。
 * 数据流向：AuthController 登录查用户 · StoreScope 行级权限查 store_id · StoreController 门店列表 → store/sys_user 表
 * 数据形状：selectUserByUsername → {username,password_hash,role,enabled}；selectStoreIdByUsername → 3L | null
 */
public interface StoreMapper {

    /** 登录查用户（含哈希与启用位）。 */
    List<Map<String, Object>> selectUserByUsername(@Param("username") String username);

    /** A1 滚动迁移：老哈希校验通过后回写 BCrypt。 */
    int updatePasswordHash(@Param("username") String username, @Param("hash") String hash);

    /** 行级权限：用户绑定的门店 id；未绑定/不存在返回 null。 */
    Long selectStoreIdByUsername(@Param("username") String username);

    /** 门店列表（全部）。 */
    List<Map<String, Object>> selectStores();

    /** 门店详情；不存在返回空 list（调用方判空）。 */
    List<Map<String, Object>> selectStoreById(@Param("id") long id);

    // ===== GEO 就近（GeoController）=====

    /** GEO 回查门店（按 code）。 */
    Map<String, Object> selectStoreByCode(@Param("code") String code);

    /** GEO 回查仓（按 code）。 */
    Map<String, Object> selectWarehouseByCode(@Param("code") String code);

    /** 懒同步：线下门店坐标。 */
    List<Map<String, Object>> selectStoreGeo();

    /** 懒同步：仓坐标。 */
    List<Map<String, Object>> selectWarehouseGeo();

    /** Haversine 降级：线下门店全量（含坐标）。 */
    List<Map<String, Object>> selectStoresForHaversine();

    /** Haversine 降级：仓全量（含坐标）。 */
    List<Map<String, Object>> selectWarehousesForHaversine();
}
