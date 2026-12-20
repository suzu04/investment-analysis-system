from flask import Flask
from backend.database import init_db
from backend.routes.web.dashboard_routes import dashboard_bp
app=Flask(__name__,template_folder="templates")
app.register_blueprint(dashboard_bp)
if __name__=="__main__":
    init_db()
    app.run(debug=True)
