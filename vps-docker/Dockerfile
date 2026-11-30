FROM python:3.12-alpine
WORKDIR /app
COPY vps-docker/server.py /app/server.py
COPY guest_portal.html /app/guest_portal.html
EXPOSE 8080
CMD ["python3", "/app/server.py"]
