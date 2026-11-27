FROM node:22-alpine AS deps
WORKDIR /app
RUN corepack enable
COPY apps/ui/package.json ./
RUN pnpm install --no-frozen-lockfile --config.strict-dep-builds=false

FROM node:22-alpine AS builder
WORKDIR /app
RUN corepack enable
COPY --from=deps /app/node_modules ./node_modules
COPY apps/ui ./
ARG NEXT_PUBLIC_FLAGTRACE_API_URL=http://localhost:8080
ARG NEXT_PUBLIC_FLAGTRACE_API_KEY=dev-flagtrace-api-key
ENV NEXT_PUBLIC_FLAGTRACE_API_URL=$NEXT_PUBLIC_FLAGTRACE_API_URL
ENV NEXT_PUBLIC_FLAGTRACE_API_KEY=$NEXT_PUBLIC_FLAGTRACE_API_KEY
RUN pnpm build

FROM node:22-alpine AS runner
WORKDIR /app
ENV NODE_ENV=production
COPY --from=builder /app/.next/standalone ./
COPY --from=builder /app/.next/static ./.next/static
COPY --from=builder /app/public ./public
EXPOSE 3000
CMD ["node", "server.js"]
