from flask import Blueprint,render_template,request,redirect
from backend.database import get_connection
from datetime import date
dashboard_bp=Blueprint("dashboard",__name__)
@dashboard_bp.route("/")
def home():
    conn=get_connection()
    rev=conn.execute("SELECT SUM(contract_amount) FROM projects").fetchone()[0] or 0
    cost=conn.execute("SELECT SUM(amount) FROM costs").fetchone()[0] or 0
    profit=rev-cost
    rate=(profit/rev*100) if rev else 0
    category=conn.execute("SELECT c.name,SUM(co.amount) FROM costs co JOIN categories c ON co.category_id=c.id GROUP BY c.name").fetchall()
    conn.close()
    return render_template("dashboard.html",rev=rev,cost=cost,profit=profit,rate=round(rate,1),category=category)
@dashboard_bp.route("/projects/create",methods=["POST"])
def create_project():
    conn=get_connection()
    conn.execute("INSERT INTO projects(name,client,contract_amount) VALUES(?,?,?)",(request.form["name"],request.form["client"],request.form["contract_amount"]))
    conn.commit()
    conn.close()
    return redirect("/")
@dashboard_bp.route("/costs/add",methods=["POST"])
def add_cost():
    conn=get_connection()
    conn.execute("INSERT INTO costs(project_id,category_id,amount,cost_date,memo) VALUES(?,?,?,?,?)",(request.form["project_id"],request.form["category_id"],request.form["amount"],date.today().isoformat(),request.form["memo"]))
    conn.commit()
    conn.close()
    return redirect("/")
