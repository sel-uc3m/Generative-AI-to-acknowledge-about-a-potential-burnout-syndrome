from app import app
from flask import render_template, jsonify, request
from flask_login import current_user, login_required
from ..models import Answer, Question, Submission, EmployeeList,User
from sqlalchemy import and_, or_
from app.utilities import calculate_results_from_answer_rows

def get_answers_with_same_corp_id(corp_id):
    users_with_same_corp_id = EmployeeList.query.filter_by(corp_id=corp_id).all()
    user_ids = []
    for u in users_with_same_corp_id:
        user = User.query.filter_by(email=u.email).first()
        user_ids.append(user.id)
    answers = Answer.query.filter(Answer.user.in_(user_ids)).all()
    return answers

def get_users_with_same_corp(corp_id):
    users_with_same_corp_id = EmployeeList.query.filter_by(corp_id=corp_id).all()
    user_ids = []
    for u in users_with_same_corp_id:
        user = User.query.filter_by(email=u.email).first()
        user_ids.append(user.id)
    return user_ids

@app.route("/dashboard", methods = ['GET','POST'])
@login_required
def dashboard():
    if current_user.is_employee:
        answers = Answer.query.filter_by(user=current_user.id).all()
        questions = Question.query.all()
        list_questions = []
        for q in questions:
            list_questions.append(q.text)

        chart_data = []
        if answers is not None:
            chart_data = [
              {"date":answer.timestamp.strftime('%Y-%m-%D'),
             "value":answer.value,
             "score":answer.score,
             "category": Question.query.filter_by(id=answer.question_id).first().category
             }
                    for answer in answers]
            
        avg_data, _ = calculate_results_from_answer_rows(answers, language="es", empty_value=0)


        return render_template("employee_dashboard.html", user=current_user,chart_data=chart_data,list_questions=list_questions,avg_data=avg_data)

    answers = Answer.query.all()
    if current_user.is_corp:
        answers = get_answers_with_same_corp_id(current_user.id)
    if current_user.is_doctor:
        corp_id = EmployeeList.query.filter_by(email=current_user.email).first()
        answers = get_answers_with_same_corp_id(corp_id.corp_id)
    questions = Question.query.all()
    list_questions = []
    for q in questions:
        list_questions.append(q.text)

    roles=[]
    employees = EmployeeList.query.all()
    if employees is not None:
        roles = list(set([employee.role for employee in employees]))
    
    chart_data = []
    avg_data={}
    if answers is not None:
        chart_data = [
            {"date":answer.timestamp.strftime('%Y-%m-%D'),
             "value":answer.value,
             "score":answer.score,
             "category": Question.query.filter_by(id=answer.question_id).first().category
             }
             for answer in answers]
    

        avg_data, _ = calculate_results_from_answer_rows(answers, language="es", empty_value=0)


    return render_template("dashboard.html", user=current_user,chart_data=chart_data,list_questions=list_questions,roles=roles,avg_data=avg_data)



