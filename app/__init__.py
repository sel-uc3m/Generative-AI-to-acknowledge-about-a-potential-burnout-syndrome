from flask import Flask, request, render_template, session, redirect, url_for, jsonify
from .config import Config,basedir
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from flask_login import LoginManager
from flask_login import current_user
from urllib.parse import urlparse
from translations import YAMLTranslations
from datetime import timedelta
#from gpt4all import GPT4All

app = Flask(__name__)

# Configurar timeout de sesión a 30 minutos
app.permanent_session_lifetime = timedelta(minutes=30)

# Recarga automática de templates
app.config['LANGUAGES'] = ['es', 'en']
app.config['DEFAULT_LANGUAGE'] = 'es'

# Configuración adicional si necesitas los nombres
app.config['LANGUAGE_NAMES'] = {
    'es': 'Español',
    'en': 'English'
}

#GPTJ = GPT4All(model_name="ggml-gpt4all-j-v1.3-groovy",model_path=basedir)

app.config.from_object(Config)

db = SQLAlchemy(app)
migrate = Migrate(app, db,compare_type=True)

login_manager = LoginManager()
login_manager.login_view = 'login'
login_manager.init_app(app)

# Inicializar sistema de traducciones
translator = YAMLTranslations(app)

# Ruta para cambiar idioma
@app.route('/set_language/<language>')
def set_language(language):
    if language in app.config['LANGUAGES']:
        session['language'] = language

    # Obtener URL anterior
    referrer = request.referrer

    # Si hay referrer interno, volver a esa página
    if referrer:
        parsed_referrer = urlparse(referrer)
        if not parsed_referrer.netloc or parsed_referrer.netloc == request.host:
            return redirect(referrer)

    # Fallback según perfil
    if current_user.is_authenticated:
        if current_user.is_employee:
            return redirect(url_for('employee_home'))
        return redirect(url_for('dashboard'))

    return redirect(url_for('login'))




# API para obtener traducciones (útil para AJAX)
@app.route('/api/translation/<key>')
def get_translation_api(key):
    return jsonify({
        'key': key,
        'value': translator.get_translation(key),
        'language': translator.get_current_language()
    })

# Ruta para recargar traducciones (solo en desarrollo)
@app.route('/admin/reload_translations')
def reload_translations():
    if app.debug:  # Solo en modo debug
        translator.reload_translations()
        return "Translations reloaded!"
    return "Not available in production", 403

# Filtro personalizado para templates
@app.template_filter('translate')
def translate_filter(key, **kwargs):
    return translator.get_translation(key, **kwargs)

# Comando personalizado para Flask CLI
@app.cli.command()
def list_translations():
    """Lista todas las claves de traducción disponibles"""
    for lang in translator.languages:
        translations = translator.translations.get(lang, {})
        _print_nested_keys(translations)

def _print_nested_keys(dictionary, prefix=""):
    """Imprime recursivamente todas las claves anidadas"""
    for key, value in dictionary.items():
        full_key = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            _print_nested_keys(value, full_key)

# Contexto global para templates
@app.context_processor
def inject_globals():
    return {
        'available_languages': translator.get_available_languages(),
        'current_lang': translator.get_current_language()
    }

@app.route('/debug_lang')
def debug_lang():
    return jsonify({
        'current_language': translator.get_current_language(),
        'session': dict(session),
        'available_languages': app.config['LANGUAGES'],
        'translations_loaded': list(translator.translations.keys()),
        'sample_translation_es': translator.translations.get('es', {}).get('questionnaire', {}).get('responses', {}),
        'sample_translation_en': translator.translations.get('en', {}).get('questionnaire', {}).get('responses', {})
    })

@app.before_request
def handle_language_before_request():
    """Establece el idioma antes de cada request"""
    if 'language' not in session:
        # Detectar idioma del navegador
        supported_languages = ['es', 'en']
        browser_lang = request.accept_languages.best_match(supported_languages)
        session['language'] = browser_lang or 'es'

@app.before_request
def verify_session_timeout():

    if current_user.is_authenticated:
        if 'ultima_actividad' in session:
            ultima_actividad = datetime.fromisoformat(session['ultima_actividad'])
            tiempo_transcurrido = datetime.now() - ultima_actividad

            if tiempo_transcurrido > timedelta(minutes=30):
                logout_user()
                session.clear()
                flash('Tu sesión ha expirado por inactividad. Por favor, inicia sesión nuevamente.', 'warning')
                return redirect(url_for('login'))

from .views import *
from .models import *
