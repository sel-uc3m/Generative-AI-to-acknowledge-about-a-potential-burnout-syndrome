# wsgi.py (elige el import que coincida con tu proyecto)
# Opción A: si tu paquete se llama wellsynq_app y define `app`
# from wellsynq_app import app

# Opción B: si tienes un factory `create_app`
# from wellsynq_app import create_app
# app = create_app()

# Opción C: si tu módulo es app.py con `app`
from app import app
