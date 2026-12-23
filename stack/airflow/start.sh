#!/bin/bash
set -e
printf '{"admin": "%s"}' "$AIRFLOW_ADMIN_PASSWORD" > "$AIRFLOW__CORE__SIMPLE_AUTH_MANAGER_PASSWORDS_FILE"
airflow db migrate
airflow dag-processor &
airflow scheduler &
airflow api-server --port 8080 --workers 1 &
# Süreçlerden biri düşerse kapsayıcı yeniden başlasın.
wait -n
exit 1
