from app import app,db #,GPTJ
from flask import render_template,flash, request, jsonify, Response, stream_with_context
from flask_login import current_user, login_required
from ..models import User, EmployeeList, Answer, Question, Submission
from app.utilities import (
    calculate_results_from_answer_rows,
    get_employee_llm_reply,
    get_norm_table_display,
    stream_employee_llm_reply,
)
@app.route("/employee", methods = ['GET','POST'])
@login_required
def employee():
    return render_template("employee.html", user=current_user)


@app.route("/employee_profile", methods = ['GET','POST'])
@login_required
def employee_profile():
    return render_template("employee_profile.html", user=current_user)

@app.route("/updateEmployee", methods = ['GET','POST'])
def updateEmployee():
    email = request.args.get('email')
    name = request.args.get('name')
    checkbox = request.args.get('checkbox')
    is_doctor = request.args.get('is_doctor')
    user = current_user
    user.email = email
    user.username = name
    if is_doctor == "Doctor":
        user.is_doctor = True
    else:
        user.is_doctor = False
    
    if checkbox == "true":
        userEmployee = EmployeeList.query.filter_by(email=email).first()
        doctorsList = EmployeeList.query.filter_by(is_doctor=True).all()
        for u in doctorsList:
            doctor = User.query.filter_by(email=u.email).first()
            userDoctor= EmployeeList.query.filter_by(email=doctor.email).first()

            if userEmployee.corp_id == userDoctor.corp_id:
                user.doctor_access = True

    else:
        userEmployee= EmployeeList.query.filter_by(email=email).first()
        doctorsList = EmployeeList.query.filter_by(is_doctor=True).all()
        for u in doctorsList:
            doctor = User.query.filter_by(email=u.email).first()
            userDoctor= EmployeeList.query.filter_by(email=doctor.email).first()
            if userEmployee.corp_id == userDoctor.corp_id:
                user.doctor_access = False
        
    db.session.commit()
    flash("¡Los datos han sido actualizados correctamente!", category="success")
    return render_template("user_updated_message.html", user=user)


@app.route("/my_results", methods = ['GET','POST'])
@login_required
def my_results():
    latest_submission = (
        Submission.query.filter_by(user=current_user.id)
        .order_by(Submission.id.desc())
        .first()
    )
    questionnaire_type = None
    if latest_submission is not None and latest_submission.questionnaire_id in (1, 2):
        questionnaire_type = "long" if latest_submission.questionnaire_id == 2 else "short"
        answers = (
            Answer.query.join(Question, Answer.question_id == Question.id)
            .filter(
                Answer.user == current_user.id,
                Question.questionnaire_id == latest_submission.questionnaire_id,
            )
            .all()
        )
    else:
        answers = Answer.query.filter_by(user=current_user.id).all()

    info_dict, resolved_type = calculate_results_from_answer_rows(
        answers,
        language="es",
        questionnaire_type=questionnaire_type,
        empty_value="-",
    )
    norm_table = get_norm_table_display(resolved_type)

    return (
        render_template(
            "my_results.html",
            user=current_user,
            info_dict=info_dict,
            norm_table=norm_table,
            questionnaire_type=resolved_type,
            text="",
        ),
        info_dict,
    )

@app.post("/send_gpt")
@login_required
def send_gpt():
    # data = request.get_json(force=True, silent=True) or {}
    # user_text = (data.get("message") or "").strip()

    # if not user_text:
    #     return jsonify({"error": "Mensaje vacío"}), 400

    data = request.get_json(silent=True) or {}
    user_text = (data.get("message") or "").strip()
    language = (data.get("lang") or "es").strip()

    if not user_text:
        return jsonify({"error": "Mensaje vacío"}), 400

    _, info_dict = my_results()

    def generate():
        try:
            for chunk in stream_employee_llm_reply(info_dict, user_text, language=language):
                yield chunk.encode('utf-8')
        except Exception as exc:
            app.logger.exception("Error al llamar a Ollama")
            yield b"<p>Servicio de modelo no disponible</p>"

    return Response(
        stream_with_context(generate()),
        mimetype='text/html; charset=utf-8',
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Content-Type": "text/html; charset=utf-8"
        }
    )
