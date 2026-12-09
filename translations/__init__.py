import yaml
import os
from flask import request, session, g, has_request_context

class YAMLTranslations:
    def __init__(self, app=None):
        self.app = app
        self.translations = {}
        self.languages = []
        if app:
            self.init_app(app)
    
    def init_app(self, app):
        # Configuración por defecto
        app.config.setdefault('LANGUAGES', ['en', 'es'])
        app.config.setdefault('DEFAULT_LANGUAGE', 'en')
        app.config.setdefault('TRANSLATIONS_DIR', 'translations')
        
        self.languages = app.config['LANGUAGES']
        self.default_language = app.config['DEFAULT_LANGUAGE']

        # Cargar traducciones al inicializar
        self.load_translations()

        # Registrar funciones en el contexto de templates
        @app.context_processor
        def inject_translator():
            return {
                '_': self.get_translation,
                'get_languages': self.get_available_languages,
                'current_language': self.get_current_language
            }

        # Hook para establecer idioma antes de cada request
        @app.before_request
        def before_request():
            g.language = self.get_current_language()

    def load_translations(self):
        """Carga todos los archivos YAML de traducciones"""
        trans_dir = os.path.join(
            os.path.dirname(__file__)
        )

        for lang in self.languages:
            file_path = os.path.join(trans_dir, f'{lang}.yml')
            if os.path.exists(file_path):
                try:
                    with open(file_path, 'r', encoding='utf-8') as f:
                        self.translations[lang] = yaml.safe_load(f) or {}
                except Exception as e:
                    self.translations[lang] = {}
            else:
                self.translations[lang] = {}

    def reload_translations(self):
        """Recarga las traducciones (útil en desarrollo)"""
        self.translations.clear()
        self.load_translations()

    def get_current_language(self):
        """Determina el idioma actual basado en prioridades"""
        # Verificar si estamos en un contexto de request
        if not has_request_context():
            return self.default_language

        try:
            # DEBUG: Imprimir información de debug
            # 1. Parámetro en URL (?lang=es)
            url_lang = request.args.get('lang')

            if url_lang and url_lang in self.languages:
                session['language'] = url_lang
                return url_lang

            # 2. Idioma guardado en sesión
            session_lang = session.get('language')
            if session_lang and session_lang in self.languages:
                return session_lang

            # 3. Mejor match del header Accept-Language
            if hasattr(request, 'accept_languages'):
                browser_lang = request.accept_languages.best_match(self.languages)
                if browser_lang:
                    return browser_lang

        except RuntimeError as e:
            # Si hay problemas con el contexto, usar idioma por defecto
            pass

        return self.default_language

    def get_translation(self, key, **kwargs):
        """
        Obtiene una traducción por clave

        Args:
            key: Clave de traducción (puede usar notación punto: 'nav.home')
            **kwargs: Variables para interpolación

        Returns:
            String traducido
        """
        try:
            current_lang = self.get_current_language()
        except RuntimeError:
            # Si no hay contexto de request, usar idioma por defecto
            current_lang = self.default_language

        # Buscar en idioma actual
        text = self._get_nested_value(self.translations.get(current_lang, {}), key)

        # Fallback al idioma por defecto
        if text is None and current_lang != self.default_language:
            text = self._get_nested_value(
                self.translations.get(self.default_language, {}), key
            )

        # Si no encontramos nada, devolver la clave
        if text is None:
            text = key

        # Aplicar interpolación de variables
        if kwargs and isinstance(text, str):
            try:
                return text.format(**kwargs)
            except (KeyError, ValueError):
                return text

        return text

    def _get_nested_value(self, dictionary, key):
        """
        Obtiene valor usando notación punto (ej: 'nav.home')
        """
        if not dictionary:
            return None

        keys = key.split('.')
        value = dictionary

        for k in keys:
            if isinstance(value, dict) and k in value:
                value = value[k]
            else:
                return None

        return value

    def get_available_languages(self):
        """Retorna lista de idiomas disponibles"""
        # Obtener nombres de la configuración de Flask si existe
        language_names = getattr(self.app.config, 'LANGUAGE_NAMES', {})

        return [
            {
                'code': lang,
                'name': language_names.get(lang, self._get_native_name(lang)),
                'native_name': self._get_native_name(lang)
            }
            for lang in self.languages
        ]
    
    def _get_native_name(self, lang_code):
        """Nombres nativos de los idiomas"""
        names = {
            'en': 'English',
            'es': 'Español',
            'fr': 'Français',
            'de': 'Deutsch',
            'it': 'Italiano',
            'pt': 'Português'
        }
        return names.get(lang_code, lang_code.upper())
    
    def add_translation(self, language, key, value):
        """Añade una traducción programáticamente"""
        if language not in self.translations:
            self.translations[language] = {}
        
        # Manejo de claves anidadas
        keys = key.split('.')
        current = self.translations[language]
        
        for k in keys[:-1]:
            if k not in current:
                current[k] = {}
            current = current[k]
        
        current[keys[-1]] = value