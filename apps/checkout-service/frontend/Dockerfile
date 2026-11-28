FROM node:22-alpine

WORKDIR /app
COPY apps/checkout-service/frontend/package.json /app/package.json
RUN npm install --no-audit --no-fund

COPY apps/checkout-service/frontend /app
ARG NEXT_PUBLIC_CHECKOUT_API_URL=http://localhost:8081
ENV NEXT_PUBLIC_CHECKOUT_API_URL=${NEXT_PUBLIC_CHECKOUT_API_URL}
RUN npm run build

EXPOSE 3002
CMD ["npm", "run", "start"]
