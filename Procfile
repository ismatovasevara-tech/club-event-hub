web: python manage.py init-db && python manage.py ensure-admin && gunicorn --workers 1 --threads 8 --bind 0.0.0.0:$PORT run:app
