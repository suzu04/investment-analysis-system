import sqlite3
DB_NAME="buildledger.db"
def get_connection():
    conn=sqlite3.connect(DB_NAME)
    conn.row_factory=sqlite3.Row
    return conn
def init_db():
    conn=get_connection()
    cur=conn.cursor()
    cur.execute("CREATE TABLE IF NOT EXISTS projects(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT,client TEXT,contract_amount INTEGER DEFAULT 0)")
    cur.execute("CREATE TABLE IF NOT EXISTS categories(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT UNIQUE)")
    cur.execute("CREATE TABLE IF NOT EXISTS costs(id INTEGER PRIMARY KEY AUTOINCREMENT,project_id INTEGER,category_id INTEGER,amount INTEGER,cost_date TEXT,memo TEXT)")
    cur.executemany("INSERT OR IGNORE INTO categories(id,name) VALUES (?,?)",[(1,'材料費'),(2,'人件費'),(3,'外注費'),(4,'その他')])
    conn.commit()
    conn.close()
