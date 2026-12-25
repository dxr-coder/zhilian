package com.jxc;

import org.mybatis.spring.annotation.MapperScan;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

/**
 * 功能：进销存智能中台 · Java 业务主干入口。
 * 数据流向：HTTP → AuthFilter/RequestIdFilter → Controller → Service(状态机/乐观锁/审批/财务) → Mapper(MyBatis XML) → MySQL
 * 覆盖：JWT RBAC、采购/销售状态机、乐观锁库存、配置化审批、应收财务、审计。
 */
@SpringBootApplication
@MapperScan("com.jxc.mapper")
public class JxcApplication {
    public static void main(String[] args) {
        SpringApplication.run(JxcApplication.class, args);
    }
}
