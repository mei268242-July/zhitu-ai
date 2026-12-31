# ============================================================
# A10 课程知识图谱系统 - 前端镜像
# 构建阶段：Node 20 打包 Vite 产物；运行阶段：nginx 托管并代理 /api、/uploads
# ============================================================
FROM node:20-alpine AS build
WORKDIR /app
COPY package*.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM nginx:alpine
COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 80
CMD ["nginx", "-g", "daemon off;"]
