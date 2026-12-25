# 功能：前端镜像——node 构建（tsc+vite）→ nginx 静态托管 + 反代 /api、/ws 到后端
# 数据流向：src → npm ci → npm run build(dist) → nginx :80 → /api /ws 反代 backend:8081
FROM docker.m.daocloud.io/library/node:20-slim AS build
WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM docker.m.daocloud.io/library/nginx:1.27-alpine
COPY --from=build /build/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 80
