import yaml
import os
from flask import request

class YAMLTranslations:
    def __init__(self, app=None):
        self.app = app
        self.translations = {}
        if app:
            self.init_app(app)

    def load_translations(self):
        trans_dir = os.path.join(os.path.dirname(__file__))
        for lang in self.app.config['LANGUAGES']:
            file_path = os.path.join(trans_dir, f'{lang}.yml')
            if os.path.exists(file_path):
                with open(file_path, 'r', encoding='utf-8') as f:
                    self.translations[lang] = yaml.safe_load(f)

    @staticmethod
    def get_browser_language():
        """Detecta el idioma preferido del navegador"""
        # Obtiene el mejor idioma soportado basado en las preferencias del navegador
        supported_languages = ['es', 'en']
        browser_lang = request.accept_languages.best_match(supported_languages)
        return browser_lang or 'es'  # 'es' como fallback
    
    @staticmethod
    def get_default_language():
        """Obtiene el idioma por defecto desde el navegador o sesión"""
        from flask import session
        
        # Si ya hay un idioma en sesión, usarlo
        if 'language' in session:
            return session['language']
        
        # Si no, detectar del navegador
        browser_lang = YAMLTranslations.get_browser_language()
        session['language'] = browser_lang
        return browser_lang