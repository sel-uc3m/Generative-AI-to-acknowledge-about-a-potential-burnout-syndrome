from app import app
from flask import render_template,jsonify, request, abort, make_response, redirect, url_for, session
from werkzeug.security import  check_password_hash
from flask_login import login_user, login_required, logout_user, current_user
from ..models.user import User
from flask import flash
from datetime import datetime, timedelta

@app.route("/login", methods = ['GET','POST'])
def login():
    if request.method =='POST':
        email = request.form.get('email')
        password = request.form.get('password')
        user = User.query.filter_by(email=email).first()

        if user:
            if check_password_hash(user.password, password):
                login_user(user)
                session['ultima_actividad'] = datetime.now().isoformat()
                flash("Te has logueado correctamente", category="success")

                if user.is_employee:
                    return redirect(url_for("employee_home"))
                else:
                    return redirect(url_for("dashboard"))
            else:
                flash("Contraseña incorrecta", category="error")
        else:
            flash("El usuario no existe", category="error")
    return render_template('login.html')

@app.route('/logout')
@login_required # cannot access this unless user is already logged in
def logout():
    logout_user()
    return redirect(url_for('login'))