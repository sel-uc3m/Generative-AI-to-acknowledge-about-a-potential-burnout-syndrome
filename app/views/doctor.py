from app import app, db
from flask import render_template, request, jsonify
from flask_login import current_user, login_required
from ..models import User, EmployeeList, Answer, Question
from datetime import datetime, timedelta
from app.utilities import calculate_results_from_answer_rows


@app.route("/doctor_employees", methods = ['GET','POST'])
@login_required
def doctor_employees():
    employeesList = EmployeeList.query.filter_by(is_doctor=False).all()
    doctor_employees = []
    doctor = EmployeeList.query.filter_by(email=current_user.email).first()
    for user in employeesList:
        employee = User.query.filter_by(email=user.email).first()
        if employee:
            if employee.doctor_access and user.corp_id == doctor.corp_id:
                doctor_employees.append(employee)
    return render_template("doctor_employees.html", user=current_user,doctor_employees=doctor_employees,chart_data=[],avg_data=[])



#  filter_by_employee
@app.route("/filter_by_employee", methods = ['GET','POST'])
def filter_by_employee():
    employee_id = request.form.get('employee_id')
    if current_user.is_employee:
        employee_id = current_user.id
    time = request.form.get('time')
    answers = Answer.query.filter_by(user=employee_id).all()
    if time == "last-15mins":
        last_15_minutes = datetime.now() - timedelta(minutes=15)
        answers = Answer.query.filter(Answer.user == employee_id, Answer.timestamp >= last_15_minutes).all()
    elif time == "last-30mins":
        last_30_minutes = datetime.now() - timedelta(minutes=30)
        answers = Answer.query.filter(Answer.user == employee_id, Answer.timestamp >= last_30_minutes).all()
    elif time == "last-hour":
        last_hour = datetime.now() - timedelta(hours=1)
        answers = Answer.query.filter(Answer.user == employee_id, Answer.timestamp >= last_hour).all()
    elif time == "last-24hours":
        last_24_hour = datetime.now() - timedelta(hours=24)
        answers = Answer.query.filter(Answer.user == employee_id, Answer.timestamp >= last_24_hour).all()
    elif time == "last-2days":
        last_2_days = datetime.now() - timedelta(days=2)
        answers = Answer.query.filter(Answer.user == employee_id, Answer.timestamp >= last_2_days).all()
    elif time == "last-5days":
        last_5_days = datetime.now() - timedelta(days=5)
        answers = Answer.query.filter(Answer.user == employee_id, Answer.timestamp >= last_5_days).all()
    elif time == "last-week":
        last_week = datetime.now() - timedelta(weeks=1)
        answers = Answer.query.filter(Answer.user == employee_id, Answer.timestamp >= last_week).all()
    elif time == "last-month":
        last_month = datetime.now() - timedelta(days=30)
        answers = Answer.query.filter(Answer.user == employee_id, Answer.timestamp >= last_month).all()
        
    chart_data = []

    if answers is not None:
        chart_data = [
            {"date":answer.timestamp.strftime('%Y-%m-%D'),
             "value":answer.value,
             "score":answer.score,
             "category": Question.query.filter_by(id=answer.question_id).first().category
             }
             for answer in answers]

    return jsonify(chart_data)


@app.route("/avg_chart_doctor_employee", methods = ['GET','POST'])
def avg_chart_doctor_employee():
    employee_id = request.form.get('employee_id')
    if current_user.is_employee:
        employee_id = current_user.id
    answers = Answer.query.filter_by(user=employee_id).all()
    avg_data = {}
    if answers:
        avg_data, _ = calculate_results_from_answer_rows(
            answers,
            language="es",
            empty_value=0,
        )
    return jsonify(avg_data)