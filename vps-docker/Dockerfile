FROM python:3.12-alpine
WORKDIR /app
COPY vps-docker/server.py /app/server.py
COPY vps-docker/admin.html /app/admin.html
COPY vps-docker/admin.css /app/admin.css
COPY vps-docker/admin.js /app/admin.js
COPY guest_portal.html /app/guest_portal.html
RUN mkdir -p /app/data
VOLUME ["/app/data"]
EXPOSE 8080
CMD ["python3", "/app/server.py"]
