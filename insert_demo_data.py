import sqlite3
import datetime
from werkzeug.security import generate_password_hash
import random
import uuid
import string
import unicodedata
import re

connection = sqlite3.connect('app/database.sqlite')
cur = connection.cursor()

def generate_email(name):
    return f"{name}@example.com"

def slugify(text):
    """Convierte texto a un slug válido para claves de traducción"""
    text = unicodedata.normalize('NFKD', text)
    text = text.encode('ascii', 'ignore').decode('ascii')
    text = text.lower()
    text = re.sub(r'[^a-z0-9]+', '_', text).strip('_')
    return text

roles = ["Programmer","Analyst","Director","Accountant","Recepcionist"]
genders = ["Male","Female"]


# Insert demo corporation, doctor and employee users to catedra web
web_corp_email = "catedraIRSST@example.com"
web_doctor_email = "doctor-catedraIRSST@example.com"
web_employee_email = "employee-catedraIRSST@example.com"

cur.execute(
    "INSERT OR IGNORE INTO 'user' (username,email,password,is_active,is_corp,is_doctor,is_employee,role,gender,doctor_access) VALUES ( ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    ("catedraIRSST", web_corp_email, generate_password_hash('123456'), True, True, False, False, "Corporation", "Female", False)
)

cur.execute("SELECT id FROM 'user' WHERE email = ?", (web_corp_email,))
corp_row = cur.fetchone()

if corp_row:
    fixed_corp_id = corp_row[0]

    cur.execute(
        "INSERT OR IGNORE INTO 'user' (username,email,password,is_active,is_corp,is_doctor,is_employee,role,gender,doctor_access) VALUES ( ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ("doctor-catedraIRSST", web_doctor_email, generate_password_hash('123456'), True, False, True, False, "Doctor", "Male", False)
    )
    cur.execute(
        "INSERT OR IGNORE INTO 'employee_list' (email,name,role,gender,is_doctor,corp_id) VALUES ( ?, ?, ?, ?, ?, ?)",
        (web_doctor_email, "doctor-catedraIRSST", "Doctor", "Male", True, fixed_corp_id)
    )

    cur.execute(
        "INSERT OR IGNORE INTO 'user' (username,email,password,is_active,is_corp,is_doctor,is_employee,role,gender,doctor_access) VALUES ( ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ("employee-catedraIRSST", web_employee_email, generate_password_hash('123456'), True, False, False, True, "Employee", "Female", False)
    )
    cur.execute(
        "INSERT OR IGNORE INTO 'employee_list' (email,name,role,gender,is_doctor,corp_id) VALUES ( ?, ?, ?, ?, ?, ?)",
        (web_employee_email, "employee-catedraIRSST", "Employee", "Female", False, fixed_corp_id)
    )

# Insert 2 corporation users to the user table
for i in range(1,3):
    is_corp= True
    is_doctor = False
    is_employee = False
    email = generate_email(f"corp{i}")
    username = f"corp{i}"
    role= "Corporation"
    gender= (random.choice(genders))
    cur.execute("INSERT OR IGNORE INTO 'user' (username,email,password,is_active,is_corp,is_doctor,is_employee,role,gender,doctor_access) VALUES ( ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (f"{username}",f"{email}",generate_password_hash('123456'), True ,is_corp, is_doctor, is_employee,role,gender, False)
                )

    # Insert 1 doctor user to the user table and employee_list for each corporation
    is_corp= False
    is_doctor = True
    is_employee = False
    email = generate_email(f"doctor_for_corp{i}")
    username = f"doctor_for_corp{i}"
    role= "Doctor"
    gender= (random.choice(genders))
    cur.execute("INSERT OR IGNORE INTO 'user' (username,email,password,is_active,is_corp,is_doctor,is_employee,role,gender,doctor_access) VALUES ( ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (f"{username}",f"{email}",generate_password_hash('123456'), True ,is_corp, is_doctor, is_employee,role,gender, False)
                )
    cur.execute("INSERT OR IGNORE INTO 'employee_list' (email,name,role,gender,is_doctor,corp_id) VALUES ( ?, ?, ?, ?, ?, ?)",
            (f"{email}",f"{username}", role ,gender, is_doctor,i)
            )    

    # Insert 4 employee users to the user table and employee_list for each corporation
    for j in range(1,5):
        is_corp= False
        is_doctor = False
        is_employee = True
        email = generate_email(f"employee{j}_for_corp{i}")
        username = f"employee{j}_for_corp{i}"
        role= (random.choice(roles))
        gender= (random.choice(genders))
        cur.execute("INSERT OR IGNORE INTO 'user' (username,email,password,is_active,is_corp,is_doctor,is_employee,role,gender,doctor_access) VALUES ( ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (f"{username}",f"{email}",generate_password_hash('123456'), True ,is_corp, is_doctor, is_employee,role,gender, False)
                    )
        cur.execute("INSERT OR IGNORE INTO 'employee_list' (email,name,role,gender,is_doctor,corp_id) VALUES ( ?, ?, ?, ?, ?, ?)",
                (f"{email}",f"{username}", role ,gender, is_doctor,i)
                )     

# insert 1  questionnaire,
cur.execute("INSERT OR IGNORE INTO questionnaire (title) VALUES (?)",
        ("Questionnaire 1",)
        )

cur.execute("INSERT OR IGNORE INTO questionnaire (id, title) VALUES (?, ?)",
    (2, "Questionnaire 2")
    )

