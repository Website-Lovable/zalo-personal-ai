# Cloudflare tunnel that only runs while this machine is the active one (two-machine mode,
# docs/VAN_HANH_2_MAY.md). The official image has no shell, so its binary is copied into a
# small Alpine image that runs the watch loop.
FROM cloudflare/cloudflared:2025.11.1 AS cloudflared

FROM alpine:3.20
COPY --from=cloudflared /usr/local/bin/cloudflared /usr/local/bin/cloudflared
COPY run.sh /run.sh
USER nobody
ENTRYPOINT ["sh", "/run.sh"]
