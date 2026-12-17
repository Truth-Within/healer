# HEALER web image. Build from the repository root: docker build -f apps/web/Dockerfile .
FROM node:22-alpine AS build
RUN corepack enable
WORKDIR /repo
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY packages/shared-types/package.json packages/shared-types/
COPY apps/web/package.json apps/web/
RUN pnpm install --frozen-lockfile --filter @healer/web...
COPY packages/shared-types packages/shared-types
COPY apps/web apps/web
ENV NEXT_TELEMETRY_DISABLED=1
RUN pnpm --filter @healer/web build

FROM node:22-alpine AS runtime
RUN corepack enable && adduser -S -u 10001 healer
WORKDIR /repo
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1
COPY --from=build /repo /repo
USER healer
EXPOSE 3000
CMD ["pnpm", "--filter", "@healer/web", "start"]