@app.route("/filter_by_last_submit", methods = ['GET','POST'])
def filter_by_last_submit():
    submit_num = request.form.get('lastSubmitSelect')
    answers = Answer.query.all()
    corp_id = EmployeeList.query.filter_by(email=current_user.email).first()
    if current_user.is_corp:
        answers = get_answers_with_same_corp_id(current_user.id)
    if current_user.is_doctor:
        answers = get_answers_with_same_corp_id(corp_id.corp_id)

    if submit_num == "last-one":
        submission = Submission.query.order_by(Submission.id.desc()).limit(1).all()
        if len(submission)==1:
            if current_user.is_corp:
                answers = Answer.query.filter(and_(Answer.timestamp==submission[0].submitted_at, Answer.user==submission[0].user,Answer.user.in_(get_users_with_same_corp(current_user.id)))).all()
            if current_user.is_doctor:
                answers = Answer.query.filter(and_(Answer.timestamp==submission[0].submitted_at, Answer.user==submission[0].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id)))).all()
    
    elif submit_num == "last-tow":
        submission = Submission.query.order_by(Submission.id.desc()).limit(2).all()
        if len(submission)==2:
            if current_user.is_corp:
                answers = Answer.query.filter( or_(
                and_(Answer.timestamp==submission[0].submitted_at, Answer.user==submission[0].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                and_(Answer.timestamp==submission[1].submitted_at, Answer.user==submission[1].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                     ) 
                ).all()
            if current_user.is_doctor:
                answers = Answer.query.filter( or_(
                and_(Answer.timestamp==submission[0].submitted_at, Answer.user==submission[0].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                and_(Answer.timestamp==submission[1].submitted_at, Answer.user==submission[1].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                     ) 
                ).all()

    elif submit_num == "last-three":
        submission = Submission.query.order_by(Submission.id.desc()).limit(3).all()
        if len(submission)==3:
            if current_user.is_corp:
                answers = Answer.query.filter( or_(
                    and_(Answer.timestamp==submission[0].submitted_at, Answer.user==submission[0].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[1].submitted_at, Answer.user==submission[1].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[2].submitted_at, Answer.user==submission[2].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                        ) 
                    ).all()
            if current_user.is_doctor:
                answers = Answer.query.filter( or_(
                    and_(Answer.timestamp==submission[0].submitted_at, Answer.user==submission[0].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[1].submitted_at, Answer.user==submission[1].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[2].submitted_at, Answer.user==submission[2].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                        ) 
                    ).all()
    elif submit_num == "last-four":
        submission = Submission.query.order_by(Submission.id.desc()).limit(4).all()
        if len(submission)==4:
            if current_user.is_corp:
                answers = Answer.query.filter( or_(
                    and_(Answer.timestamp==submission[0].submitted_at, Answer.user==submission[0].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[1].submitted_at, Answer.user==submission[1].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[2].submitted_at, Answer.user==submission[2].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[2].submitted_at, Answer.user==submission[3].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                        ) 
                        ).all()
            if current_user.is_doctor:
                answers = Answer.query.filter( or_(
                and_(Answer.timestamp==submission[0].submitted_at, Answer.user==submission[0].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                and_(Answer.timestamp==submission[1].submitted_at, Answer.user==submission[1].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                and_(Answer.timestamp==submission[2].submitted_at, Answer.user==submission[2].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                and_(Answer.timestamp==submission[2].submitted_at, Answer.user==submission[3].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    ) 
                ).all()
    elif submit_num == "last-five":
        submission = Submission.query.order_by(Submission.id.desc()).limit(5).all()
        if len(submission)==5:
            if current_user.is_corp:
                answers = Answer.query.filter( or_(
                    and_(Answer.timestamp==submission[0].submitted_at, Answer.user==submission[0].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[1].submitted_at, Answer.user==submission[1].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[2].submitted_at, Answer.user==submission[2].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[2].submitted_at, Answer.user==submission[3].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[4].submitted_at, Answer.user==submission[4].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                        ) 
                    ).all()
            if current_user.is_doctor:
                answers = Answer.query.filter( or_(
                    and_(Answer.timestamp==submission[0].submitted_at, Answer.user==submission[0].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[1].submitted_at, Answer.user==submission[1].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[2].submitted_at, Answer.user==submission[2].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[2].submitted_at, Answer.user==submission[3].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[4].submitted_at, Answer.user==submission[4].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                        ) 
                    ).all()
                
    elif submit_num == "last-six":
        submission = Submission.query.order_by(Submission.id.desc()).limit(6).all()
        if len(submission)==6:
            if current_user.is_corp:
                answers = Answer.query.filter( or_(
                    and_(Answer.timestamp==submission[0].submitted_at, Answer.user==submission[0].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[1].submitted_at, Answer.user==submission[1].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[2].submitted_at, Answer.user==submission[2].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[2].submitted_at, Answer.user==submission[3].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[4].submitted_at, Answer.user==submission[4].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[5].submitted_at, Answer.user==submission[5].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                        ) 
                    ).all()
            if current_user.is_doctor:
                answers = Answer.query.filter( or_(
                    and_(Answer.timestamp==submission[0].submitted_at, Answer.user==submission[0].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[1].submitted_at, Answer.user==submission[1].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[2].submitted_at, Answer.user==submission[2].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[2].submitted_at, Answer.user==submission[3].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[4].submitted_at, Answer.user==submission[4].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[5].submitted_at, Answer.user==submission[5].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                        ) 
                    ).all()
    elif submit_num == "last-seven":
        submission = Submission.query.order_by(Submission.id.desc()).limit(7).all()
        if len(submission)==7:
            
            if current_user.is_corp:
                answers = Answer.query.filter( or_(
                    and_(Answer.timestamp==submission[0].submitted_at, Answer.user==submission[0].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[1].submitted_at, Answer.user==submission[1].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[2].submitted_at, Answer.user==submission[2].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[2].submitted_at, Answer.user==submission[3].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[4].submitted_at, Answer.user==submission[4].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[5].submitted_at, Answer.user==submission[5].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[6].submitted_at, Answer.user==submission[6].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                        ) 
                    ).all()
            if current_user.is_doctor:
                answers = Answer.query.filter( or_(
                    and_(Answer.timestamp==submission[0].submitted_at, Answer.user==submission[0].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[1].submitted_at, Answer.user==submission[1].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[2].submitted_at, Answer.user==submission[2].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[2].submitted_at, Answer.user==submission[3].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[4].submitted_at, Answer.user==submission[4].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[5].submitted_at, Answer.user==submission[5].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[6].submitted_at, Answer.user==submission[6].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                        ) 
                    ).all()
                
    elif submit_num == "last-eight":
        submission = Submission.query.order_by(Submission.id.desc()).limit(8).all()
        if len(submission)==8:
            if current_user.is_corp:
                answers = Answer.query.filter( or_(
                    and_(Answer.timestamp==submission[0].submitted_at, Answer.user==submission[0].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[1].submitted_at, Answer.user==submission[1].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[2].submitted_at, Answer.user==submission[2].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[2].submitted_at, Answer.user==submission[3].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[4].submitted_at, Answer.user==submission[4].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[5].submitted_at, Answer.user==submission[5].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[6].submitted_at, Answer.user==submission[6].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[7].submitted_at, Answer.user==submission[7].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                        ) 
                    ).all()
            if current_user.is_doctor:
                answers = Answer.query.filter( or_(
                    and_(Answer.timestamp==submission[0].submitted_at, Answer.user==submission[0].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[1].submitted_at, Answer.user==submission[1].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[2].submitted_at, Answer.user==submission[2].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[2].submitted_at, Answer.user==submission[3].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[4].submitted_at, Answer.user==submission[4].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[5].submitted_at, Answer.user==submission[5].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[6].submitted_at, Answer.user==submission[6].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[7].submitted_at, Answer.user==submission[7].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                        ) 
                    ).all()
    elif submit_num == "last-nine":
        submission = Submission.query.order_by(Submission.id.desc()).limit(9).all()
        if len(submission)==9:
            if current_user.is_corp:
                answers = Answer.query.filter( or_(
                    and_(Answer.timestamp==submission[0].submitted_at, Answer.user==submission[0].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[1].submitted_at, Answer.user==submission[1].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[2].submitted_at, Answer.user==submission[2].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[2].submitted_at, Answer.user==submission[3].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[4].submitted_at, Answer.user==submission[4].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[5].submitted_at, Answer.user==submission[5].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[6].submitted_at, Answer.user==submission[6].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[7].submitted_at, Answer.user==submission[7].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                    and_(Answer.timestamp==submission[8].submitted_at, Answer.user==submission[8].user,Answer.user.in_(get_users_with_same_corp(current_user.id))),
                        ) 
                    ).all()
            if current_user.is_doctor:
                answers = Answer.query.filter( or_(
                    and_(Answer.timestamp==submission[0].submitted_at, Answer.user==submission[0].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[1].submitted_at, Answer.user==submission[1].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[2].submitted_at, Answer.user==submission[2].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[2].submitted_at, Answer.user==submission[3].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[4].submitted_at, Answer.user==submission[4].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[5].submitted_at, Answer.user==submission[5].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[6].submitted_at, Answer.user==submission[6].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[7].submitted_at, Answer.user==submission[7].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                    and_(Answer.timestamp==submission[8].submitted_at, Answer.user==submission[8].user,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))),
                        ) 
                    ).all()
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



@app.route("/employee_home", methods=['GET'])
@login_required
def employee_home():
    return render_template("employee_home.html", user=current_user)


@app.route("/filter_by_role", methods = ['GET','POST'])
def filter_by_role():
    role = request.form.get('role')
    corp_id = EmployeeList.query.filter_by(email=current_user.email).first()
    answers = Answer.query.join(User).filter(User.role == role,Answer.user.in_(get_users_with_same_corp(current_user.id))).all()
    if current_user.is_doctor:
        answers = Answer.query.join(User).filter(User.role == role,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))).all()
    if role == "all-roles":
        answers = Answer.query.filter(Answer.user.in_(get_users_with_same_corp(current_user.id))).all()
        if current_user.is_doctor:
            answers = Answer.query.filter(Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))).all()
    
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



@app.route("/filter_by_gender", methods = ['GET','POST'])
def filter_by_gender():
    gender = request.form.get('gender')
    corp_id = EmployeeList.query.filter_by(email=current_user.email).first()
    answers = Answer.query.join(User).filter(User.gender == gender,Answer.user.in_(get_users_with_same_corp(current_user.id))).all()
    if current_user.is_doctor:
        answers = Answer.query.join(User).filter(User.gender == gender,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))).all()
    if gender == "all-genders":
        answers = Answer.query.filter(Answer.user.in_(get_users_with_same_corp(current_user.id))).all()
        if current_user.is_doctor:
            answers = Answer.query.filter(Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))).all()
            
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


@app.route("/filter_by_question", methods = ['GET','POST'])
def filter_by_question():
    question = request.form.get('question')
    answers = ""
    corp_id = EmployeeList.query.filter_by(email=current_user.email).first()
    if question == "All":
        answers = Answer.query.filter(Answer.user.in_(get_users_with_same_corp(current_user.id))).all()
        if current_user.is_doctor:
            answers = Answer.query.filter(Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))).all()
    else:
        question_id = Question.query.filter_by(text=question).first()
        answers = Answer.query.filter(Answer.question_id==question_id.id,Answer.user.in_(get_users_with_same_corp(current_user.id))).all()
        if current_user.is_doctor:
            answers = Answer.query.filter(Answer.question_id==question_id.id,Answer.user.in_(get_users_with_same_corp(corp_id.corp_id))).all()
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