# The outside services this installation talks to, answered locally: company job boards, mail, AI, payments, chat apps.
FROM python:3.13-alpine
RUN apk add --no-cache openssl
WORKDIR /srv
COPY outside.py entrypoint.sh ./
RUN chmod +x entrypoint.sh
EXPOSE 80 443
ENTRYPOINT ["/srv/entrypoint.sh"]
