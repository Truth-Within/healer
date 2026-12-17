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
# The API rewrite target is compiled into the build output, so it is a build argument.
ARG HEALER_API_ORIGIN=http://localhost:8000
ENV NEXT_TELEMETRY_DISABLED=1 HEALER_API_ORIGIN=$HEALER_API_ORIGIN
RUN pnpm --filter @healer/web build

FROM node:22-alpine AS runtime
RUN adduser -S -u 10001 healer
WORKDIR /repo/apps/web
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1
COPY --from=build /repo /repo
USER healer
EXPOSE 3000
# Start Next directly: the runtime image must not download a package manager at start-up.
CMD ["node", "node_modules/next/dist/bin/next", "start", "-p", "3000"]
