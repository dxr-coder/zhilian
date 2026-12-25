# 功能：后端镜像——Maven 打包（跳测试，测试在 CI 跑）→ JRE21 运行
# 数据流向：pom+src → mvn package → jxc.jar → 容器 :8081
# 环境变量：MYSQL_HOST/PORT/DB/USER/PASSWORD · REDIS_HOST/PORT · AI_BASE_URL
FROM docker.m.daocloud.io/library/maven:3.9-eclipse-temurin-21 AS build
WORKDIR /build
COPY pom.xml .
RUN mvn -B -ntp dependency:go-offline -q || true
# checkstyle 配置在 src 外（validate 阶段需要，缺了容器内 package 会失败）
COPY config ./config
COPY src ./src
RUN mvn -B -ntp package -DskipTests -q

FROM docker.m.daocloud.io/library/eclipse-temurin:21-jre
WORKDIR /app
COPY --from=build /build/target/*.jar app.jar
EXPOSE 8081
ENTRYPOINT ["java", "-jar", "app.jar"]