# list of questions categorized by their respective categories
questions = {
    'Agotamiento': [
        'En mi trabajo, me siento agotado mentalmente',
        'Al final del día de trabajo, me resultado dificil recuperar mi energía',
        'Me siento fisicamente agotado en mi trabaho'
    ],
    'Distancia mental': [
        'Me esfuerzo por encontrar entusiasmo en mi trabajo',
        'Siento una fuerte aversion hacia mi trabajo',
        'Soy cinico sobre lo que mi trabajo significa para los demas'
    ],
    'Deterioro cognitivo': [
        'Tengo problemas para mantenerme enfocado en mi trabajo',
        'Cuando estoy trabajando, tengo dificultades para concentrarme',
        'Cometo errores en mi trabajo, porque tengo mi mente en otras cosas'
    ],
    'Deterioro emocional': [
        'En mi trabajo, me siento incapaz de controlar mis emociones',
        'No me reconozco en la forma que reacciono en el trabajo',
        'Puedo reaccionar exageradamente sin querer'
    ]
}

# mapear categorías a claves de traducción (corregidas para coincidir con en.yml)
category_keys = {
    'Agotamiento': 'questions.categories.burnout',
    'Distancia mental': 'questions.categories.mental_distance',
    'Deterioro cognitivo': 'questions.categories.cognitive_deterioration',
    'Deterioro emocional': 'questions.categories.emotional_deterioration'
}

# Insert each question with its respective category into the database
questionnaire_id = 1
question_number = 1
for category, question_list in questions.items():
    cat_key = category_keys.get(category)
    for question in question_list:
        # generar lang_key que coincida con en.yml (questions.short.q_1, q_2, etc.)
        lang_key = f"questions.short.q_{question_number}"
        
        cur.execute(
            "INSERT OR IGNORE INTO question (text, category, questionnaire_id, lang_key, category_lang_key) VALUES (?, ?, ?, ?, ?)",
            (question, category, questionnaire_id, lang_key, cat_key)
        )
        question_number += 1

long_questions = {
    'Agotamiento': [
        'En el trabajo, me siento mentalmente agotado.',
        'Todo lo que hago en el trabajo me exige un gran esfuerzo.',
        'Después de un día de trabajo, me cuesta recuperar la energía.',
        'En el trabajo, me siento físicamente agotado.',
        'Cuando me levanto por la mañana, me falta energía para empezar un nuevo día de trabajo.',
        'Quiero ser activo en el trabajo, pero por alguna razón no soy capaz.',
        'Cuando me esfuerzo en el trabajo, me canso rápidamente.',
        'Al final de mi jornada laboral, me siento mentalmente agotado y vacío.'
    ],
    'Distancia mental': [
        'Me cuesta encontrar entusiasmo por mi trabajo.',
        'En el trabajo, no pienso mucho en lo que hago y funciono en piloto automático.',
        'Siento una fuerte aversión hacia mi trabajo.',
        'Me siento indiferente hacia mi trabajo.',
        'Soy cínico sobre lo que mi trabajo significa para los demás.'
    ],
    'Deterioro cognitivo': [
        'En el trabajo, me cuesta mantener la concentración.',
        'En el trabajo me cuesta pensar con claridad.',
        'Soy olvidadizo y me distraigo en el trabajo.',
        'Cuando estoy trabajando, me cuesta concentrarme.',
        'Cometo errores en mi trabajo porque tengo la mente en otras cosas.'
    ],
    'Deterioro emocional': [
        'En el trabajo, siento que no puedo controlar mis emociones.',
        'No me reconozco en la forma en que reacciono emocionalmente en el trabajo.',
        'Durante mi trabajo me irrito cuando las cosas no salen como yo quiero.',
        'Me enfado o me entristezco en el trabajo sin saber por qué.',
        'En el trabajo puedo reaccionar de forma exagerada sin querer.'
    ],
    'Malestar Psicológico': [
        'Tengo problemas para conciliar el sueño o permanecer dormido.',
        'Tiendo a preocuparme.',
        'Me siento tenso y estresado.',
        'Me siento ansioso y/o sufro ataques de pánico.',
        'El ruido y las multitudes me molestan.'
    ],
    'Quejas Psicosomáticas': [
        'Sufro palpitaciones o dolor en el pecho.',
        'Sufro molestias estomacales y/o intestinales.',
        'Sufro dolores de cabeza.',
        'Sufro dolores musculares, por ejemplo, en el cuello, los hombros o la espalda.',
        'Me pongo enfermo a menudo.'
    ]
}

long_category_keys = {
    'Agotamiento': 'questions.categories.burnout',
    'Distancia mental': 'questions.categories.mental_distance',
    'Deterioro cognitivo': 'questions.categories.cognitive_deterioration',
    'Deterioro emocional': 'questions.categories.emotional_deterioration',
    'Malestar Psicológico': 'questions.categories.psychological_distress',
    'Quejas Psicosomáticas': 'questions.categories.psychosomatic_complaints'
}

questionnaire_id = 2
question_number = 1
for category, question_list in long_questions.items():
    cat_key = long_category_keys.get(category)
    for question in question_list:
        lang_key = f"questions.long.q_{question_number}"

        cur.execute(
            "INSERT OR IGNORE INTO question (text, category, questionnaire_id, lang_key, category_lang_key) VALUES (?, ?, ?, ?, ?)",
            (question, category, questionnaire_id, lang_key, cat_key)
        )
        question_number += 1

connection.commit()
connection.close()
