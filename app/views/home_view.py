from app import app, db
from flask import render_template, jsonify, request, flash, redirect, url_for, session, Response, stream_with_context
from flask_login import current_user, login_required
from ..models.question import Question, Answer, Submission
from datetime import datetime, timedelta
from app.utilities import calculate_user_results, get_llm_diagnosis, get_recommendations_diagnosis
import logging

logger = logging.getLogger(__name__)

@app.route("/", methods=['GET', 'POST'])
@login_required
def cuestionario():
    if current_user.is_doctor or current_user.is_corp:
        return redirect(url_for('dashboard'))

    questionarie = request.args.get('questionarie', 'short').lower()
    questionarie = 'short' if questionarie not in ['short', 'long'] else questionarie
    questionarie_id = 1 if questionarie == 'short' else 2

    questions = Question.query.filter_by(questionnaire_id=questionarie_id).order_by(Question.category).all()
    choices = ['Nunca', 'Raramente', 'Algunas veces', 'A menudo', 'Siempre']
    
    submission = Submission.query.filter_by(user=current_user.id).order_by(Submission.id.desc()).first()
    current_date = datetime.now()
    submited = False
    
    if submission:
        next_week = submission.submitted_at + timedelta(seconds=10)
        if current_date <= next_week:
            submited = True

    return render_template("cuestionario.html", user=current_user, questions=questions, submited=submited, choices=choices)


@app.route('/submit_answers', methods=['POST'])
@login_required
def submit_answers():
    """Guarda respuestas, calcula resultados y genera diagnóstico"""
    req = request.get_json()
    data = req.get('data', [])
    language = req.get('lang', '')
    if not data:
        return jsonify({'error': 'No se proporcionaron respuestas'}), 400

    questionnaire_type = request.args.get('questionarie', 'short')
    questionnaire_id = 1 if questionnaire_type == 'short' else 2
    current_date = datetime.now()

    try:
        # Guardar respuestas
        for answer in data:
            new_answer = Answer(
                question_id=answer['question_id'],
                user=current_user.id,
                value=answer['answer'],
                timestamp=current_date
            )
            db.session.add(new_answer)
        
        submit = Submission(
            user=current_user.id,
            questionnaire_id=questionnaire_id,
            submitted_at=current_date
        )
        db.session.add(submit)
        db.session.commit()

        logger.info(f"Usuario {current_user.id} completó cuestionario {questionnaire_type}")

        # Calcular resultados
        results = calculate_user_results(
            data,
            language=language,
            questionnaire_type=questionnaire_type,
        )
        
        flash("El cuestionario se ha respondido correctamente", category="success")
        
        return jsonify({
            'success': True,
            'results': results,
            'message': 'El cuestionario se ha respondido correctamente'
        })

    except Exception as e:
        db.session.rollback()
        logger.exception(f"Error en submit_answers: {e}")
        return jsonify({'error': 'Error al guardar las respuestas'}), 500

@app.route('/get_diagnosis', methods=['POST'])
@login_required
def get_diagnosis():
    """Genera diagnóstico basado en los resultados del último cuestionario"""
    try:
        data = request.get_json()
        
        if not data or 'results' not in data:
            return jsonify({'error': 'No se proporcionaron resultados'}), 400
        
        results = data.get('results', {})
        language = data.get('lang', 'es')
    
        def generate():
            try:
                for chunk in get_llm_diagnosis(results, language=language):
                    # Enviar como bytes para evitar escape automático
                    yield chunk.encode('utf-8')
            except Exception as e:
                logger.exception(f"Error durante streaming de diagnóstico: {e}")
                error_messages = {
                    'es': "<p>Error al generar el diagnóstico.</p>",
                    'en': "<p>Error generating diagnosis.</p>"
                }
                yield error_messages.get(language, error_messages['es']).encode('utf-8')

        return Response(
            stream_with_context(generate()), 
            mimetype='text/html; charset=utf-8',
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                "Content-Type": "text/html; charset=utf-8"
            }
        )

    except Exception as e:
        logger.exception(f"Error en get_diagnosis: {e}")
        return jsonify({'error': 'Error al generar el diagnóstico'}), 500


@app.route('/get_recommendations', methods=['POST'])
@login_required
def get_recommendations():
    """Genera recomendaciones basadas en los resultados del último cuestionario"""
    try:
        data = request.get_json()
        
        if not data or 'results' not in data:
            return jsonify({'error': 'No se proporcionaron resultados'}), 400
        
        results = data['results']
        language = data.get('lang', 'es')

        def generate():
            try:
                for chunk in get_recommendations_diagnosis(results, language=language):
                    # Enviar como bytes
                    yield chunk.encode('utf-8')
            except Exception as e:  
                logger.exception(f"Error durante streaming de recomendaciones: {e}")
                error_messages = {
                    'es': "<p>Error al generar las recomendaciones.</p>",
                    'en': "<p>Error generating recommendations.</p>"
                }
                yield error_messages.get(language, error_messages['es']).encode('utf-8')
                
        return Response(
            stream_with_context(generate()), 
            mimetype='text/html; charset=utf-8', 
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                "Content-Type": "text/html; charset=utf-8"
            }
        )

    except Exception as e:
        logger.exception(f"Error en get_recommendations: {e}")
        return jsonify({'error': 'Error al generar recomendaciones'}), 500


