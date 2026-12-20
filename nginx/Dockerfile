FROM nginx:alpine

RUN apk add --no-cache openssl

COPY nginx/nginx.conf /etc/nginx/conf.d/default.conf
COPY nginx/tier_routes.include /etc/nginx/tier_routes.include
COPY nginx/proxy_params.include /etc/nginx/proxy_params.include
COPY nginx/entrypoint.sh /entrypoint.sh
COPY frontend /usr/share/nginx/html
RUN chmod +x /entrypoint.sh

EXPOSE 8000 8443 8001 8002 8003 8004 8005

ENTRYPOINT ["/entrypoint.sh"]
