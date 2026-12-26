release: python manage.py migrate --noinput && python manage.py import_psgc_excel --include-barangays
web: gunicorn bioas_core.wsgi:application --bind 0.0.0.0: --workers 2 --timeout 120
